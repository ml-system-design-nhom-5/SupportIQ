"""The sources of a prompt: the passages of the valid documents, then the order facts (ADR-0014).

`createDraft` and `createDraftJudgment` choose them the same way, so a deferred judge sees the
sources that the writer of the draft saw (ADR-0045).
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.drafting import OrderFact, PolicySource
from app.suggestions.application.order_facts import order_facts
from app.suggestions.domain import OrderFacts
from app.suggestions.domain.evidence import Evidence


@dataclass(frozen=True, slots=True)
class PromptSources:
    """The sources that one prompt may cite, each with its unique source ID.

    Attributes:
        policy_sources: The passages of the valid documents, best first, `S1` first.
        order_facts: The order context fields, numbered after the policy sources.
    """

    policy_sources: tuple[PolicySource, ...]
    order_facts: tuple[OrderFact, ...]


@dataclass(frozen=True, slots=True)
class PromptSourceSelection:
    """Choose the sources of a prompt within the token budget of its passages.

    Attributes:
        count_tokens: The number of tokens of a text, as the encoder counts them.
        token_budget_tokens: The tokens of passages that one prompt may hold; the first passage
            always goes.
    """

    count_tokens: Callable[[str], int]
    token_budget_tokens: int

    def select(self, evidence: Evidence, facts: OrderFacts | None) -> PromptSources:
        """Return the sources of a prompt for the evidence and the order context of a request.

        Args:
            evidence: The ranked evidence of the request.
            facts: The order context of the request; None when it has none.

        Returns:
            The policy sources, then the order facts, so every source ID is unique.
        """
        policy_sources = self._policy_sources(evidence)
        return PromptSources(
            policy_sources=policy_sources,
            order_facts=order_facts(facts, first_source=len(policy_sources) + 1),
        )

    def _policy_sources(self, evidence: Evidence) -> tuple[PolicySource, ...]:
        sources: list[PolicySource] = []
        tokens = 0
        for ranked in evidence.valid_documents():
            for snippet in ranked.snippets:
                snippet_tokens = self.count_tokens(snippet)
                if sources and tokens + snippet_tokens > self.token_budget_tokens:
                    continue
                tokens += snippet_tokens
                sources.append(
                    PolicySource(
                        source_id=f"S{len(sources) + 1}",
                        document_id=ranked.document.document_id,
                        version=ranked.document.version,
                        title=ranked.document.title,
                        snippet=snippet,
                    )
                )
        return tuple(sources)
