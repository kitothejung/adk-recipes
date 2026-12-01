"""Tests for graceful handling of empty Gemini responses."""

from __future__ import annotations

import asyncio
import os

from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "test-project")
os.environ.setdefault("MODEL_NAME", "gemini-3.5-flash")

from app.resilient_model import GracefulGemini


def test_empty_stop_is_retried_before_response_is_emitted(monkeypatch) -> None:
    calls = 0

    async def fake_generate(self, llm_request, stream=False):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield LlmResponse(finish_reason=types.FinishReason.STOP)
        else:
            yield LlmResponse(
                content=types.Content(
                    role="model", parts=[types.Part(text="Verified answer")]
                ),
                finish_reason=types.FinishReason.STOP,
            )

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    model = GracefulGemini(model="test-model")
    request = LlmRequest(model="test-model")

    responses = asyncio.run(_collect(model.generate_content_async(request)))

    assert calls == 2
    assert len(responses) == 1
    assert responses[0].content.parts[0].text == "Verified answer"


def test_repeated_empty_stop_becomes_a_user_facing_fallback(monkeypatch) -> None:
    calls = 0

    async def fake_generate(self, llm_request, stream=False):
        nonlocal calls
        calls += 1
        yield LlmResponse(finish_reason=types.FinishReason.STOP)

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    model = GracefulGemini(model="test-model")
    request = LlmRequest(model="test-model")

    responses = asyncio.run(_collect(model.generate_content_async(request)))

    assert calls == 2
    assert len(responses) == 1
    assert responses[0].error_code is None
    assert "확인 가능한 근거" in responses[0].content.parts[0].text


async def _collect(generator) -> list[LlmResponse]:
    return [response async for response in generator]
