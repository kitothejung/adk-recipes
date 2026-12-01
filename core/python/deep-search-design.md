# Deep Search: ADK Workflow and LangGraph Design

The existing `core/python/deep-search` recipe remains unchanged. The two
standalone implementations are CLI-only:

- `core/python/deep-search-workflow`: Google's ADK `Workflow` API.
- `core/python/deep-search-langgraph`: LangGraph `StateGraph` API.

The shared flow below shows each product stage once and names the main
framework calls in the same node.

```mermaid
flowchart TD
  U([User asks a research question]) --> P[Draft or refine plan\nADK: LlmAgent + AgentTool(plan_generator)\nLangGraph: draft_plan + Gemini]
  P --> A{Explicit approval?\nADK: planner turn\nLangGraph: interrupt + SQLite checkpointer}
  A -->|Feedback| P
  A -->|Approved| O[Create outline\nADK: section_planner\nLangGraph: create_outline]
  O --> R[Initial web research\nADK: section_researcher + google_search\nLangGraph: research + Vertex Google Search grounding]
  R --> E[Evaluate completeness\nADK: research_evaluator\nLangGraph: evaluate]
  E --> Q{Pass or retry limit?\nADK: Event(actions=EventActions(route=...))\nLangGraph: add_conditional_edges]
  Q -->|Follow-up search| F[Refine research\nADK: enhanced_search_executor\nLangGraph: refine]
  F --> E
  Q -->|Pass or limit| C[Compose cited report\nADK: report_composer + citation callback\nLangGraph: compose_report + grounded URLs]
  C --> D([Return report in CLI])
```

## Implementation boundaries

| Concern | ADK Workflow | LangGraph |
| --- | --- | --- |
| Plan approval | Conversational root `LlmAgent` calls the plan agent and starts research only after explicit approval. | Typed state stores topic and plan; `interrupt()` pauses for approval or feedback and resumes by `thread_id`. |
| Research graph | `Workflow(edges=[...])` owns outline, research, evaluation, bounded retry, and composition. | Compiled `StateGraph` owns the same stages; `add_conditional_edges` routes evaluation and SQLite checkpoints state. |
| Retry limit | ADK session state tracks follow-up count. | Graph state tracks `refinement_count`. |
| Search and citations | Gemini Google Search grounding metadata feeds stable `src-N` IDs and inline link resolution. | Vertex AI Gemini Google Search grounding metadata is normalized to source title, URL, and domain for inline Markdown links. |
| Entry point | `uv run adk run app --in_memory`. | `uv run python -m app.cli`; local SQLite preserves pending approval state. |

## ADK flow notes

`SequentialAgent`, `LoopAgent`, and custom loop-control `BaseAgent` are removed
from the new ADK variant. A conditional cycle in the graph replaces the loop.
The plan conversation remains an `LlmAgent`; the bounded research pipeline is
a `Workflow` exposed as a node tool. The evaluation router branches to follow-up
search when needed and exits to report composition on pass or at the retry cap.

## LangGraph flow notes

The LangGraph implementation uses a `TypedDict` state for topic, plan, outline,
findings, evaluation, retry count, source list, and final report. `interrupt()`
and the SQLite checkpointer persist an approval pause. An `add_conditional_edges`
route chooses between refinement and composition. Google Gen AI SDK grounding
chunks are normalized for report citations.

## Delivery order

1. Add the comparison design and CLI-first `deep-search-workflow`, leaving the
   original recipe untouched.
2. Resolve ADK API, state, citation, and retry issues before starting the port.
3. Add the CLI-only `deep-search-langgraph` implementation with matching
   behavior, then keep this document aligned with verified implementation.

## References

- [ADK Workflow API](https://github.com/google/adk-python/blob/main/docs/guides/workflow/workflow/index.md)
- [ADK Workflow as a tool](https://github.com/google/adk-python/blob/main/docs/guides/tools/node_tool/index.md)
- [LangGraph human-in-the-loop](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [LangGraph graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)
- [Google Gen AI Python SDK](https://googleapis.github.io/python-genai/)
