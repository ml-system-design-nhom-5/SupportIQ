"""Unit tests for hardened grounding verification and conversational allowances."""

import pytest

from app.drafting import DraftRequest, OrderFact, PolicySource, TokenUsage, WrittenDraft
from app.suggestions.application.release_pipeline import order_facts
from app.suggestions.domain import (
    MoneyAmount,
    OrderFacts,
)
from app.suggestions.domain.grounding import (
    GROUNDING_FAILED,
    DraftCheckError,
    check_draft,
)

EXPECTED_SEGMENTS = 3


def _written(text: str, *cited: str, clarification: bool = False) -> WrittenDraft:
    return WrittenDraft(
        text=text, cited_source_ids=cited, is_clarification=clarification, usage=TokenUsage(1, 1)
    )


def test_polite_greeting_and_closing_allowed_without_citation() -> None:
    request = DraftRequest(
        message="Hello, can you help me?",
        intent="return_policy",
        policy_sources=(
            PolicySource(
                source_id="S1",
                document_id="POL-001",
                version="1.0",
                title="Return Policy",
                snippet="Returns are allowed within 30 days.",
            ),
        ),
        order_facts=(),
        requires_authority=False,
    )
    written = _written(
        "Hello, thank you for reaching out to Demo Shop Support!\n\n"
        "Returns are allowed within 30 days [S1].\n\n"
        "Best regards, Demo Shop Customer Care.",
        "S1",
    )
    draft = check_draft(written, request, uncited_segment_max_chars=40)
    assert len(draft.segments) == EXPECTED_SEGMENTS
    assert draft.segments[0].text == "Hello, thank you for reaching out to Demo Shop Support!"
    assert draft.segments[2].text == "Best regards, Demo Shop Customer Care."


def test_order_facts_money_formatting_usd_and_vnd() -> None:
    facts = OrderFacts(
        order_status="delivered",
        order_total=MoneyAmount(amount_minor=2550, currency="USD"),
        refund_amount=MoneyAmount(amount_minor=500000, currency="VND"),
    )
    order_fact_tuples = order_facts(facts, first_source=1)
    fact_dict = {f.field: f.value for f in order_fact_tuples}

    assert fact_dict["order_status"] == "delivered"
    assert fact_dict["order_total"] == "$25.50"
    assert fact_dict["refund_amount"] == "500,000 VND"


def test_draft_citing_formatted_money_passes() -> None:
    request = DraftRequest(
        message="Check my refund amount.",
        intent="refund_status",
        policy_sources=(),
        order_facts=(OrderFact(source_id="S1", field="refund_amount", value="$25.00"),),
        requires_authority=False,
    )
    written = _written("Your refund of $25.00 has been processed [S1].", "S1")
    draft = check_draft(written, request, uncited_segment_max_chars=40)
    assert len(draft.segments) == 1
    assert "$25.00" in draft.segments[0].text


def test_draft_with_unsupported_factual_numbers_fails() -> None:
    request = DraftRequest(
        message="What is the return fee?",
        intent="return_policy",
        policy_sources=(
            PolicySource(
                source_id="S1",
                document_id="POL-001",
                version="1.0",
                title="Return Policy",
                snippet="Standard returns are accepted.",
            ),
        ),
        order_facts=(),
        requires_authority=False,
    )
    # The draft claims a $15 fee without citing a fact with that value, and without fee in policy
    written = _written(
        "Standard returns are accepted [S1].\n\nYou must pay a non-refundable fee.",
        "S1",
    )
    with pytest.raises(DraftCheckError) as raised:
        check_draft(written, request, uncited_segment_max_chars=40)
    assert raised.value.reason_code == GROUNDING_FAILED
