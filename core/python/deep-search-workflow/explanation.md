# ADK Workflow implementation notes

This is a CLI-only ADK 2.x implementation. The existing recipe's planner conversation is preserved as an LlmAgent, while autonomous research is a Workflow graph exposed as a node tool. No frontend is required.

## Graph design

The research graph begins with a typed ResearchPipelineInput. prepare_research stores the approved plan in session state and resets the refinement counter. Outline, initial research, evaluation, conditional routing, follow-up research, and report composition are separate nodes. The evaluator route loops to follow-up search while the grade is fail and the refinement cap has not been reached. A pass or exhausted cap routes to composition.

The planner is conversational and the research graph is bounded and task-oriented. The Workflow is not attached to LlmAgent.sub_agents.

## State and citations

The state keys are research_plan, report_sections, section_research_findings, research_evaluation, refinement_count, sources, url_to_short_id, and final_report_with_citations.

Grounding sources are collected from LlmResponse.grounding_metadata in the public after_model_callback API. The report callback resolves valid citation tags into Markdown links. Search grounding may also include provider-generated citation URLs.

## Limits

MAX_SEARCH_ITERATIONS counts follow-up research passes after the initial search. A value of zero still performs initial research, evaluates once, and composes a report.
