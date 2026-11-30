# Deep Search Workflow

A CLI-first research assistant built with the graph-based Google ADK Workflow API. This implementation is separate from the original deep-search recipe, which remains unchanged.

The conversational planner requires explicit approval before starting the research graph. The graph creates an outline, searches the web, evaluates completeness, runs a bounded refinement cycle when needed, and writes a cited report.

## Run locally

Requirements: Python 3.11 or 3.12, uv, Google Cloud CLI, and a Google Cloud project with Vertex AI enabled.

~~~
uv sync
Copy-Item app/.env.example app/.env
# Set GOOGLE_CLOUD_PROJECT, GOOGLE_CLOUD_LOCATION, and MODEL_NAME in app/.env
gcloud auth application-default login
uv run adk run app --in_memory
~~~

Enter a research topic in the ADK CLI. Review the proposed plan, then explicitly approve it to start research. Type exit to end the session.

## Workflow graph

~~~mermaid
flowchart TD
  U[User question] --> P["interactive_planner_agent<br/>LlmAgent + AgentTool(plan_generator)"]
  P -->|feedback| P
  P -->|explicit approval; calls workflow tool| S["research_pipeline<br/>Workflow"]
  S --> I["prepare_research<br/>typed node input"]
  I --> O["section_planner<br/>LlmAgent"]
  O --> R["section_researcher<br/>LlmAgent + google_search"]
  R --> E["research_evaluator<br/>LlmAgent + Feedback schema"]
  E --> Q["route_after_evaluation<br/>Event(route=refine / finish)"]
  Q -->|refine| F["enhanced_search_executor<br/>LlmAgent"]
  F --> E
  Q -->|pass or retry cap| C["report_composer_with_citations<br/>LlmAgent + citation callback"]
  C --> D[Final report]
~~~

The planner stays a conversational LlmAgent. The bounded research pipeline is an ADK Workflow exposed as a node tool, rather than an LlmAgent sub-agent. Its conditional graph cycle replaces deprecated SequentialAgent and LoopAgent orchestration.

The shared ADK/LangGraph comparison flow and main API calls are documented in ../deep-search-design.md.

## Configuration

app/.env configures the Vertex AI project, location, and model. MAX_SEARCH_ITERATIONS limits follow-up research passes; zero means run initial research and compose the report without a refinement pass.

## Checks

~~~
uv run pytest -q
~~~

The tests cover module import, graph construction, pass/fail routing, and retry-cap behavior. An ADK CLI session was also exercised against Vertex AI and Google Search grounding.
