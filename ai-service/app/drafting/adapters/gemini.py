"""The Gemini client of `main`: one `generateContent` call that drafts a reply (ADR-0021)."""

import json

import httpx
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr, ValidationError

from app.drafting.adapters.gemini_transport import (
    GeminiCallError,
    GeminiFailure,
    GeminiOptions,
    generation_config,
    post_generate_content,
)
from app.drafting.adapters.prompt_files import DraftingPrompts
from app.drafting.domain import (
    DraftReply,
    DraftRequest,
    TokenUsage,
    UnanswerableRequest,
    WrittenDraft,
)
from app.platform import Clock

__all__ = ["GeminiCallError", "GeminiClient", "GeminiFailure", "GeminiOptions"]

_RESPONSE_SCHEMA: dict[str, object] = {
    "type": "OBJECT",
    "properties": {
        "answerable": {"type": "BOOLEAN"},
        "answer": {"type": "STRING"},
        "citations": {"type": "ARRAY", "items": {"type": "STRING"}},
        "is_clarification": {"type": "BOOLEAN"},
    },
    "required": ["answerable", "answer", "citations"],
}


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answerable: StrictBool
    answer: StrictStr
    citations: list[StrictStr]
    is_clarification: StrictBool = False


class GeminiClient:
    """Make one `generateContent` call for one draft."""

    def __init__(
        self,
        http_client: httpx.Client,
        options: GeminiOptions,
        prompts: DraftingPrompts,
        clock: Clock,
    ) -> None:
        """Keep the client of the egress allow-list, the options, and the prompts."""
        self._http = http_client
        self._options = options
        self._prompts = prompts
        self._clock = clock

    def call(self, request: DraftRequest, timeout_seconds: float) -> DraftReply:
        """Ask the model for one draft."""
        text, usage = post_generate_content(
            self._http,
            self._options,
            self._clock,
            self._payload(request),
            timeout_seconds,
        )
        return _reply(text, usage)

    def _payload(self, request: DraftRequest) -> dict[str, object]:
        instructions = self._prompts.system_instructions
        if request.requires_authority:
            instructions = (
                f"{instructions.rstrip()}\n\n{self._prompts.requires_authority_instructions}"
            )
        data: dict[str, object] = {
            "message": request.message,
            "intent": request.intent,
            "policy_sources": [
                {
                    "source_id": source.source_id,
                    "document_id": source.document_id,
                    "version": source.version,
                    "title": source.title,
                    "text": source.snippet,
                }
                for source in request.policy_sources
            ],
            "order_facts": [
                {"source_id": fact.source_id, "field": fact.field, "value": fact.value}
                for fact in request.order_facts
            ],
        }
        if request.regeneration_feedback is not None:
            data["regeneration_feedback"] = {
                "failed_criteria": list(request.regeneration_feedback.failed_criteria),
                "issues": list(request.regeneration_feedback.issues),
                "unsupported_claims": list(request.regeneration_feedback.unsupported_claims),
            }
        return {
            "systemInstruction": {"parts": [{"text": instructions}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": json.dumps(data, ensure_ascii=False, separators=(",", ":"))}
                    ],
                }
            ],
            "generationConfig": generation_config(self._options, _RESPONSE_SCHEMA),
        }


def _reply(text: str, usage: TokenUsage) -> DraftReply:
    try:
        output = _Output.model_validate_json(text)
    except ValidationError as error:
        raise GeminiCallError(GeminiFailure.INVALID_OUTPUT, usage=usage) from error
    if not output.answerable:
        return UnanswerableRequest(usage=usage)
    if not output.answer.strip():
        raise GeminiCallError(GeminiFailure.INVALID_OUTPUT, usage=usage)
    return WrittenDraft(
        text=output.answer.strip(),
        cited_source_ids=tuple(output.citations),
        is_clarification=output.is_clarification,
        usage=usage,
    )
