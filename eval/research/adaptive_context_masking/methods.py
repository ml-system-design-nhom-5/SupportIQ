"""Isolated intent preprocessing & context masking methods for validation.

Compares:
1. `raw_head`: First-64-token truncation (current production DistilBERT behavior).
2. `tail_64`: Last-64-token truncation (`[CLS]` + last 62 content tokens + `[SEP]`).
3. `context_masking`: Baseline clause-level masking mirroring `docs/design/runtime-judge-and-clause-masking.md`.
4. `adaptive_context_masking`: Discourse-aware, constraint-preserving adaptive context masking
   with uncertainty fallback and strict <=64 DistilBERT token budget enforcement.

No FastText, no DistilBERT weight/tokenizer changes, and zero imports from production packages.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

PLACEHOLDER_TYPES: tuple[str, ...] = (
    "NAME",
    "EMAIL",
    "PHONE",
    "CARD",
    "ADDRESS",
    "ORDER_ID",
    "TRACKING_ID",
    "TRANSACTION_ID",
    "LITERAL",
)
_NUMBERED_PH = re.compile(r"\[(" + "|".join(PLACEHOLDER_TYPES) + r")_[1-9][0-9]{0,2}\]")
_PLACEHOLDER_TOKEN_RE = re.compile(r"\[(?:" + "|".join(PLACEHOLDER_TYPES) + r")\]")

_SENSITIVE_TERMS: tuple[str, ...] = (
    "fraud",
    "fraudulent",
    "defraud",
    "defrauded",
    "lawsuit",
    "legal action",
    "legal dispute",
    "legal claim",
    "attorney",
    "lawyer",
    "court",
    "chargeback",
    "dispute",
    "disputed",
    "disputes",
    "unauthorized",
    "not authorized",
    "policy exception",
    "refund exception",
    "return exception",
    "order exception",
    "manager exception",
    "supervisor exception",
    "make an exception",
    "make exception",
    "request an exception",
    "request exception",
    "exception",
)


def normalize_placeholders(text: str) -> str:
    """Map `[TYPE_n]` to `[TYPE]`, matching fit3-v19 preprocessing."""
    return _NUMBERED_PH.sub(lambda m: f"[{m.group(1)}]", text)


@dataclass(frozen=True, slots=True)
class MethodOutput:
    """Output of a preprocessing/masking method prior to DistilBERT classification."""

    method: str
    processed_text: str
    fell_back_to_raw: bool
    fallback_reason: str | None
    dropped_spans: tuple[str, ...]
    kept_spans: tuple[str, ...]
    retained_content_tokens: int
    original_content_tokens: int
    prep_latency_ms: float
    # For tail_64, tokenization selects the tail content tokens directly.
    use_tail_slice: bool = False
    tail_content_ids: tuple[int, ...] = ()


# =============================================================================
# Baseline `context_masking` (existing clause-masking design)
# =============================================================================

_CM_CLAUSE_SEP = re.compile(r"(?:[,.;!?](?=\s|$)|\s+(?:and|but|so|then|also)\s+)", re.IGNORECASE)
_CM_REQUEST_CUES = re.compile(
    r"(?:\?|\b(?:please|i want|i'd like|i would like|i need|want to|need to|like to|"
    r"let me know|tell me|send me|help me|connect me|show me|give me|"
    r"how|what|when|where|why|which|who|can|could|would|will|should|may|"
    r"cancel|track|refund|check|stop|send|tell|explain|update|start|change|"
    r"close|give|return|connect|reset|add|show|find|confirm|reimburse|swap)\b)",
    re.IGNORECASE,
)
_CM_TOPIC_WORDS = re.compile(
    r"\b(?:order|orders|purchase|package|parcel|shipment|delivery|shipping|postage|courier|"
    r"refund|refunds|reimbursement|payout|return|returns|returning|payment|payments|card|"
    r"charge|charged|debited|item|items|product|size|address|tracking|warehouse|depot|"
    r"agent|human|representative|specialist|account|invoice|fee|fees|cost|costs|price|"
    r"policy|window|damaged|broken|crushed|shattered|missing|wrong|exchange)\b",
    re.IGNORECASE,
)


def _contains_sensitive_term(text: str) -> bool:
    low = text.lower()
    return any(re.search(rf"\b{re.escape(term)}\b", low) for term in _SENSITIVE_TERMS)


def apply_context_masking_baseline(text: str, tokenizer: object) -> MethodOutput:
    """Apply the existing clause-level masking rule from the runtime clause-masking design."""
    norm = normalize_placeholders(text.strip())
    orig_len = len(tokenizer.encode(norm, add_special_tokens=False))

    raw_clauses = [c.strip(" ,.;:-") for c in _CM_CLAUSE_SEP.split(norm) if c and c.strip(" ,.;:-")]
    if len(raw_clauses) < 2:
        return MethodOutput(
            method="context_masking",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="single_clause_unsplit",
            dropped_spans=(),
            kept_spans=(norm,),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    kept: list[str] = []
    dropped: list[str] = []
    for clause in raw_clauses:
        has_sensitive = _contains_sensitive_term(clause)
        words = clause.split()
        has_signal = bool(
            _CM_REQUEST_CUES.search(clause)
            or _CM_TOPIC_WORDS.search(clause)
            or _PLACEHOLDER_TOKEN_RE.search(clause)
            or has_sensitive
        )
        if has_sensitive or (len(words) >= 3 and has_signal):
            kept.append(clause)
        else:
            dropped.append(clause)

    if not kept or not dropped:
        reason = "no_clauses_kept" if not kept else "all_clauses_kept"
        return MethodOutput(
            method="context_masking",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason=reason,
            dropped_spans=(),
            kept_spans=tuple(raw_clauses),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    joined = " ".join(kept)
    ret_len = len(tokenizer.encode(joined, add_special_tokens=False))
    return MethodOutput(
        method="context_masking",
        processed_text=joined,
        fell_back_to_raw=False,
        fallback_reason=None,
        dropped_spans=tuple(dropped),
        kept_spans=tuple(kept),
        retained_content_tokens=min(ret_len, 62),
        original_content_tokens=orig_len,
        prep_latency_ms=0.0,
    )


# =============================================================================
# Improved `adaptive_context_masking`
# =============================================================================

_PUNCT_SPLIT_RE = re.compile(r"(?<=[.!?;—\n])\s+|(?<=--)\s+|,\s+")

# Discourse pivots that often introduce the active request or mark a transition in run-ons.
_PIVOT_RE = re.compile(
    r"\b(?:"
    r"anyway|however|nevertheless|meanwhile|instead|fast forward|"
    r"my real (?:issue|question|problem)|the real (?:issue|problem)|the problem is|the issue now is|"
    r"what i (?:actually )?need|my actual question|forget all(?: of that)?|forget (?:that|updating|an exchange)|"
    r"ignore that|never mind(?: that)?|unrelated(?: though)?|"
    r"right now|this time|today|currently|at the moment|now|"
    r"unfortunately|except|honestly|frankly|actually"
    r")\b",
    re.IGNORECASE,
)

_RUNON_CLAUSE_SPLIT_RE = re.compile(
    r"(?i)\s+(?=(?:"
    r"anyway|however|meanwhile|instead|actually|unfortunately|except|honestly|"
    r"right now|this time|by the way|on the other hand|apart from that|"
    r"so\s+(?:please|can|could|would|why|where|when|how|what|i\s)|"
    r"but\s+(?:today|now|this|nothing|there|they|it|my|i|the|none|nobody)|"
    r"and\s+(?:now|today|also|by the way|please|i\s+just|nothing|none)|"
    r"then\s+i|also\s+(?:can|could|do|what|how|why|let me|tell me)|"
    r"can you|could you|would you|please\s+(?:cancel|stop|halt|call|refund|reimburse|transfer|connect|put|check|tell|help|update|switch)|"
    r"how many|how long|how much|why (?:am i|was|did|does|is)|where is|when is"
    r")\b)"
)

_LONG_SPAN_FALLBACK_SPLIT_RE = re.compile(
    r"(?i)\s+(?=(?:because|since|while|when|after|before|until|where|which|yet)\b)"
)

_HIST_TEMPORAL_RE = re.compile(
    r"\b(?:"
    r"last (?:week|month|year|spring|summer|fall|autumn|winter|time)|"
    r"two (?:weeks|months|years) ago|a couple of weeks ago|a while (?:ago|back)|"
    r"earlier this (?:year|month|spring|summer|week)|"
    r"back in (?:january|february|march|april|may|june|july|august|september|october|november|december)|"
    r"in (?:january|february|march|april|may|june|july|august|september|october|november|december)|"
    r"in the past|previously|formerly|used to|long ago|on my previous order|"
    r"last winter|last fall|last summer|last spring|earlier i (?:asked|checked|tracked|updated|cancelled|thought)"
    r")\b",
    re.IGNORECASE,
)

_THIRD_PARTY_STORY_RE = re.compile(
    r"\b(?:"
    r"my (?:friend|coworker|colleague|neighbor|cousin|aunt|uncle|brother|sister|partner|husband|wife|mom|dad|mother|father|brother's|sister's|neighbor's|friend's|coworker's)|"
    r"a friend|she told me|he warned me|she spent|he spent"
    r")\b",
    re.IGNORECASE,
)

_DISMISSED_HISTORY_RE = re.compile(
    r"\b(?:"
    r"settled now|resolved|water under the bridge|old news|behind me|sorted out|all sorted|"
    r"without any trouble|without a (?:single )?hitch|no issue there|went great|handled smoothly|"
    r"worked immediately|dropped off after|bounced back|ignore that|forget all|never mind|"
    r"unrelated|nothing to do with|not why i am messaging|neither of those|none of those|"
    r"already (?:received my refund|got my refund|got his refund|refunded|cancelled|settled|read your)|"
    r"totally separate|completely unrelated"
    r")\b",
    re.IGNORECASE,
)

_PLEASANTRY_BIO_RE = re.compile(
    r"\b(?:"
    r"hello|hi there|hi team|hi support|good morning|good afternoon|good evening|hey(?: there)?|"
    r"hope your week|sorry to bug|thank you for|appreciated getting|thanks|"
    r"loyal customer|renovating|pantry|dinner|wedding|anniversary|birthday|graduation|"
    r"camping trip|scout trip|conference|commuter train|subway transfers|lunch break|coffee|"
    r"spare room|guest bedroom|moving back|home studio|apartment hallway|new remote job"
    r")\b",
    re.IGNORECASE,
)

_ACTIVE_TEMPORAL_RE = re.compile(
    r"\b(?:"
    r"right now|today|tonight|this morning|this afternoon|this evening|currently|at the moment|"
    r"this time|so far|anymore|minutes ago|seconds ago|just now|just placed|just ordered|"
    r"just clicked|just hit|just tried|still (?:shows|says|waiting|pending|frozen|stuck|has|hasn't|hasnt|unchanged|unpaid)"
    r")\b",
    re.IGNORECASE,
)

_EXPLICIT_REQUEST_RE = re.compile(
    r"(?:\?|\b(?:"
    r"can you|could you|would you|will you|is it still possible|is there|"
    r"please|i want|i'd like|i would like|i need|i just want|i only need|i would rather|"
    r"how many|how long|how much|what (?:payment|items|are the|is the)|which (?:payment|digital)|"
    r"why (?:am i|was|did|does|is)|where (?:is|does|did)|when (?:is|will|does)|"
    r"cancel|call off|stop|halt|refund|reimburse|money back|money returned|payout|"
    r"return|send (?:it |these |them )?back|head back|go back|drop (?:it |the .* )?off|"
    r"swap|exchange|update|switch|change|transfer me|connect me|put me through|"
    r"live (?:agent|specialist|representative|team)|real person|actual human|human agent|"
    r"somebody on your desk|check (?:the|whether|if|on|where)|look up|investigate|fix this"
    r")\b)",
    re.IGNORECASE,
)

_ACTIVE_SYMPTOM_RE = re.compile(
    r"\b(?:"
    r"charged twice|double charge|debited twice|two pending|two identical|two charges|pulled two|"
    r"alerted me twice|declined|payment failed|rejecting payment|failing at checkout|"
    r"gateway timeout|timed out|froze|freezes|blank|zero orders|zero order|no order|no confirmation|no receipt|"
    r"never arrived|nothing arrived|no parcel|nothing is outside|zero boxes|nobody walked|"
    r"not arrived|not moved|hasn't moved|hasnt moved|stuck|frozen|lost|attempted delivery failed|"
    r"crushed|shattered|smashed|cracked|dented|dent|broken|torn|leaks|sparks|smoked|dead|"
    r"refuses to|missing|left out|only three|instead of|rather than|awaiting payment|unpaid|"
    r"not budged|unchanged|nothing pending|surcharge|delivery charge|delivery fee|shipping fee|"
    r"courier line|courier charge"
    r")\b",
    re.IGNORECASE,
)

_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|nothing|none|zero|without|neither|nor|nobody|"
    r"don't|dont|didn't|didnt|doesn't|doesn't|hasn't|hasnt|haven't|havent|"
    r"won't|wont|can't|cant|couldn't|shouldn't)\b",
    re.IGNORECASE,
)

_CONSTRAINT_RE = re.compile(
    r"\b(?:"
    r"in store|retail store|store counter|physical store|branch|boutique|showroom|"
    r"by post|by courier|online|standard|express|priority|regular ground|"
    r"opened|unopened|unworn|sealed|tags|thirty days|30 days|business days|weekdays|"
    r"visa|debit card|e-wallet|wallet|apple pay|installments|store credit|"
    r"do not cancel|not cancel|not asking for|not a cancellation|do not want|"
    r"instead of|rather than|twice|double|address|destination"
    r")\b",
    re.IGNORECASE,
)


def _segment_discourse(text: str) -> list[str]:
    """Segment both punctuated prose and unpunctuated run-ons into discourse spans."""
    raw_parts = [p.strip(" ,.;:-") for p in _PUNCT_SPLIT_RE.split(text) if p and p.strip(" ,.;:-")]
    spans: list[str] = []
    for part in raw_parts:
        subparts = [s.strip(" ,.;:-") for s in _RUNON_CLAUSE_SPLIT_RE.split(part) if s and s.strip(" ,.;:-")]
        # Re-merge tiny fragments (< 3 words) onto an adjacent span unless it carries a sensitive term.
        merged: list[str] = []
        for sub in subparts:
            if merged and len(sub.split()) < 3 and not _contains_sensitive_term(sub):
                merged[-1] = f"{merged[-1]} {sub}"
            elif merged and len(merged[-1].split()) < 3 and not _contains_sensitive_term(merged[-1]):
                merged[-1] = f"{merged[-1]} {sub}"
            else:
                merged.append(sub)
        for item in merged:
            if len(item.split()) > 24:
                chunks = [
                    c.strip(" ,.;:-")
                    for c in _LONG_SPAN_FALLBACK_SPLIT_RE.split(item)
                    if c and c.strip(" ,.;:-")
                ]
                if len(chunks) > 1:
                    spans.extend(chunks)
                else:
                    spans.append(item)
            else:
                spans.append(item)
    return spans or [text.strip()]


@dataclass(frozen=True, slots=True)
class _ScoredSpan:
    idx: int
    text: str
    req_score: float
    hist_score: float
    protected: bool
    has_pivot: bool
    has_placeholder: bool
    has_negation: bool
    has_constraint: bool

    @property
    def net_score(self) -> float:
        return self.req_score - self.hist_score


_PAST_NARRATIVE_VERB_RE = re.compile(
    r"\b(?:got|had|was|were|went|came|arrived|waited|returned|cancelled|canceled|asked|"
    r"checked|tracked|updated|paid|charged|received|ordered|bought|placed|spoke|sent|dropped|"
    r"handled|worked|cleared|posted|showed|listed|failed|missed|settled)\b",
    re.IGNORECASE,
)
_ACTIVE_DEMAND_RE = re.compile(
    r"(?:\?|\b(?:please|can you|could you|would you|will you|is it still possible|"
    r"i want|i'd like|i would like|i need|i just want|i only need|i would rather|"
    r"i expect|how many|how long|how much|why (?:am i|was|did|does|is)|where (?:is|does|did)|"
    r"when (?:is|will|does)|what (?:payment|items|are the|is the)|which (?:payment|digital)|"
    r"do you accept|do you take|transfer me|connect me|put me through)\b)",
    re.IGNORECASE,
)


def _score_spans(spans: Sequence[str]) -> list[_ScoredSpan]:
    """Score each discourse span for current-request salience vs historical/filler noise."""
    pivot_idx: int | None = None
    for idx, span in enumerate(spans):
        if _PIVOT_RE.search(span) or _DISMISSED_HISTORY_RE.search(span):
            # Track the latest strong transition into the active topic.
            if idx > 0 or _DISMISSED_HISTORY_RE.search(span):
                pivot_idx = idx

    scored: list[_ScoredSpan] = []
    n = len(spans)
    for idx, span in enumerate(spans):
        hist = 0.0
        req = 0.0

        has_hist_temp = bool(_HIST_TEMPORAL_RE.search(span))
        has_third_party = bool(_THIRD_PARTY_STORY_RE.search(span))
        has_dismissed = bool(_DISMISSED_HISTORY_RE.search(span))
        has_pleasantry = bool(_PLEASANTRY_BIO_RE.search(span))
        has_pivot = bool(_PIVOT_RE.search(span))
        has_past_verb = bool(_PAST_NARRATIVE_VERB_RE.search(span))

        has_active_temp = bool(_ACTIVE_TEMPORAL_RE.search(span))
        has_active_demand = bool(_ACTIVE_DEMAND_RE.search(span))
        has_req_cue = bool(_EXPLICIT_REQUEST_RE.search(span))
        has_symptom = bool(_ACTIVE_SYMPTOM_RE.search(span))
        has_neg = bool(_NEGATION_RE.search(span))
        has_const = bool(_CONSTRAINT_RE.search(span))
        has_ph = bool(_PLACEHOLDER_TOKEN_RE.search(span))
        has_sens = _contains_sensitive_term(span)

        # Is this span framed as a past/third-party/settled narrative rather than a live demand?
        before_pivot = pivot_idx is not None and idx < pivot_idx
        historical_framing = (
            has_hist_temp
            or has_dismissed
            or (has_third_party and has_past_verb and not has_ph)
            or (before_pivot and has_past_verb and not has_active_temp and not has_active_demand)
        )

        if has_hist_temp:
            hist += 2.25
        if has_third_party:
            hist += 1.5 if not (has_ph or has_active_demand) else 0.75
        if has_dismissed:
            hist += 2.5
        if has_pleasantry and not (has_active_demand or has_symptom or has_ph):
            hist += 1.25
        if before_pivot and not (has_active_demand and has_active_temp):
            hist += 1.5

        if has_active_demand:
            req += 2.75
        elif has_req_cue and not historical_framing:
            req += 2.25
        elif has_req_cue and historical_framing:
            # Topic/action words inside a past story (e.g. "got a refund", "cancelled an order")
            # get only minimal weight so they do not masquerade as the active request.
            req += 0.25

        if has_symptom and not (historical_framing and not has_active_temp):
            req += 2.5
        if has_active_temp:
            req += 1.5
        if has_const and not (historical_framing and not has_active_temp):
            req += 1.0
        if has_ph:
            # Placeholders in non-historical spans anchor the active ticket entity.
            req += 1.25 if not historical_framing else 0.25
        if has_neg and (has_active_demand or (has_symptom and not historical_framing) or (has_const and not historical_framing) or (has_ph and not historical_framing)):
            req += 1.25
        if has_sens and not has_dismissed:
            req += 3.0 if not historical_framing else 0.75

        # Late-position prior: in multi-span narratives, the closing spans more often hold the ask.
        if n >= 3 and idx >= n - 2 and hist < 1.5:
            req += 0.4

        # Protect spans carrying sensitive terms (unless explicitly dismissed), active negations+constraints,
        # or strong current demands/symptoms not inside historical framing.
        is_protected = bool(
            (has_sens and not has_dismissed and not historical_framing)
            or (has_neg and (has_active_demand or ((has_symptom or has_const) and not historical_framing)) and not has_dismissed)
            or (has_active_demand and not has_dismissed)
            or (has_symptom and not historical_framing)
        )

        scored.append(
            _ScoredSpan(
                idx=idx,
                text=span,
                req_score=req,
                hist_score=hist,
                protected=is_protected,
                has_pivot=has_pivot,
                has_placeholder=has_ph,
                has_negation=has_neg,
                has_constraint=has_const,
            )
        )
    return scored


def _trim_single_span_to_budget(span: str, tokenizer: object, max_content_tokens: int = 62) -> str:
    """Trim leading filler from a single oversized span while keeping its tail request."""
    words = span.split()
    if len(tokenizer.encode(span, add_special_tokens=False)) <= max_content_tokens:
        return span
    # Binary/linear trim from the front (requests in long single spans typically sit toward the end).
    lo = 0
    hi = len(words) - 1
    best = " ".join(words[-max(1, max_content_tokens // 2) :])
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = " ".join(words[mid:])
        tok_len = len(tokenizer.encode(candidate, add_special_tokens=False))
        if tok_len <= max_content_tokens:
            best = candidate
            hi = mid - 1
        else:
            lo = mid + 1
    return best


def _enforce_token_budget(
    kept: list[_ScoredSpan],
    tokenizer: object,
    max_content_tokens: int = 62,
) -> tuple[list[_ScoredSpan], list[_ScoredSpan]]:
    """Prune lowest-salience non-essential spans until DistilBERT subwords <= 62 (64 with CLS/SEP)."""
    pruned: list[_ScoredSpan] = []
    current = list(kept)

    while len(current) > 1:
        joined = " ".join(s.text for s in current)
        if len(tokenizer.encode(joined, add_special_tokens=False)) <= max_content_tokens:
            return current, pruned
        # Pick the lowest-value span to drop: prefer unprotected, lowest net_score, earliest index.
        candidates = sorted(
            current,
            key=lambda s: (
                1 if s.protected else 0,
                round(s.net_score, 3),
                1 if s.has_placeholder else 0,
                1 if s.has_constraint else 0,
                s.idx,
            ),
        )
        victim = candidates[0]
        current = [s for s in current if s.idx != victim.idx]
        pruned.append(victim)

    if current:
        only = current[0]
        trimmed_text = _trim_single_span_to_budget(only.text, tokenizer, max_content_tokens)
        if trimmed_text != only.text:
            current = [
                _ScoredSpan(
                    idx=only.idx,
                    text=trimmed_text,
                    req_score=only.req_score,
                    hist_score=only.hist_score,
                    protected=only.protected,
                    has_pivot=only.has_pivot,
                    has_placeholder=only.has_placeholder,
                    has_negation=only.has_negation,
                    has_constraint=only.has_constraint,
                )
            ]
    return current, pruned


def apply_adaptive_context_masking(text: str, tokenizer: object) -> MethodOutput:
    """Apply discourse-aware, constraint-preserving adaptive context masking."""
    norm = normalize_placeholders(text.strip())
    orig_len = len(tokenizer.encode(norm, add_special_tokens=False))

    spans = _segment_discourse(norm)
    if len(spans) < 2:
        if orig_len <= 62:
            return MethodOutput(
                method="adaptive_context_masking",
                processed_text=norm,
                fell_back_to_raw=True,
                fallback_reason="single_span_fits_budget",
                dropped_spans=(),
                kept_spans=(norm,),
                retained_content_tokens=orig_len,
                original_content_tokens=orig_len,
                prep_latency_ms=0.0,
            )
        # Over 64 tokens with no segment breaks: trim to last 62 tokens as fallback vs raw?
        # Requirement: fall back to raw input when relevance is uncertain.
        return MethodOutput(
            method="adaptive_context_masking",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="uncertain_single_span_over_64",
            dropped_spans=(),
            kept_spans=(norm,),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    scored = _score_spans(spans)

    kept: list[_ScoredSpan] = []
    dropped: list[_ScoredSpan] = []
    for s in scored:
        # Clearly historical / background / pleasantry span with no active request/protection:
        if not s.protected and (
            (s.hist_score >= 1.5 and s.req_score <= 0.5)
            or (s.hist_score - s.req_score >= 1.5)
            or (orig_len > 62 and s.hist_score >= 1.0 and s.req_score == 0.0)
        ):
            dropped.append(s)
        else:
            kept.append(s)

    # Uncertainty fallback checks:
    if not kept:
        return MethodOutput(
            method="adaptive_context_masking",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="no_request_spans_kept",
            dropped_spans=(),
            kept_spans=tuple(spans),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    max_kept_req = max(s.req_score for s in kept)
    if max_kept_req < 1.0:
        return MethodOutput(
            method="adaptive_context_masking",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="uncertain_request_signal",
            dropped_spans=(),
            kept_spans=tuple(spans),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    # If the original fits <= 64 tokens AND nothing has strong historical/background evidence,
    # abstain so we don't drop context on clean/indirect short messages.
    max_dropped_hist = max((s.hist_score for s in dropped), default=0.0)
    if orig_len <= 62 and (not dropped or max_dropped_hist < 1.25):
        return MethodOutput(
            method="adaptive_context_masking",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="short_without_clear_noise",
            dropped_spans=(),
            kept_spans=tuple(spans),
            retained_content_tokens=orig_len,
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    # Enforce strict <= 64 DistilBERT token budget (<= 62 content tokens)
    final_kept, budget_pruned = _enforce_token_budget(kept, tokenizer, max_content_tokens=62)
    all_dropped = dropped + budget_pruned
    if not all_dropped:
        return MethodOutput(
            method="adaptive_context_masking",
            processed_text=norm,
            fell_back_to_raw=True,
            fallback_reason="no_spans_removed",
            dropped_spans=(),
            kept_spans=tuple(spans),
            retained_content_tokens=min(orig_len, 62),
            original_content_tokens=orig_len,
            prep_latency_ms=0.0,
        )

    joined = " ".join(s.text for s in sorted(final_kept, key=lambda x: x.idx))
    ret_len = len(tokenizer.encode(joined, add_special_tokens=False))
    assert ret_len <= 62, f"Budget invariant violated: {ret_len} > 62"

    return MethodOutput(
        method="adaptive_context_masking",
        processed_text=joined,
        fell_back_to_raw=False,
        fallback_reason=None,
        dropped_spans=tuple(s.text for s in sorted(all_dropped, key=lambda x: x.idx)),
        kept_spans=tuple(s.text for s in sorted(final_kept, key=lambda x: x.idx)),
        retained_content_tokens=ret_len,
        original_content_tokens=orig_len,
        prep_latency_ms=0.0,
    )


def apply_raw_head(text: str, tokenizer: object) -> MethodOutput:
    """Existing raw first-64-token truncation."""
    norm = normalize_placeholders(text.strip())
    orig_len = len(tokenizer.encode(norm, add_special_tokens=False))
    return MethodOutput(
        method="raw_head",
        processed_text=norm,
        fell_back_to_raw=False,
        fallback_reason=None,
        dropped_spans=(),
        kept_spans=(norm,),
        retained_content_tokens=min(orig_len, 62),
        original_content_tokens=orig_len,
        prep_latency_ms=0.0,
        use_tail_slice=False,
    )


def apply_tail_64(text: str, tokenizer: object) -> MethodOutput:
    """Last-64-token truncation (`[CLS]` + last 62 content tokens + `[SEP]`)."""
    norm = normalize_placeholders(text.strip())
    ids = tokenizer.encode(norm, add_special_tokens=False)
    orig_len = len(ids)
    kept_ids = ids[-62:]
    decoded_tail = tokenizer.decode(kept_ids, skip_special_tokens=False)
    return MethodOutput(
        method="tail_64",
        processed_text=decoded_tail,
        fell_back_to_raw=False,
        fallback_reason=None,
        dropped_spans=(),
        kept_spans=(decoded_tail,),
        retained_content_tokens=len(kept_ids),
        original_content_tokens=orig_len,
        prep_latency_ms=0.0,
        use_tail_slice=True,
        tail_content_ids=tuple(int(x) for x in kept_ids),
    )
