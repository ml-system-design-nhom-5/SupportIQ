"""Shortlisted candidate context-masking methods evaluated against existing baselines.

Shortlisted candidates (isolated research prototypes only):
1. `conservative_discourse`: Pure deterministic discourse & coreference-guarded masking.
2. `head_tail_guarded`: Minimal preamble/dismissed-history drop + guarded head(18)+tail(44) window.
3. `bge_clause_hybrid`: Discourse clauses scored in one batched pass by existing `bge-small-en-v1.5`
   encoder + deterministic negation/entity/historical-tense safety guards.

Evaluated on the exact same frozen 240-message dataset as `raw_head`, `tail_64`,
`context_masking`, and `adaptive_context_masking`.
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import torch
from sklearn.metrics import accuracy_score, f1_score
from transformers import AutoModel, AutoModelForSequenceClassification, AutoTokenizer

EXPERIMENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXPERIMENT_DIR.parent.parent
sys.path.insert(0, str(EXPERIMENT_DIR))

from evaluate import (  # noqa: E402
    audit_semantic_preservation,
    bootstrap_ci,
    classify_one,
    mcnemar_exact_p,
)
from methods import (  # noqa: E402
    _ACTIVE_SYMPTOM_RE,
    _CONSTRAINT_RE,
    _NEGATION_RE,
    _PLACEHOLDER_TOKEN_RE,
    MethodOutput,
    _contains_sensitive_term,
    normalize_placeholders,
)

# -----------------------------------------------------------------------------
# Clean Discourse Segmenter (fixes em-dash, polysemous "instead of", etc.)
# -----------------------------------------------------------------------------

_SAFE_PUNCT_SPLIT_RE = re.compile(r"(?:(?<=[.!?;])\s+|—|--|\n+)")
_SAFE_COMMA_SPLIT_RE = re.compile(
    r",\s+(?=(?:"
    r"anyway|however|nevertheless|meanwhile|otherwise|instead(?!\s+of\b)|"
    r"but\s+(?:today|now|this|for\s+\[|the\s+|my\s+|no|not|i\s)|"
    r"so\s+(?:please|can|could|would|why|where|when|how|what|i\s|there|they)|"
    r"yet\s+|though\b|although\b|except\b|"
    r"please\b|can you\b|could you\b|would you\b|how (?:many|long|much)\b|"
    r"why\b|where\b|when\b|what\b|which\b|right now\b|this time\b|today\b|now\b"
    r"))",
    re.IGNORECASE,
)
_SAFE_RUNON_SPLIT_RE = re.compile(
    r"(?i)\s+(?=(?:"
    r"anyway|however|meanwhile|fast forward|by the way|on the other hand|apart from that|"
    r"right now|this time|unfortunately|forget (?:all|that|updating|an exchange)|ignore that|never mind|"
    r"so\s+(?:please|can|could|would|why|where|when|how|what|i\s+(?:just|need|want|dont|don't|havent|haven't))|"
    r"but\s+(?:today|now|this|nothing|there|they|it|my|i\s|none|nobody)|"
    r"and\s+(?:now|today|by the way|please|i\s+(?:just|need|want)|nothing|none)|"
    r"except\s+(?:i|my|now|the|today|when|whoever)|"
    r"can you|could you|would you|please\s+(?:cancel|stop|halt|call|refund|reimburse|transfer|connect|put|check|tell|help|update|switch)|"
    r"how many|how long|how much|why (?:am i|was|did|does|is)|where is|when is"
    r")\b)"
)
_SAFE_FALLBACK_SPLIT_RE = re.compile(
    r"(?i)\s+(?=(?:because|since|while|when|after|before|until|yet)\b)"
)

# Explicit clause-head pivot markers (never mid-phrase "instead of").
_CLAUSE_PIVOT_RE = re.compile(
    r"(?i)(?:^|\b)(?:"
    r"anyway|however|nevertheless|meanwhile|fast forward|unrelated(?: though)?|"
    r"ignore that|forget (?:all|that)|never mind(?: that)?|"
    r"my real (?:issue|question|problem)|the real (?:issue|problem)|the issue now is|"
    r"right now|this time|today|currently|at the moment|"
    r"instead(?!\s+of\b)"
    r")\b"
)

_STRONG_HIST_TEMPORAL_RE = re.compile(
    r"\b(?:"
    r"last (?:week|month|year|spring|summer|fall|autumn|winter|time)|"
    r"two (?:weeks|months|years) ago|a couple of weeks ago|a while (?:ago|back)|"
    r"earlier this (?:year|month|spring|summer)|"
    r"back in (?:january|february|march|april|may|june|july|august|september|october|november|december)|"
    r"in the past|previously|formerly|used to|long ago|on my previous order|"
    r"last winter|last fall|last summer|last spring|"
    r"earlier i (?:asked|checked|tracked|updated|cancelled|thought)"
    r")\b",
    re.IGNORECASE,
)

_THIRD_PARTY_ANECDOTE_RE = re.compile(
    r"\b(?:"
    r"my (?:friend|coworker|colleague|neighbor|cousin|aunt|uncle|brother|sister|neighbor's|friend's|coworker's)|"
    r"a friend|she told me|he warned me|she spent|he spent"
    r")\b",
    re.IGNORECASE,
)

_DISMISSED_OUTCOME_RE = re.compile(
    r"\b(?:"
    r"settled now|resolved long ago|water under the bridge|old news|behind me|sorted out|all sorted|"
    r"without any trouble|without a (?:single )?hitch|no issue there|went great|handled smoothly|"
    r"worked immediately|dropped off after|bounced back|ignore that|forget all|never mind|"
    r"unrelated|nothing to do with|not why i am messaging|neither of those|none of those|"
    r"already (?:received my refund|got my refund|got his refund|settled|cancelled my duplicate)|"
    r"totally separate|completely unrelated"
    r")\b",
    re.IGNORECASE,
)

_GREETING_BIO_RE = re.compile(
    r"\b(?:"
    r"hello|hi there|hi team|hi support|good morning|good afternoon|good evening|hey(?: there)?|"
    r"hope your week|sorry to bug|thank you for|thanks|"
    r"renovating|pantry|wedding|anniversary|birthday|graduation|"
    r"camping trip|scout trip|conference|commuter train|subway transfers|lunch break|"
    r"spare room|guest bedroom|moving back|home studio|apartment hallway|new remote job"
    r")\b",
    re.IGNORECASE,
)

_ACTIVE_CURRENT_RE = re.compile(
    r"\b(?:"
    r"right now|today|tonight|this morning|this afternoon|this evening|currently|at the moment|"
    r"this time|so far|anymore|minutes ago|seconds ago|just now|just placed|just ordered|"
    r"just clicked|just hit|just tried|still (?:shows|says|waiting|pending|frozen|stuck|has|hasn't|hasnt|unchanged|unpaid)"
    r")\b",
    re.IGNORECASE,
)

_COLLOQUIAL_DEMAND_RE = re.compile(
    r"(?:\?|\b(?:"
    r"can you|could you|would you|will you|is it still possible|is there|"
    r"please|i want|i'd like|i would like|i need|i just want|i only need|i would rather|"
    r"i just wanna|i wanna|i gotta|i dont want|i don't want|give me|send me|show me|tell me|"
    r"i expect|how many|how long|how much|why (?:am i|was|did|does|is)|where (?:is|does|did)|"
    r"when (?:is|will|does)|what (?:payment|items|are the|is the)|which (?:payment|digital)|"
    r"do you accept|do you take|transfer me|connect me|put me through"
    r")\b)",
    re.IGNORECASE,
)

_SUPPORTING_PREMISE_RE = re.compile(
    r"\b(?:"
    r"refund|reimbursement|payout|return|returning|cancel|cancelled|canceled|"
    r"exchange|swap|damaged|crushed|shattered|smashed|cracked|missing|wrong|instead of|"
    r"approved|cleared|delivered|shipped|charged|debited|declined|failed"
    r")\b",
    re.IGNORECASE,
)

_ANAPHOR_RE = re.compile(
    r"\b(?:it|its|they|them|their|this|that|these|those|the parcel|the package|the order|the box|the item)\b",
    re.IGNORECASE,
)

_PAST_VERB_RE = re.compile(
    r"\b(?:got|had|was|were|went|came|arrived|waited|returned|cancelled|canceled|asked|"
    r"checked|tracked|updated|paid|charged|received|ordered|bought|placed|spoke|sent|dropped|"
    r"handled|worked|cleared|posted|showed|listed|failed|missed|settled)\b",
    re.IGNORECASE,
)


def _segment_clean(text: str) -> list[str]:
    """Segment text into clauses without splitting mid-phrase expressions like 'instead of'."""
    stage1 = [p.strip(" ,.;:—-\n") for p in _SAFE_PUNCT_SPLIT_RE.split(text) if p and p.strip(" ,.;:—-\n")]
    stage2: list[str] = []
    for p in stage1:
        parts = [c.strip(" ,.;:—-") for c in _SAFE_COMMA_SPLIT_RE.split(p) if c and c.strip(" ,.;:—-")]
        stage2.extend(parts)

    spans: list[str] = []
    for p in stage2:
        subparts = [s.strip(" ,.;:—-") for s in _SAFE_RUNON_SPLIT_RE.split(p) if s and s.strip(" ,.;:—-")]
        merged: list[str] = []
        for sub in subparts:
            if merged and len(sub.split()) < 3 and not _contains_sensitive_term(sub):
                merged[-1] = f"{merged[-1]} {sub}"
            elif merged and len(merged[-1].split()) < 3 and not _contains_sensitive_term(merged[-1]):
                merged[-1] = f"{merged[-1]} {sub}"
            else:
                merged.append(sub)
        for item in merged:
            if len(item.split()) > 26:
                chunks = [c.strip(" ,.;:—-") for c in _SAFE_FALLBACK_SPLIT_RE.split(item) if c and c.strip(" ,.;:—-")]
                spans.extend(chunks if len(chunks) > 1 else [item])
            else:
                spans.append(item)
    return spans or [text.strip()]


# -----------------------------------------------------------------------------
# Candidate 1: `conservative_discourse`
# -----------------------------------------------------------------------------

def apply_conservative_discourse(text: str, tokenizer: object) -> MethodOutput:
    """Pure deterministic discourse-gated masking with coreference & semantic safety guards."""
    norm = normalize_placeholders(text.strip())
    orig_len = len(tokenizer.encode(norm, add_special_tokens=False))
    spans = _segment_clean(norm)

    if len(spans) < 2:
        return MethodOutput(
            method="conservative_discourse",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="single_span",
            dropped_spans=(),
            kept_spans=(norm,),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    # Identify last valid discourse pivot
    pivot_idx: int | None = None
    for i, s in enumerate(spans):
        if i > 0 and (_CLAUSE_PIVOT_RE.search(s) or _DISMISSED_OUTCOME_RE.search(s)):
            pivot_idx = i

    span_info: list[dict[str, Any]] = []
    for i, s in enumerate(spans):
        hist_temp = bool(_STRONG_HIST_TEMPORAL_RE.search(s))
        third_party = bool(_THIRD_PARTY_ANECDOTE_RE.search(s))
        dismissed = bool(_DISMISSED_OUTCOME_RE.search(s))
        greeting = bool(_GREETING_BIO_RE.search(s))
        past_verb = bool(_PAST_VERB_RE.search(s))

        active_temp = bool(_ACTIVE_CURRENT_RE.search(s))
        demand = bool(_COLLOQUIAL_DEMAND_RE.search(s))
        symptom = bool(_ACTIVE_SYMPTOM_RE.search(s))
        neg = bool(_NEGATION_RE.search(s))
        const = bool(_CONSTRAINT_RE.search(s))
        sens = _contains_sensitive_term(s)
        phs = _PLACEHOLDER_TOKEN_RE.findall(s)
        premise = bool(_SUPPORTING_PREMISE_RE.search(s))

        before_pivot = pivot_idx is not None and i < pivot_idx
        hist_framed = hist_temp or dismissed or (third_party and past_verb and not phs)

        hist_score = 0.0
        if hist_temp:
            hist_score += 2.25
        if dismissed:
            hist_score += 2.5
        if third_party and not demand:
            hist_score += 1.5
        if greeting and not (demand or symptom or phs):
            hist_score += 1.25
        if before_pivot and not (demand and active_temp):
            hist_score += 1.0

        req_score = 0.0
        if demand:
            req_score += 3.0
        if symptom and not hist_framed:
            req_score += 2.5
        if active_temp:
            req_score += 1.5
        if const and not hist_framed:
            req_score += 1.0
        if phs and not hist_framed:
            req_score += 1.25
        if sens and not dismissed:
            req_score += 3.5

        # Protect negations unless inside pure resolved history disclaimer
        active_neg = neg and not (dismissed or (hist_framed and not demand and not const))
        if active_neg:
            req_score += 1.5

        protected = bool(
            (sens and not dismissed)
            or active_neg
            or (demand and not dismissed)
            or (symptom and not hist_framed)
        )

        span_info.append(
            {
                "idx": i,
                "text": s,
                "hist": hist_score,
                "req": req_score,
                "hist_framed": hist_framed,
                "dismissed": dismissed,
                "protected": protected,
                "phs": phs,
                "premise": premise,
                "has_anaphor": bool(_ANAPHOR_RE.search(s)),
                "tokens": len(tokenizer.encode(s, add_special_tokens=False)),
            }
        )

    # First pass: mark high-confidence irrelevant historical / filler spans
    keep_flags = [True] * len(spans)
    for info in span_info:
        if info["protected"]:
            continue
        # On short messages (<=62 tokens), require strong explicit historical/dismissed evidence!
        if orig_len <= 62:
            if info["hist"] >= 2.25 and info["req"] <= 0.5 and not info["dismissed"]:
                keep_flags[info["idx"]] = False
            elif info["dismissed"] and info["req"] <= 0.5:
                keep_flags[info["idx"]] = False
        else:
            if info["hist"] >= 1.25 and info["req"] <= 0.5:
                keep_flags[info["idx"]] = False
            elif info["hist"] - info["req"] >= 1.75:
                keep_flags[info["idx"]] = False

    # Coreference & Supporting-Premise Safety Guard:
    # 1. If kept spans contain an anaphor or lack any placeholder while a dropped non-dismissed
    #    (and non-explicitly-unrelated) span holds the unique entity, restore it.
    kept_phs = {ph for i, info in enumerate(span_info) if keep_flags[i] for ph in info["phs"]}
    kept_has_anaphor = any(info["has_anaphor"] for i, info in enumerate(span_info) if keep_flags[i])
    kept_has_premise = any(info["premise"] for i, info in enumerate(span_info) if keep_flags[i])

    for i, info in enumerate(span_info):
        if keep_flags[i]:
            continue
        # Do not restore explicitly dismissed/third-party misleading stories unless anaphoric entity needed
        if info["phs"] and not info["dismissed"] and not _THIRD_PARTY_ANECDOTE_RE.search(info["text"]):
            missing_phs = [p for p in info["phs"] if p not in kept_phs]
            if missing_phs and (kept_has_anaphor or not kept_phs):
                # Only restore if the span is NOT explicitly framed as an old resolved order
                if not _STRONG_HIST_TEMPORAL_RE.search(info["text"]):
                    keep_flags[i] = True
                    kept_phs.update(missing_phs)
        # Restore premise-bearing span if kept spans have zero domain premise keywords!
        if not keep_flags[i] and info["premise"] and not kept_has_premise and not info["hist_framed"]:
            keep_flags[i] = True
            kept_has_premise = True

    kept = [info for i, info in enumerate(span_info) if keep_flags[i]]
    dropped = [info for i, info in enumerate(span_info) if not keep_flags[i]]

    # Uncertainty fallback checks
    if not kept or max(k["req"] for k in kept) < 1.5:
        return MethodOutput(
            method="conservative_discourse",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="uncertain_request_signal",
            dropped_spans=(),
            kept_spans=tuple(spans),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    if orig_len <= 62 and not dropped:
        return MethodOutput(
            method="conservative_discourse",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="short_fits_cleanly",
            dropped_spans=(),
            kept_spans=tuple(spans),
            retained_content_tokens=orig_len,
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    # Budget enforcement <= 62 content tokens (64 with CLS/SEP)
    while len(kept) > 1:
        joined = " ".join(k["text"] for k in kept)
        if len(tokenizer.encode(joined, add_special_tokens=False)) <= 62:
            break
        # Drop lowest priority unprotected span (earliest first)
        victim = min(
            kept,
            key=lambda k: (
                1 if k["protected"] else 0,
                round(k["req"] - k["hist"], 3),
                1 if k["phs"] else 0,
                k["idx"],
            ),
        )
        kept = [k for k in kept if k["idx"] != victim["idx"]]
        dropped.append(victim)

    # Final single-span guard if > 62 tokens: keep tail (request end) or fallback?
    joined = " ".join(k["text"] for k in sorted(kept, key=lambda x: x["idx"]))
    ret_len = len(tokenizer.encode(joined, add_special_tokens=False))
    if ret_len > 62:
        # Keep tail 62 tokens of the single remaining long span
        ids = tokenizer.encode(joined, add_special_tokens=False)[-62:]
        return MethodOutput(
            method="conservative_discourse",
            processed_text=joined,
            fell_back_to_raw=False,
            fallback_reason=None,
            dropped_spans=tuple(d["text"] for d in sorted(dropped, key=lambda x: x["idx"])),
            kept_spans=(joined,),
            retained_content_tokens=len(ids),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
            use_tail_slice=True,
            tail_content_ids=tuple(int(x) for x in ids),
        )

    if not dropped:
        return MethodOutput(
            method="conservative_discourse",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="no_spans_removed",
            dropped_spans=(),
            kept_spans=tuple(spans),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    return MethodOutput(
        method="conservative_discourse",
        processed_text=joined,
        fell_back_to_raw=False,
        fallback_reason=None,
        dropped_spans=tuple(d["text"] for d in sorted(dropped, key=lambda x: x["idx"])),
        kept_spans=tuple(k["text"] for k in sorted(kept, key=lambda x: x["idx"])),
        retained_content_tokens=ret_len,
        original_content_tokens=orig_len,
        prep_latency_ms=0.0,
    )


# -----------------------------------------------------------------------------
# Candidate 2: `head_tail_guarded`
# -----------------------------------------------------------------------------

def apply_head_tail_guarded(text: str, tokenizer: object) -> MethodOutput:
    """Minimal safe prefix-drop on explicit dismissed history + head(18)+tail(44) for >64 tokens."""
    norm = normalize_placeholders(text.strip())
    ids = tokenizer.encode(norm, add_special_tokens=False)
    orig_len = len(ids)

    spans = _segment_clean(norm)
    # Only drop leading spans that are explicitly dismissed or strong historical anecdotes before a pivot
    pivot_idx: int | None = None
    for i, s in enumerate(spans):
        if i > 0 and (_CLAUSE_PIVOT_RE.search(s) or _DISMISSED_OUTCOME_RE.search(s)):
            pivot_idx = i
            break

    kept_spans = list(spans)
    dropped_spans: list[str] = []
    if pivot_idx is not None and len(spans) >= 2:
        prefix = spans[:pivot_idx]
        if all(
            (_STRONG_HIST_TEMPORAL_RE.search(p) or _DISMISSED_OUTCOME_RE.search(p) or _THIRD_PARTY_ANECDOTE_RE.search(p))
            and not _COLLOQUIAL_DEMAND_RE.search(p)
            and not _contains_sensitive_term(p)
            for p in prefix
        ):
            dropped_spans = prefix
            kept_spans = spans[pivot_idx:]

    candidate = " ".join(kept_spans)
    cand_ids = tokenizer.encode(candidate, add_special_tokens=False)
    if len(cand_ids) <= 62:
        if not dropped_spans:
            return MethodOutput(
                method="head_tail_guarded",
                processed_text=norm,
                fell_back_to_raw=True,
                fallback_reason="fits_within_64",
                dropped_spans=(),
                kept_spans=(norm,),
                retained_content_tokens=orig_len,
                original_content_tokens=orig_len,
                prep_latency_ms=0.0,
            )
        return MethodOutput(
            method="head_tail_guarded",
            processed_text=candidate,
            fell_back_to_raw=False,
            fallback_reason=None,
            dropped_spans=tuple(dropped_spans),
            kept_spans=tuple(kept_spans),
            retained_content_tokens=len(cand_ids),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    # For >62 content tokens after safe prefix drop: keep head(18) + tail(44) = 62 tokens
    # (captures early [ORDER_ID] / "do not cancel" / topic anchor + closing request!)
    sliced_ids = cand_ids[:18] + cand_ids[-44:]
    return MethodOutput(
        method="head_tail_guarded",
        processed_text=candidate,
        fell_back_to_raw=False,
        fallback_reason=None,
        dropped_spans=tuple(dropped_spans),
        kept_spans=tuple(kept_spans),
        retained_content_tokens=len(sliced_ids),
        original_content_tokens=orig_len,
        prep_latency_ms=0.0,
        use_tail_slice=True,
        tail_content_ids=tuple(int(x) for x in sliced_ids),
    )


# -----------------------------------------------------------------------------
# Candidate 3: `bge_clause_hybrid` (uses existing `bge-small-en-v1.5` encoder)
# -----------------------------------------------------------------------------

# Startup intent-anchor phrases derived solely from docs/design/intent-label-definitions.md (zero test leakage)
_INTENT_ANCHOR_TEXTS: tuple[str, ...] = (
    "check current shipping status location or arrival of my order",
    "cancel or stop an order before warehouse dispatch",
    "how many business days standard or express shipping delivery takes",
    "package lost stuck in transit delayed or marked delivered but never arrived",
    "shipping fee delivery charge or free shipping cart threshold",
    "return window policy rules conditions or return postage cost",
    "start a return or send an item back to the warehouse",
    "refund policy timelines business days to credit card or e-wallet",
    "request a refund or money back for a faulty or late order",
    "check status or progress of an approved pending refund",
    "payment declined double charge charged twice or checkout error",
    "speak to a live human agent customer representative or specialist",
    "change shipping address or modify an unshipped order",
    "package arrived crushed damaged broken or shattered",
    "item missing or left out from a delivered parcel",
    "received the wrong item instead of what was ordered",
    "exchange or swap item for a different size or color",
    "return an online purchase in person at a physical store branch",
    "accepted payment methods digital wallets cards or installments",
    "track a courier delivery with a tracking number",
)


class BgeClauseScorer:
    """Wraps existing bge-small-en-v1.5 encoder with precomputed intent-anchor embeddings."""

    def __init__(self, encoder_dir: Path) -> None:
        self.tokenizer = AutoTokenizer.from_pretrained(encoder_dir, local_files_only=True)
        self.model = AutoModel.from_pretrained(encoder_dir, local_files_only=True)
        self.model.eval()
        self.model.requires_grad_(False)
        self.anchor_matrix = self._encode_normalized(list(_INTENT_ANCHOR_TEXTS))

    def _encode_normalized(self, texts: list[str]) -> np.ndarray:
        inp = self.tokenizer(texts, padding=True, truncation=True, max_length=128, return_tensors="pt")
        with torch.no_grad():
            vecs = self.model(**inp).last_hidden_state[:, 0].cpu().numpy()
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1.0, norms)
        return vecs / norms

    def score_clauses(self, clauses: list[str]) -> list[float]:
        prefixed = [f"Represent this sentence for searching relevant passages: {c}" for c in clauses]
        vecs = self._encode_normalized(prefixed)
        sims = vecs @ self.anchor_matrix.T
        return [float(row.max()) for row in sims]


def apply_bge_clause_hybrid(text: str, tokenizer: object, bge: BgeClauseScorer) -> MethodOutput:
    """Hybrid: discourse segmentation + batched BGE clause relevance + deterministic safety guards."""
    norm = normalize_placeholders(text.strip())
    orig_len = len(tokenizer.encode(norm, add_special_tokens=False))
    spans = _segment_clean(norm)

    if len(spans) < 2:
        return MethodOutput(
            method="bge_clause_hybrid",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="single_span",
            dropped_spans=(),
            kept_spans=(norm,),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    # Fast gate: if <= 62 tokens AND no strong historical/dismissed cues, skip BGE completely
    has_any_hist = any(
        _STRONG_HIST_TEMPORAL_RE.search(s) or _DISMISSED_OUTCOME_RE.search(s) or _THIRD_PARTY_ANECDOTE_RE.search(s)
        for s in spans
    )
    if orig_len <= 62 and not has_any_hist:
        return MethodOutput(
            method="bge_clause_hybrid",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="short_clean_skip_bge",
            dropped_spans=(),
            kept_spans=tuple(spans),
            retained_content_tokens=orig_len,
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    bge_sims = bge.score_clauses(spans)
    max_sim = max(bge_sims)

    pivot_idx: int | None = None
    for i, s in enumerate(spans):
        if i > 0 and (_CLAUSE_PIVOT_RE.search(s) or _DISMISSED_OUTCOME_RE.search(s)):
            pivot_idx = i

    scored: list[dict[str, Any]] = []
    for i, (s, sim) in enumerate(zip(spans, bge_sims)):
        hist_framed = bool(
            _STRONG_HIST_TEMPORAL_RE.search(s)
            or _DISMISSED_OUTCOME_RE.search(s)
            or (_THIRD_PARTY_ANECDOTE_RE.search(s) and _PAST_VERB_RE.search(s) and not _PLACEHOLDER_TOKEN_RE.search(s))
        )
        dismissed = bool(_DISMISSED_OUTCOME_RE.search(s))
        demand = bool(_COLLOQUIAL_DEMAND_RE.search(s))
        neg = bool(_NEGATION_RE.search(s))
        sens = _contains_sensitive_term(s)
        phs = _PLACEHOLDER_TOKEN_RE.findall(s)
        symptom = bool(_ACTIVE_SYMPTOM_RE.search(s))

        # Hybrid score: BGE similarity relative to best clause + discourse/tense bias
        rel_sim = sim - max_sim  # <= 0.0
        score = 4.0 * sim
        if hist_framed:
            score -= 1.25
        if dismissed:
            score -= 1.25
        if pivot_idx is not None and i < pivot_idx and not (demand and _ACTIVE_CURRENT_RE.search(s)):
            score -= 0.5
        if demand and not dismissed:
            score += 0.8
        if _ACTIVE_CURRENT_RE.search(s):
            score += 0.6
        if sens and not dismissed:
            score += 2.0

        protected = bool(
            (sens and not dismissed)
            or (neg and not dismissed and not hist_framed)
            or (demand and not dismissed)
            or (symptom and not hist_framed)
        )
        scored.append(
            {
                "idx": i,
                "text": s,
                "sim": sim,
                "rel_sim": rel_sim,
                "score": score,
                "hist_framed": hist_framed,
                "dismissed": dismissed,
                "protected": protected,
                "phs": phs,
                "has_anaphor": bool(_ANAPHOR_RE.search(s)),
            }
        )

    keep_flags = [True] * len(spans)
    for info in scored:
        if info["protected"]:
            continue
        if info["hist_framed"] or info["dismissed"]:
            keep_flags[info["idx"]] = False
        elif orig_len > 62 and info["rel_sim"] < -0.05 and not info["phs"]:
            keep_flags[info["idx"]] = False

    # Restore unique non-historical placeholders if needed by anaphor
    kept_phs = {ph for i, info in enumerate(scored) if keep_flags[i] for ph in info["phs"]}
    for i, info in enumerate(scored):
        if not keep_flags[i] and info["phs"] and not info["dismissed"] and not _STRONG_HIST_TEMPORAL_RE.search(info["text"]):
            if any(p not in kept_phs for p in info["phs"]):
                keep_flags[i] = True
                kept_phs.update(info["phs"])

    kept = [info for i, info in enumerate(scored) if keep_flags[i]]
    dropped = [info for i, info in enumerate(scored) if not keep_flags[i]]
    if not kept:
        return MethodOutput(
            method="bge_clause_hybrid",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="no_clauses_kept",
            dropped_spans=(),
            kept_spans=tuple(spans),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    while len(kept) > 1:
        joined = " ".join(k["text"] for k in kept)
        if len(tokenizer.encode(joined, add_special_tokens=False)) <= 62:
            break
        victim = min(kept, key=lambda k: (1 if k["protected"] else 0, round(k["score"], 4), k["idx"]))
        kept = [k for k in kept if k["idx"] != victim["idx"]]
        dropped.append(victim)

    joined = " ".join(k["text"] for k in sorted(kept, key=lambda x: x["idx"]))
    ret_len = len(tokenizer.encode(joined, add_special_tokens=False))
    if ret_len > 62:
        ids = tokenizer.encode(joined, add_special_tokens=False)[-62:]
        return MethodOutput(
            method="bge_clause_hybrid",
            processed_text=joined,
            fell_back_to_raw=False,
            fallback_reason=None,
            dropped_spans=tuple(d["text"] for d in sorted(dropped, key=lambda x: x["idx"])),
            kept_spans=(joined,),
            retained_content_tokens=len(ids),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
            use_tail_slice=True,
            tail_content_ids=tuple(int(x) for x in ids),
        )

    if not dropped:
        return MethodOutput(
            method="bge_clause_hybrid",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="no_spans_removed",
            dropped_spans=(),
            kept_spans=tuple(spans),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    return MethodOutput(
        method="bge_clause_hybrid",
        processed_text=joined,
        fell_back_to_raw=False,
        fallback_reason=None,
        dropped_spans=tuple(d["text"] for d in sorted(dropped, key=lambda x: x["idx"])),
        kept_spans=tuple(k["text"] for k in sorted(kept, key=lambda x: x["idx"])),
        retained_content_tokens=ret_len,
        original_content_tokens=orig_len,
        prep_latency_ms=0.0,
    )


def main() -> None:
    torch.set_num_threads(2)
    data_dir = EXPERIMENT_DIR / "frozen_dataset"
    texts = [json.loads(line) for line in (data_dir / "texts.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    labels_list = [json.loads(line) for line in (data_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    labels_by_id = {row["id"]: row for row in labels_list}
    present_labels = sorted({row["true_intent"] for row in labels_list})

    model_dir = REPO_ROOT / "artifacts" / "models" / "candidates" / "fit3-v19"
    enc_dir = REPO_ROOT / ".local-run" / "release" / "index" / "encoder"

    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(model_dir, local_files_only=True)
    model.eval()
    model.requires_grad_(False)
    id2label = {int(k): str(v) for k, v in model.config.id2label.items()}

    bge = BgeClauseScorer(enc_dir)

    # Warmup DistilBERT and BGE
    for _ in range(5):
        inp = tokenizer("warmup message track [ORDER_ID]", max_length=64, padding="max_length", truncation=True, return_tensors="pt")
        with torch.no_grad():
            _ = model(**inp)
        _ = bge.score_clauses(["warmup message track [ORDER_ID]", "last month i returned a mug"])

    candidates = {
        "conservative_discourse": lambda t, tok: apply_conservative_discourse(t, tok),
        "head_tail_guarded": lambda t, tok: apply_head_tail_guarded(t, tok),
        "bge_clause_hybrid": lambda t, tok: apply_bge_clause_hybrid(t, tok, bge),
    }

    baseline_full = json.loads((EXPERIMENT_DIR / "results" / "fit3-v19_full_results.json").read_text(encoding="utf-8"))
    raw_head_recs = baseline_full["records"]["raw_head"]
    tail_64_recs = baseline_full["records"]["tail_64"]

    results_summary: dict[str, Any] = {}
    results_records: dict[str, Any] = {}

    for name, fn in candidates.items():
        records: list[dict[str, Any]] = []
        y_true: list[str] = []
        y_pred: list[str] = []

        for item in texts:
            rid = item["id"]
            text = item["text"]
            lbl = labels_by_id[rid]

            t0 = time.perf_counter()
            out = fn(text, tokenizer)
            prep_ms = (time.perf_counter() - t0) * 1000.0

            pred_label, conf, second_label, margin, eff_ids, model_ms = classify_one(
                out, tokenizer, model, id2label
            )
            sem = audit_semantic_preservation(out, lbl, eff_ids, tokenizer)
            correct = pred_label == lbl["true_intent"]

            y_true.append(lbl["true_intent"])
            y_pred.append(pred_label)
            records.append(
                {
                    "id": rid,
                    "category": lbl["category"],
                    "length_bucket": lbl["length_bucket"],
                    "true_intent": lbl["true_intent"],
                    "pred_intent": pred_label,
                    "confidence": conf,
                    "correct": correct,
                    "fell_back_to_raw": out.fell_back_to_raw,
                    "fallback_reason": out.fallback_reason,
                    "retained_content_tokens": len(eff_ids),
                    "original_content_tokens": out.original_content_tokens,
                    "prep_ms": prep_ms,
                    "model_ms": model_ms,
                    "total_ms": prep_ms + model_ms,
                    "processed_text": out.processed_text,
                    "dropped_spans": list(out.dropped_spans),
                    "semantic_audit": sem,
                }
            )

        results_records[name] = records
        n = len(records)
        acc = float(accuracy_score(y_true, y_pred))
        macro_f1 = float(f1_score(y_true, y_pred, labels=present_labels, average="macro", zero_division=0))
        cis = bootstrap_ci(y_true, y_pred, present_labels)

        # McNemar vs raw_head and tail_64
        w_rh = sum(1 for a, b in zip(records, raw_head_recs) if a["correct"] and not b["correct"])
        l_rh = sum(1 for a, b in zip(records, raw_head_recs) if not a["correct"] and b["correct"])
        w_t64 = sum(1 for a, b in zip(records, tail_64_recs) if a["correct"] and not b["correct"])
        l_t64 = sum(1 for a, b in zip(records, tail_64_recs) if not a["correct"] and b["correct"])

        by_cat = {}
        for cat in sorted({r["category"] for r in records}):
            sub = [r for r in records if r["category"] == cat]
            by_cat[cat] = {
                "accuracy": sum(1 for r in sub if r["correct"]) / len(sub),
                "mask_sem_fails": sum(1 for r in sub if r["semantic_audit"]["mask_stage_fail"]),
                "hi_wrong_070": sum(1 for r in sub if not r["correct"] and r["confidence"] >= 0.70),
            }

        by_len = {}
        for bkt in ("short_le_64", "long_gt_64"):
            sub = [r for r in records if r["length_bucket"] == bkt]
            by_len[bkt] = {"accuracy": sum(1 for r in sub if r["correct"]) / len(sub)}

        results_summary[name] = {
            "accuracy": acc,
            "accuracy_ci95": cis["accuracy_ci95"],
            "macro_f1": macro_f1,
            "avg_confidence": float(np.mean([r["confidence"] for r in records])),
            "correct_conf_ge_070": sum(1 for r in records if r["correct"] and r["confidence"] >= 0.70),
            "false_conf_ge_070": sum(1 for r in records if not r["correct"] and r["confidence"] >= 0.70),
            "false_conf_ge_095": sum(1 for r in records if not r["correct"] and r["confidence"] >= 0.95),
            "correct_conf_ge_095": sum(1 for r in records if r["correct"] and r["confidence"] >= 0.95),
            "avg_retained_tokens": float(np.mean([r["retained_content_tokens"] for r in records])),
            "fallback_count": sum(1 for r in records if r["fell_back_to_raw"]),
            "fallback_rate": sum(1 for r in records if r["fell_back_to_raw"]) / n,
            "fallback_reasons": dict(Counter(r["fallback_reason"] for r in records if r["fell_back_to_raw"])),
            "mask_stage_sem_fails": sum(1 for r in records if r["semantic_audit"]["mask_stage_fail"]),
            "mask_stage_breakdown": {
                "negation_lost": sum(1 for r in records if r["semantic_audit"]["lost_neg_mask"]),
                "entity_lost": sum(1 for r in records if r["semantic_audit"]["lost_ent_mask"]),
                "constraint_lost": sum(1 for r in records if r["semantic_audit"]["lost_const_mask"]),
                "anchor_lost": sum(1 for r in records if r["semantic_audit"]["anchor_loss_mask"]),
            },
            "e2e_64_sem_fails": sum(1 for r in records if r["semantic_audit"]["e2e_64_fail"]),
            "prep_p50_ms": float(np.percentile([r["prep_ms"] for r in records], 50)),
            "prep_p95_ms": float(np.percentile([r["prep_ms"] for r in records], 95)),
            "total_p50_ms": float(np.percentile([r["total_ms"] for r in records], 50)),
            "total_p95_ms": float(np.percentile([r["total_ms"] for r in records], 95)),
            "vs_raw_head": {"wins": w_rh, "losses": l_rh, "p": mcnemar_exact_p(w_rh, l_rh)},
            "vs_tail_64": {"wins": w_t64, "losses": l_t64, "p": mcnemar_exact_p(w_t64, l_t64)},
            "by_category": by_cat,
            "by_length": by_len,
        }

    out_path = EXPERIMENT_DIR / "results" / "shortlisted_candidates_fit3_v19.json"
    out_path.write_text(
        json.dumps({"summary": results_summary, "records": results_records}, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(results_summary, indent=2))


if __name__ == "__main__":
    main()
