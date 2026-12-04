"""Unit tests verifying invariants of the isolated context masking experiment."""

from __future__ import annotations

import sys
from pathlib import Path

from transformers import AutoTokenizer

EXPERIMENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXPERIMENT_DIR.parent.parent
sys.path.insert(0, str(EXPERIMENT_DIR))

from methods import (  # noqa: E402
    apply_adaptive_context_masking,
    apply_context_masking_baseline,
    apply_raw_head,
    apply_tail_64,
)

MODEL_DIR = REPO_ROOT / "artifacts" / "models" / "candidates" / "fit3-v19"
TOKENIZER = AutoTokenizer.from_pretrained(MODEL_DIR, local_files_only=True)


def test_raw_head_and_tail_64_respect_64_token_budget() -> None:
    long_msg = " ".join(["hello"] * 120) + " please cancel [ORDER_ID_1]"
    r_head = apply_raw_head(long_msg, TOKENIZER)
    r_tail = apply_tail_64(long_msg, TOKENIZER)
    assert r_head.retained_content_tokens == 62
    assert r_tail.retained_content_tokens == 62
    order_ids = tuple(TOKENIZER.encode("[ORDER_ID]", add_special_tokens=False))
    # Verify exact subword ID sequence for [ORDER_ID] is preserved in tail_content_ids
    n = len(order_ids)
    assert any(r_tail.tail_content_ids[i : i + n] == order_ids for i in range(len(r_tail.tail_content_ids) - n + 1))


def test_adaptive_masking_drops_short_misleading_history() -> None:
    msg = (
        "Last month my coworker got a refund on a broken mug, anyway today I just want to "
        "check where [ORDER_ID_1] is right now."
    )
    res = apply_adaptive_context_masking(msg, TOKENIZER)
    assert not res.fell_back_to_raw
    assert "[ORDER_ID]" in res.processed_text
    assert "refund" not in res.processed_text.lower()
    assert res.retained_content_tokens <= 62


def test_adaptive_masking_handles_unpunctuated_run_on_over_64_tokens() -> None:
    msg = (
        "hey sorry to bug you i am renovating our downstairs kitchen with a guest bathroom before our family "
        "visits next weekend we spent all morning painting the trim picking out matching brass cabinet "
        "handles from three local hardware shops around town before placing a big purchase online anyway "
        "right now i just need to cancel [ORDER_ID_1] before anybody packs it"
    )
    res_base = apply_context_masking_baseline(msg, TOKENIZER)
    res_adv = apply_adaptive_context_masking(msg, TOKENIZER)
    assert res_adv.original_content_tokens > 62
    assert res_base.fell_back_to_raw
    assert not res_adv.fell_back_to_raw
    assert "cancel" in res_adv.processed_text.lower()
    assert "[ORDER_ID]" in res_adv.processed_text
    assert res_adv.retained_content_tokens <= 62


def test_adaptive_masking_preserves_negations_and_sensitive_terms() -> None:
    msg = (
        "Last fall I asked about shipping speeds, unrelated though. Do NOT cancel [ORDER_ID_1], "
        "I have a chargeback dispute and only want to update the address to [ADDRESS_1]."
    )
    res = apply_adaptive_context_masking(msg, TOKENIZER)
    low = res.processed_text.lower()
    assert "not" in low
    assert "chargeback" in low
    assert "dispute" in low
    assert "[ORDER_ID]" in res.processed_text
    assert "[ADDRESS]" in res.processed_text
    assert res.retained_content_tokens <= 62


def test_adaptive_masking_falls_back_when_short_and_uncertain() -> None:
    msg = "The coffee grinder jammed on its first use."
    res = apply_adaptive_context_masking(msg, TOKENIZER)
    assert res.fell_back_to_raw
    assert res.processed_text == msg


def test_adaptive_masking_deterministic_and_bounded() -> None:
    msg = (
        "Two years ago my sister waited forever on a late box, and last month my friend returned "
        "a sweater at the store, and last week my neighbor had a payment glitch. Today my kettle "
        "from [ORDER_ID_1] leaks water out the seam and I want a refund please."
    )
    r1 = apply_adaptive_context_masking(msg, TOKENIZER)
    r2 = apply_adaptive_context_masking(msg, TOKENIZER)
    assert r1 == r2
    assert r1.retained_content_tokens <= 62
