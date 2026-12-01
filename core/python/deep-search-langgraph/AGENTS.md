# Deep Search LangGraph — Repository Notes

## Intent
Standalone CLI-only LangGraph implementation. Keep `core/python/deep-search` unchanged.

## Orchestration
- Use `StateGraph` and typed shared state for planning, approval, research, evaluation, bounded refinement, and report composition.
- Use `interrupt()` for plan approval and resume with `Command(resume=...)`.
- Compile with a SQLite checkpointer and stable `thread_id` so the CLI can resume an interrupted run.
- Keep routing decisions deterministic and testable without Vertex AI calls.
- Use Vertex AI Gemini Google Search grounding; normalize grounding chunks to title, URL, and domain.

## CLI and configuration
- Run `uv run python -m app.cli` from this recipe directory.
- `app/.env` is loaded by `app.config`; use Vertex AI ADC and do not print credentials.
- `CHECKPOINT_DB` selects the local SQLite file. The CLI prints the thread ID for later resume.

## Checks
- Run `uv run pytest -q` and `uv run ruff check app tests`.
