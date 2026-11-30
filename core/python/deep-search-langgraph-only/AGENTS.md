# Deep Search LangGraph Only — Repository Notes

## Intent
Standalone Windows CLI LangGraph implementation using CPU-only Ollama inference and Tavily web search. Keep sibling recipes unchanged.

## Orchestration
- Use `StateGraph` and typed shared state for planning, approval, research, evaluation, bounded refinement, and report composition.
- Use `interrupt()` for plan approval and resume with `Command(resume=...)`.
- Compile with a SQLite checkpointer and stable `thread_id` so the CLI can resume an interrupted run.
- Keep routing decisions deterministic and testable without external API calls.
- Use `ChatOllama(num_gpu=0)` for local CPU inference.
- Use Tavily Search over HTTPS; normalize results to title, URL, and domain.

## CLI and configuration
- Run `uv run python -m app.cli "search topic"` from this recipe directory.
- Install Ollama on Windows and pull the configured model before running the app.
- `app/.env` is loaded by `app.config`; keep the Tavily key out of logs and output.
- `CHECKPOINT_DB` selects the local SQLite file. The CLI prints the thread ID for later resume.

## Checks
- Run `uv run pytest -q` and `uv run ruff check app tests`.
