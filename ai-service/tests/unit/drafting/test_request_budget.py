"""One deadline and one token count shared by every LLM call of a request (NFR-07)."""

from app.drafting import RequestBudget, TokenUsage


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_the_remaining_time_counts_down_to_zero_and_never_below() -> None:
    clock = _Clock()
    budget = RequestBudget(10.0, clock)

    clock.now = 4.0
    assert budget.remaining() == 6.0  # noqa: PLR2004  # 10 s minus 4 s
    assert not budget.exhausted()

    clock.now = 12.0
    assert budget.remaining() == 0.0
    assert budget.exhausted()


def test_a_step_runs_only_when_its_minimum_time_remains() -> None:
    clock = _Clock()
    budget = RequestBudget(10.0, clock)
    clock.now = 6.0

    assert budget.can_run(4.0)
    assert not budget.can_run(4.1)


def test_usage_adds_up_across_calls_and_ignores_calls_without_usage() -> None:
    budget = RequestBudget(10.0, _Clock())
    assert budget.usage is None

    budget.add_usage(TokenUsage(10, 5))
    budget.add_usage(None)
    budget.add_usage(TokenUsage(3, 2))

    assert budget.usage == TokenUsage(13, 7)
