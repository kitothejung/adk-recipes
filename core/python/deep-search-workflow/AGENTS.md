# Deep Search Workflow — Repository Notes

## Intent
Standalone, CLI-first ADK 2.x graph implementation of the existing Deep Search recipe. Keep core/python/deep-search unchanged.

## Orchestration
- Conversational planning stays in interactive_planner_agent (LlmAgent).
- plan_generator is called through AgentTool.
- The planner invokes research_pipeline only after explicit user approval. The pipeline is exposed as a Workflow node tool, not an LlmAgent sub-agent.
- research_pipeline uses a Workflow edge graph; route_after_evaluation emits Event(route=...) for the conditional retry cycle.
- select_research_route contains deterministic retry-cap logic. Keep it free of framework side effects.
- Source collection consumes LlmResponse.grounding_metadata through after_model_callback; do not inspect private session event internals.

## CLI
Run from this directory with uv run adk run app --in_memory. The planner must receive explicit approval before it invokes the workflow. app/__init__.py loads app/.env before importing agent definitions.

## Configuration
MODEL_NAME configures worker and critic models. GOOGLE_CLOUD_PROJECT and GOOGLE_CLOUD_LOCATION configure Vertex AI. MAX_SEARCH_ITERATIONS limits refinement passes; zero skips follow-up searches.

## Checks
Run uv run pytest -q for import, graph-construction, and retry-route coverage. For end-to-end behavior, use valid Vertex AI ADC and explicitly approve the generated plan in the CLI.
