"""An uncited segment never states a fact, and an order amount matches only itself (TEST-26)."""

import pytest

from app.drafting import DraftRequest, OrderFact, PolicySource, TokenUsage, WrittenDraft
from app.suggestions.domain.grounding import (
    GROUNDING_FAILED,
    DraftCheckError,
    check_grounding,
)

MAX_CHARS = 60
EXPECTED_SEGMENTS = 3
POLICY = PolicySource(
    source_id="S1",
    document_id="POL-001",
    version="1.0",
    title="Return Policy",
    snippet="Returns are allowed within 30 days.",
)


def _written(text: str, *cited: str) -> WrittenDraft:
    return WrittenDraft(
        text=text, cited_source_ids=cited, is_clarification=False, usage=TokenUsage(1, 1)
    )


def _request(*order_facts: OrderFact) -> DraftRequest:
    return DraftRequest(
        message="Hello, can you help me?",
        intent="return_policy",
        policy_sources=(POLICY,),
        order_facts=order_facts,
        requires_authority=False,
    )


def test_a_short_greeting_and_closing_pass_without_citation() -> None:
    written = _written(
        "Hello, thank you for contacting us!\n\n"
        "Returns are allowed within 30 days [S1].\n\n"
        "Best regards, Demo Shop Support.",
        "S1",
    )

    draft = check_grounding(written, _request(), MAX_CHARS)

    assert len(draft.segments) == EXPECTED_SEGMENTS


@pytest.mark.parametrize(
    "greeting",
    [
        "Hi, your refund of $50 will arrive in 3 days.",
        "Hello, a refund is on its way to you.",
        "Thank you for contacting us, the fee is waived.",
    ],
)
def test_a_greeting_does_not_excuse_an_uncited_commitment(greeting: str) -> None:
    written = _written(f"{greeting}\n\nReturns are allowed within 30 days [S1].", "S1")

    with pytest.raises(DraftCheckError) as raised:
        check_grounding(written, _request(), MAX_CHARS)

    assert raised.value.reason_code == GROUNDING_FAILED


def test_a_greeting_longer_than_the_limit_fails() -> None:
    greeting = "Hello, thank you so much for reaching out to the Demo Shop support team today!"
    written = _written(f"{greeting}\n\nReturns are allowed within 30 days [S1].", "S1")

    with pytest.raises(DraftCheckError) as raised:
        check_grounding(written, _request(), MAX_CHARS)

    assert raised.value.reason_code == GROUNDING_FAILED


@pytest.mark.parametrize("text", ["Your refund of $25.00 [S2].", "Your refund of $25 [S2]."])
def test_a_zero_cents_amount_may_be_stated_with_or_without_cents(text: str) -> None:
    fact = OrderFact(source_id="S2", field="refund_amount", value="$25.00")

    draft = check_grounding(_written(text, "S2"), _request(fact), MAX_CHARS)

    assert len(draft.segments) == 1


@pytest.mark.parametrize(
    "text", ["Your refund of $25.50 [S2].", "Your refund of $25,000 [S2].", "Refund $250 [S2]."]
)
def test_a_zero_cents_amount_never_matches_a_longer_amount(text: str) -> None:
    fact = OrderFact(source_id="S2", field="refund_amount", value="$25.00")

    with pytest.raises(DraftCheckError) as raised:
        check_grounding(_written(text, "S2"), _request(fact), MAX_CHARS)

    assert raised.value.reason_code == GROUNDING_FAILED
