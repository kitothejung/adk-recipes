"""Gracefully handle terminal empty responses from Gemini in the ADK UI."""

from __future__ import annotations

import copy
import logging
from collections.abc import AsyncGenerator

from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

_logger = logging.getLogger(__name__)
_MAX_EMPTY_RESPONSE_RETRIES = 1
_EMPTY_RESPONSE_FALLBACK = (
    "조사는 완료했지만 모델이 최종 답변을 만들지 못했습니다. "
    "보고서에 확인 가능한 근거와 미확인 항목을 표시했습니다. "
    "원하시면 기간이나 대상 범위를 좁혀 다시 질문해 주세요."
)


def _has_actionable_content(response: LlmResponse) -> bool:
    """Mirror ADK's actionable-content check before it turns empties into errors."""
    if not response.content or not response.content.parts:
        return False
    for part in response.content.parts:
        if any(
            getattr(part, field, None) is not None
            for field in (
                "function_call",
                "function_response",
                "executable_code",
                "code_execution_result",
                "inline_data",
                "file_data",
            )
        ):
            return True
        if not getattr(part, "thought", False) and part.text and part.text.strip():
            return True
    return False


class GracefulGemini(Gemini):
    """Retry empty terminal STOP turns, then return a useful no-answer message.

    ADK marks empty or thought-only STOP responses as errors before agent
    callbacks run. Buffer each model attempt until its first actionable chunk so
    an empty streaming turn can be retried without sending duplicate events.
    """

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        last_response: LlmResponse | None = None

        for attempt in range(_MAX_EMPTY_RESPONSE_RETRIES + 1):
            buffered: list[LlmResponse] = []
            has_actionable = False
            async for response in super().generate_content_async(
                copy.deepcopy(llm_request), stream=stream
            ):
                last_response = response
                if has_actionable:
                    yield response
                    continue

                buffered.append(response)
                if _has_actionable_content(response):
                    has_actionable = True
                    for buffered_response in buffered:
                        yield buffered_response
                    buffered.clear()

            if has_actionable:
                return

            if (
                last_response is None
                or last_response.finish_reason != types.FinishReason.STOP
            ):
                for response in buffered:
                    yield response
                return

            if attempt < _MAX_EMPTY_RESPONSE_RETRIES:
                _logger.warning(
                    "Gemini returned an empty terminal response; retrying once."
                )
                continue

            _logger.warning(
                "Gemini returned an empty terminal response twice; returning a "
                "graceful no-answer message."
            )
            yield LlmResponse(
                model_version=last_response.model_version,
                content=types.Content(
                    role="model",
                    parts=[types.Part(text=_EMPTY_RESPONSE_FALLBACK)],
                ),
                finish_reason=types.FinishReason.STOP,
                turn_complete=True,
                usage_metadata=last_response.usage_metadata,
            )
