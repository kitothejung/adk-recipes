"""Process-local pacing for Gemini requests."""

import asyncio

from .config import config


class ModelCallPacer:
    """Space model-call starts by a minimum interval across agent instances."""

    def __init__(self, min_interval_seconds: float) -> None:
        if min_interval_seconds < 0:
            raise ValueError("min_interval_seconds must be non-negative")
        self.min_interval_seconds = min_interval_seconds
        self._lock = asyncio.Lock()
        self._last_call_started: float | None = None

    async def wait(self) -> None:
        """Wait until a call may start without exceeding the configured rate."""
        async with self._lock:
            loop = asyncio.get_running_loop()
            now = loop.time()
            if self._last_call_started is not None:
                delay = self.min_interval_seconds - (
                    now - self._last_call_started
                )
                if delay > 0:
                    await asyncio.sleep(delay)
            self._last_call_started = loop.time()


async def pace_model_calls(callback_context: object, llm_request: object) -> None:
    """ADK before-model callback that paces Gemini requests process-wide."""
    del callback_context, llm_request
    await model_call_pacer.wait()


model_call_pacer = ModelCallPacer(config.model_min_interval_seconds)
