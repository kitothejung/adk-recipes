# Deep Search — LangGraph

A CLI-only research agent built with LangGraph `StateGraph`. It runs independently from the existing `deep-search` and the ADK implementation.

The graph drafts a plan, pauses at `interrupt()` for explicit CLI approval, researches with Vertex AI Gemini Google Search grounding, evaluates coverage, performs bounded follow-up searches, and writes a cited report. A SQLite checkpointer stores graph state; the CLI prints a thread ID that can resume a paused plan.

## Run

Requires Python 3.11 or 3.12, `uv`, Google Cloud CLI, and Vertex AI access.

~~~powershell
uv sync
Copy-Item app/.env.example app/.env
# Set project and an available Gemini model in app/.env
gcloud auth application-default login
uv run python -m app.cli
~~~

Enter `approve` to authorize research or enter feedback to revise the plan. To resume later, enter `resume` at startup and provide the printed thread ID. Checkpoints persist in the configured SQLite database.

## Configuration and tests

Configure `MODEL_NAME`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `MAX_SEARCH_ITERATIONS`, and `CHECKPOINT_DB` in `app/.env`. A zero refinement limit composes the report after the first research pass.

~~~powershell
uv run pytest -q
~~~

Tests verify graph construction and deterministic routing without external model calls. See the [design document](../deep-search-design.md) for the shared flow and framework call comparison.
