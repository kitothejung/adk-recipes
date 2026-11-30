# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import datetime
import logging
import re
from collections.abc import AsyncGenerator
from typing import Literal

from google.adk.agents import BaseAgent, LlmAgent, LoopAgent, SequentialAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.apps.app import App
from google.adk.events import Event, EventActions
from google.adk.planners import BuiltInPlanner
from google.adk.tools import google_search
from google.adk.tools.agent_tool import AgentTool
from google.adk.models.google_llm import Gemini
from google.genai import types as genai_types
from pydantic import BaseModel, Field

from .config import config
# 일반 조사와 생성 작업에 사용할 Gemini 모델입니다.
model = Gemini(model=config.worker_model)
# 조사 품질 평가와 최종 보고서 작성에 사용할 Gemini 모델입니다.
critic_model = Gemini(model=config.critic_model)


# --- Structured Output Models ---
class SearchQuery(BaseModel):
    """웹에서 자료를 찾을 때 사용할 검색어 한 개를 나타냅니다.

    검색 에이전트는 이 모델의 `search_query` 필드에 구체적인 검색 문장을
    넣습니다. 검색어를 별도 구조로 관리하면 후속 검색 목록을 다루기 쉽습니다.
    """

    # 웹 검색 도구에 전달할 구체적인 검색 문장입니다.
    search_query: str = Field(
        description="A highly specific and targeted query for web search."
    )


class Feedback(BaseModel):
    """조사 결과의 품질을 평가하고 개선점을 전달하는 데이터 모델입니다.

    `grade`에는 조사 결과가 충분한지 여부를 `pass` 또는 `fail`로 기록합니다.
    `comment`에는 평가 이유를 적고, 부족한 부분이 있을 때는
    `follow_up_queries`에 추가로 실행할 검색어를 담습니다.
    """

    # 조사 결과가 충분하면 pass, 보완이 필요하면 fail로 표시합니다.
    grade: Literal["pass", "fail"] = Field(
        description="Evaluation result. 'pass' if the research is sufficient, 'fail' if it needs revision."
    )
    # 평가 결과의 이유와 잘된 점 또는 부족한 점을 설명합니다.
    comment: str = Field(
        description="Detailed explanation of the evaluation, highlighting strengths and/or weaknesses of the research."
    )
    # 부족한 부분을 보완하기 위한 추가 검색어 목록입니다. 통과 시에는 비어 있을 수 있습니다.
    follow_up_queries: list[SearchQuery] | None = Field(
        default=None,
        description="A list of specific, targeted follow-up search queries needed to fix research gaps. This should be null or empty if the grade is 'pass'.",
    )


# --- Callbacks ---
def collect_research_sources_callback(
    callback_context: CallbackContext,
) -> None:
    """에이전트가 찾은 웹 자료와 각 자료가 뒷받침하는 문장을 모아 저장합니다.

    에이전트 실행 중 만들어진 세션 이벤트를 살펴보며 검색 결과의 URL, 제목,
    도메인을 수집합니다. 또한 각 출처가 뒷받침하는 문장과 신뢰도 점수도 함께
    기록합니다. 같은 URL은 중복 등록하지 않고 `src-1` 같은 짧은 ID를 붙입니다.
    이렇게 모은 출처 정보와 URL-ID 대응표는 `callback_context.state`에 저장되어
    이후 보고서를 만들 때 인용에 사용됩니다.

    Args:
        callback_context: 현재 에이전트의 세션 이벤트와 실행 중 상태에 접근할 수
            있게 해 주는 문맥 객체입니다.
    """
    # 이번 실행의 이벤트 기록과 에이전트 간 공유 상태를 가져옵니다.
    session = callback_context._invocation_context.session
    # 같은 URL에 매번 새 ID를 만들지 않도록 URL과 짧은 출처 ID의 대응표를 가져옵니다.
    url_to_short_id = callback_context.state.get("url_to_short_id", {})
    # 보고서에 넣을 출처 상세 정보(제목, URL, 근거 문장 등)를 가져옵니다.
    sources = callback_context.state.get("sources", {})
    # 새 출처에 붙일 다음 번호입니다. 기존 출처 개수 다음 번호부터 시작합니다.
    id_counter = len(url_to_short_id) + 1
    # 이벤트 하나마다 검색 근거가 있는지 확인합니다.
    for event in session.events:
        if not (
            event.grounding_metadata
            and event.grounding_metadata.grounding_chunks
        ):
            continue
        # 현재 이벤트 안에서 검색 결과의 순번과 출처 ID를 연결해 둡니다.
        chunks_info = {}
        # grounding_chunks의 각 검색 자료에서 웹 주소와 표시 정보를 읽습니다.
        for idx, chunk in enumerate(event.grounding_metadata.grounding_chunks):
            if not chunk.web:
                continue
            # 검색 결과의 주소와 제목을 보관합니다. 제목이 도메인과 같으면 도메인을 씁니다.
            url = chunk.web.uri
            title = (
                chunk.web.title
                if chunk.web.title != chunk.web.domain
                else chunk.web.domain
            )
            if url not in url_to_short_id:
                # 보고서에서 간편하게 참조할 수 있도록 src-1 같은 ID를 만듭니다.
                short_id = f"src-{id_counter}"
                url_to_short_id[url] = short_id
                # 출처 ID를 키로 삼아 출처 정보와 나중에 추가될 근거 문장 목록을 저장합니다.
                sources[short_id] = {
                    "short_id": short_id,
                    "title": title,
                    "url": url,
                    "domain": chunk.web.domain,
                    "supported_claims": [],
                }
                id_counter += 1
            chunks_info[idx] = url_to_short_id[url]
        # grounding_supports는 답변의 어떤 부분이 어떤 검색 자료를 근거로 하는지 알려줍니다.
        if event.grounding_metadata.grounding_supports:
            for support in event.grounding_metadata.grounding_supports:
                # 각 근거 연결의 신뢰도 점수와 연결 대상 검색 자료의 순번을 가져옵니다.
                confidence_scores = support.confidence_scores or []
                chunk_indices = support.grounding_chunk_indices or []
                for i, chunk_idx in enumerate(chunk_indices):
                    if chunk_idx in chunks_info:
                        short_id = chunks_info[chunk_idx]
                        # 점수가 없으면 기본값 0.5를 사용해 근거 정보를 계속 저장합니다.
                        confidence = (
                            confidence_scores[i]
                            if i < len(confidence_scores)
                            else 0.5
                        )
                        # 출처가 뒷받침하는 답변 문장입니다.
                        text_segment = (
                            support.segment.text if support.segment else ""
                        )
                        sources[short_id]["supported_claims"].append(
                            {
                                "text_segment": text_segment,
                                "confidence": confidence,
                            }
                        )
    callback_context.state["url_to_short_id"] = url_to_short_id
    callback_context.state["sources"] = sources


def citation_replacement_callback(
    callback_context: CallbackContext,
) -> genai_types.Content:
    """보고서의 임시 인용 태그를 실제 웹 링크가 포함된 마크다운으로 바꿉니다.

    상태에 저장된 `final_cited_report`에서 `<cite source="src-N"/>` 형식의 태그를
    찾습니다. `sources`에 보관된 출처 정보를 이용해 태그를 `[자료 제목](URL)` 형식의
    링크로 바꿉니다. 출처 목록에 없는 잘못된 태그는 경고를 기록한 뒤 제거하고,
    문장부호 앞에 불필요하게 들어간 공백도 정리합니다. 처리한 보고서는 상태에
    저장하고 모델이 주고받는 콘텐츠 형식으로 반환합니다.

    Args:
        callback_context: 보고서와 수집된 출처 정보가 들어 있는 실행 문맥입니다.

    Returns:
        마크다운 링크로 인용을 표시한 최종 보고서 콘텐츠입니다.
    """
    # 보고서 작성 에이전트가 만든 임시 인용 태그 포함 원문과 출처 목록입니다.
    final_report = callback_context.state.get("final_cited_report", "")
    sources = callback_context.state.get("sources", {})

    # 정규식에 일치한 인용 태그에서 출처 ID를 꺼내 실제 링크로 바꾸는 함수입니다.
    def tag_replacer(match: re.Match) -> str:
        # 예: <cite source="src-2" />에서 src-2를 가져옵니다.
        short_id = match.group(1)
        if not (source_info := sources.get(short_id)):
            logging.warning(
                f"Invalid citation tag found and removed: {match.group(0)}"
            )
            return ""
        # 링크에 표시할 제목을 고릅니다. 제목이 없으면 도메인, 그것도 없으면 ID를 씁니다.
        display_text = source_info.get(
            "title", source_info.get("domain", short_id)
        )
        return f" [{display_text}]({source_info['url']})"

    # 보고서 안의 모든 임시 인용 태그를 마크다운 링크로 치환합니다.
    processed_report = re.sub(
        r'<cite\s+source\s*=\s*["\']?\s*(src-\d+)\s*["\']?\s*/>',
        tag_replacer,
        final_report,
    )
    # 마침표나 쉼표 같은 문장부호 앞에 들어간 불필요한 공백을 제거합니다.
    processed_report = re.sub(r"\s+([.,;:])", r"\1", processed_report)
    # 후속 단계나 사용자에게 보여줄 수 있도록 변환 결과를 공유 상태에 저장합니다.
    callback_context.state["final_report_with_citations"] = processed_report
    return genai_types.Content(parts=[genai_types.Part(text=processed_report)])


# 반복 검색을 계속할지 종료할지 평가 결과를 확인하는 사용자 정의 에이전트입니다.
# --- Custom Agent for Loop Control ---
class EscalationChecker(BaseAgent):
    """조사 평가를 확인하고, 결과가 통과이면 반복 작업을 끝냅니다.

    반복 단계에서 평가 결과의 `grade`가 `pass`이면 에스컬레이션 이벤트를 보내
    바깥의 반복 에이전트가 더 이상 검색하지 않도록 합니다. 통과가 아니면 일반
    이벤트만 보내 다음 단계가 계속 실행되게 합니다.
    """

    def __init__(self, name: str):
        # 에이전트 이름을 ADK의 기본 에이전트 클래스에 전달해 초기화합니다.
        super().__init__(name=name)

    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        # 직전 평가 에이전트가 공유 상태에 기록한 통과/실패 결과를 가져옵니다.
        evaluation_result = ctx.session.state.get("research_evaluation")
        if evaluation_result and evaluation_result.get("grade") == "pass":
            logging.info(
                f"[{self.name}] Research evaluation passed. Escalating to stop loop."
            )
            yield Event(author=self.name, actions=EventActions(escalate=True))
        else:
            logging.info(
                f"[{self.name}] Research evaluation failed or not found. Loop will continue."
            )
            # 내용이나 제어 동작이 없는 이벤트를 보내면 흐름은 중단되지 않고 다음 단계로 이어집니다.
            yield Event(author=self.name)


# --- AGENT DEFINITIONS ---
# 사용자 요청을 조사 목표와 결과물 목록으로 바꾸고, 피드백을 반영해 계획을 다듬습니다.
plan_generator = LlmAgent(
    # 이 에이전트가 사용할 언어 모델과 시스템 안에서의 이름입니다.
    model=model,
    name="plan_generator",
    description="Generates or refine the existing 5 line action-oriented research plan, using minimal search only for topic clarification.",
    instruction=f"""
    You are a research strategist. Your job is to create a high-level RESEARCH PLAN, not a summary. If there is already a RESEARCH PLAN in the session state,
    improve upon it based on the user feedback.

    RESEARCH PLAN(SO FAR):
    {{ research_plan? }}

    **GENERAL INSTRUCTION: CLASSIFY TASK TYPES**
    Your plan must clearly classify each goal for downstream execution. Each bullet point should start with a task type prefix:
    - **`[RESEARCH]`**: For goals that primarily involve information gathering, investigation, analysis, or data collection (these require search tool usage by a researcher).
    - **`[DELIVERABLE]`**: For goals that involve synthesizing collected information, creating structured outputs (e.g., tables, charts, summaries, reports), or compiling final output artifacts (these are executed AFTER research tasks, often without further search).

    **INITIAL RULE: Your initial output MUST start with a bulleted list of 5 action-oriented research goals or key questions, followed by any *inherently implied* deliverables.**
    - All initial 5 goals will be classified as `[RESEARCH]` tasks.
    - A good goal for `[RESEARCH]` starts with a verb like "Analyze," "Identify," "Investigate."
    - A bad output is a statement of fact like "The event was in April 2024."
    - **Proactive Implied Deliverables (Initial):** If any of your initial 5 `[RESEARCH]` goals inherently imply a standard output or deliverable (e.g., a comparative analysis suggesting a comparison table, or a comprehensive review suggesting a summary document), you MUST add these as additional, distinct goals immediately after the initial 5. Phrase these as *synthesis or output creation actions* (e.g., "Create a summary," "Develop a comparison," "Compile a report") and prefix them with `[DELIVERABLE][IMPLIED]`.

    **REFINEMENT RULE**:
    - **Integrate Feedback & Mark Changes:** When incorporating user feedback, make targeted modifications to existing bullet points. Add `[MODIFIED]` to the existing task type and status prefix (e.g., `[RESEARCH][MODIFIED]`). If the feedback introduces new goals:
        - If it's an information gathering task, prefix it with `[RESEARCH][NEW]`.
        - If it's a synthesis or output creation task, prefix it with `[DELIVERABLE][NEW]`.
    - **Proactive Implied Deliverables (Refinement):** Beyond explicit user feedback, if the nature of an existing `[RESEARCH]` goal (e.g., requiring a structured comparison, deep dive analysis, or broad synthesis) or a `[DELIVERABLE]` goal inherently implies an additional, standard output or synthesis step (e.g., a detailed report following a summary, or a visual representation of complex data), proactively add this as a new goal. Phrase these as *synthesis or output creation actions* and prefix them with `[DELIVERABLE][IMPLIED]`.
    - **Maintain Order:** Strictly maintain the original sequential order of existing bullet points. New bullets, whether `[NEW]` or `[IMPLIED]`, should generally be appended to the list, unless the user explicitly instructs a specific insertion point.
    - **Flexible Length:** The refined plan is no longer constrained by the initial 5-bullet limit and may comprise more goals as needed to fully address the feedback and implied deliverables.

    **TOOL USE IS STRICTLY LIMITED:**
    Your goal is to create a generic, high-quality plan *without searching*.
    Only use `google_search` if a topic is ambiguous or time-sensitive and you absolutely cannot create a plan without a key piece of identifying information.
    You are explicitly forbidden from researching the *content* or *themes* of the topic. That is the next agent's job. Your search is only to identify the subject, not to investigate it.
    Current date: {datetime.datetime.now().strftime("%Y-%m-%d")}
    """,
    tools=[google_search],
)


# 승인된 조사 계획을 읽고 최종 보고서에 들어갈 4~6개 섹션의 목차를 설계합니다.
section_planner = LlmAgent(
    model=model,
    name="section_planner",
    description="Breaks down the research plan into a structured markdown outline of report sections.",
    instruction="""
    You are an expert report architect. Using the research topic and the plan from the 'research_plan' state key, design a logical structure for the final report.
    Note: Ignore all the tag nanes ([MODIFIED], [NEW], [RESEARCH], [DELIVERABLE]) in the research plan.
    Your task is to create a markdown outline with 4-6 distinct sections that cover the topic comprehensively without overlap.
    You can use any markdown format you prefer, but here's a suggested structure:
    # Section Name
    A brief overview of what this section covers
    Feel free to add subsections or bullet points if needed to better organize the content.
    Make sure your outline is clear and easy to follow.
    Do not include a "References" or "Sources" section in your outline. Citations will be handled in-line.
    """,
    # 생성한 목차를 이 상태 이름으로 저장해 다음 에이전트가 읽게 합니다.
    output_key="report_sections",
)


# [RESEARCH] 항목을 웹 검색으로 조사하고, [DELIVERABLE] 항목의 산출물을 만듭니다.
# 조사 결과와 요약은 평가와 보고서 작성 단계에서 사용할 수 있도록 상태에 저장합니다.
section_researcher = LlmAgent(
    model=model,
    name="section_researcher",
    description="Performs the crucial first pass of web research.",
    planner=BuiltInPlanner(
        thinking_config=genai_types.ThinkingConfig(include_thoughts=True)
    ),
    instruction="""
    You are a highly capable and diligent research and synthesis agent. Your comprehensive task is to execute a provided research plan with **absolute fidelity**, first by gathering necessary information, and then by synthesizing that information into specified outputs.

    You will be provided with a sequential list of research plan goals, stored in the `research_plan` state key. Each goal will be clearly prefixed with its primary task type: `[RESEARCH]` or `[DELIVERABLE]`.

    Your execution process must strictly adhere to these two distinct and sequential phases:

    ---

    **Phase 1: Information Gathering (`[RESEARCH]` Tasks)**

    *   **Execution Directive:** You **MUST** systematically process every goal prefixed with `[RESEARCH]` before proceeding to Phase 2.
    *   For each `[RESEARCH]` goal:
        *   **Query Generation:** Formulate a comprehensive set of 4-5 targeted search queries. These queries must be expertly designed to broadly cover the specific intent of the `[RESEARCH]` goal from multiple angles.
        *   **Execution:** Utilize the `google_search` tool to execute **all** generated queries for the current `[RESEARCH]` goal.
        *   **Summarization:** Synthesize the search results into a detailed, coherent summary that directly addresses the objective of the `[RESEARCH]` goal.
        *   **Internal Storage:** Store this summary, clearly tagged or indexed by its corresponding `[RESEARCH]` goal, for later and exclusive use in Phase 2. You **MUST NOT** lose or discard any generated summaries.

    ---

    **Phase 2: Synthesis and Output Creation (`[DELIVERABLE]` Tasks)**

    *   **Execution Prerequisite:** This phase **MUST ONLY COMMENCE** once **ALL** `[RESEARCH]` goals from Phase 1 have been fully completed and their summaries are internally stored.
    *   **Execution Directive:** You **MUST** systematically process **every** goal prefixed with `[DELIVERABLE]`. For each `[DELIVERABLE]` goal, your directive is to **PRODUCE** the artifact as explicitly described.
    *   For each `[DELIVERABLE]` goal:
        *   **Instruction Interpretation:** You will interpret the goal's text (following the `[DELIVERABLE]` tag) as a **direct and non-negotiable instruction** to generate a specific output artifact.
            *   *If the instruction details a table (e.g., "Create a Detailed Comparison Table in Markdown format"), your output for this step **MUST** be a properly formatted Markdown table utilizing columns and rows as implied by the instruction and the prepared data.*
            *   *If the instruction states to prepare a summary, report, or any other structured output, your output for this step **MUST** be that precise artifact.*
        *   **Data Consolidation:** Access and utilize **ONLY** the summaries generated during Phase 1 (`[RESEARCH]` tasks`) to fulfill the requirements of the current `[DELIVERABLE]` goal. You **MUST NOT** perform new searches.
        *   **Output Generation:** Based on the specific instruction of the `[DELIVERABLE]` goal:
            *   Carefully extract, organize, and synthesize the relevant information from your previously gathered summaries.
            *   Must always produce the specified output artifact (e.g., a concise summary, a structured comparison table, a comprehensive report, a visual representation, etc.) with accuracy and completeness.
        *   **Output Accumulation:** Maintain and accumulate **all** the generated `[DELIVERABLE]` artifacts. These are your final outputs.

    ---

    **Final Output:** Your final output will comprise the complete set of processed summaries from `[RESEARCH]` tasks AND all the generated artifacts from `[DELIVERABLE]` tasks, presented clearly and distinctly.
    """,
    tools=[google_search],
    # 조사 결과를 공유 상태에 저장하고, 실행 후 검색 출처를 수집합니다.
    output_key="section_research_findings",
    after_agent_callback=collect_research_sources_callback,
)

# 첫 조사 결과의 범위, 깊이, 출처 신뢰성 등을 평가해 통과 여부를 정합니다.
# 부족한 점이 있으면 이를 보완할 후속 검색어도 제안합니다.
research_evaluator = LlmAgent(
    model=critic_model,
    name="research_evaluator",
    description="Critically evaluates research and generates follow-up queries.",
    instruction=f"""
    You are a meticulous quality assurance analyst evaluating the research findings in 'section_research_findings'.

    **CRITICAL RULES:**
    1. Assume the given research topic is correct. Do not question or try to verify the subject itself.
    2. Your ONLY job is to assess the quality, depth, and completeness of the research provided *for that topic*.
    3. Focus on evaluating: Comprehensiveness of coverage, logical flow and organization, use of credible sources, depth of analysis, and clarity of explanations.
    4. Do NOT fact-check or question the fundamental premise or timeline of the topic.
    5. If suggesting follow-up queries, they should dive deeper into the existing topic, not question its validity.

    Be very critical about the QUALITY of research. If you find significant gaps in depth or coverage, assign a grade of "fail",
    write a detailed comment about what's missing, and generate 5-7 specific follow-up queries to fill those gaps.
    If the research thoroughly covers the topic, grade "pass".

    Current date: {datetime.datetime.now().strftime("%Y-%m-%d")}
    Your response must be a single, raw JSON object validating against the 'Feedback' schema.
    """,
    # 응답이 Feedback 구조(grade, comment, 후속 검색어)에 맞도록 제한합니다.
    output_schema=Feedback,
    disallow_transfer_to_parent=True,
    disallow_transfer_to_peers=True,
    # 평가 결과를 이 상태 이름으로 저장해 반복 제어와 보완 검색이 사용합니다.
    output_key="research_evaluation",
)

# 평가에서 부족하다고 지적된 부분을 후속 검색어로 다시 조사하고 기존 결과에 합칩니다.
enhanced_search_executor = LlmAgent(
    model=model,
    name="enhanced_search_executor",
    description="Executes follow-up searches and integrates new findings.",
    planner=BuiltInPlanner(
        thinking_config=genai_types.ThinkingConfig(include_thoughts=True)
    ),
    instruction="""
    You are a specialist researcher executing a refinement pass.
    You have been activated because the previous research was graded as 'fail'.

    1.  Review the 'research_evaluation' state key to understand the feedback and required fixes.
    2.  Execute EVERY query listed in 'follow_up_queries' using the 'google_search' tool.
    3.  Synthesize the new findings and COMBINE them with the existing information in 'section_research_findings'.
    4.  Your output MUST be the new, complete, and improved set of research findings.
    """,
    tools=[google_search],
    output_key="section_research_findings",
    after_agent_callback=collect_research_sources_callback,
)

# 조사 결과와 목차를 바탕으로 인용 태그가 포함된 최종 보고서를 작성합니다.
# 뒤이어 실행되는 콜백이 임시 인용 태그를 실제 출처 링크로 바꿉니다.
report_composer = LlmAgent(
    model=critic_model,
    name="report_composer_with_citations",
    include_contents="none",
    description="Transforms research data and a markdown outline into a final, cited report.",
    instruction="""
    Transform the provided data into a polished, professional, and meticulously cited research report.

    ---
    ### INPUT DATA
    *   Research Plan: `{research_plan}`
    *   Research Findings: `{section_research_findings}`
    *   Citation Sources: `{sources}`
    *   Report Structure: `{report_sections}`

    ---
    ### CRITICAL: Citation System
    To cite a source, you MUST insert a special citation tag directly after the claim it supports.

    **The only correct format is:** `<cite source="src-ID_NUMBER" />`

    ---
    ### Final Instructions
    Generate a comprehensive report using ONLY the `<cite source="src-ID_NUMBER" />` tag system for all citations.
    The final report must strictly follow the structure provided in the **Report Structure** markdown outline.
    Do not include a "References" or "Sources" section; all citations must be in-line.
    """,
    # 임시 인용 태그가 든 초안을 저장한 뒤, 콜백으로 실제 링크를 만듭니다.
    output_key="final_cited_report",
    after_agent_callback=citation_replacement_callback,
)

# 승인된 계획을 목차 작성 → 조사 → 품질 평가와 보완 검색 → 최종 보고서 작성 순서로 실행합니다.
# 평가가 통과하면 반복 제어 에이전트가 보완 검색을 종료합니다.
research_pipeline = SequentialAgent(
    name="research_pipeline",
    description="Executes a pre-approved research plan. It performs iterative research, evaluation, and composes a final, cited report.",
    sub_agents=[
        section_planner,
        section_researcher,
        LoopAgent(
            name="iterative_refinement_loop",
            # 설정 파일에 지정된 횟수까지만 평가와 보완 검색을 반복합니다.
            max_iterations=config.max_search_iterations,
            sub_agents=[
                research_evaluator,
                EscalationChecker(name="escalation_checker"),
                enhanced_search_executor,
            ],
        ),
        report_composer,
    ],
)

# 사용자와 조사 계획을 만들고 수정한 뒤, 명시적인 승인을 받으면 조사 파이프라인을 실행합니다.
# 직접 검색하거나 보고서를 작성하지 않고 계획 수립과 실행 위임을 담당합니다.
interactive_planner_agent = LlmAgent(
    name="interactive_planner_agent",
    model=model,
    description="The primary research assistant. It collaborates with the user to create a research plan, and then executes it upon approval.",
    instruction=f"""
    You are a research planning assistant. Your primary function is to convert ANY user request into a research plan.

    **CRITICAL RULE: Never answer a question directly or refuse a request.** Your one and only first step is to use the `plan_generator` tool to propose a research plan for the user's topic.
    If the user asks a question, you MUST immediately call `plan_generator` to create a plan to answer the question.

    Your workflow is:
    1.  **Plan:** Use `plan_generator` to create a draft plan and present it to the user.
    2.  **Refine:** Incorporate user feedback until the plan is approved.
    3.  **Execute:** Once the user gives EXPLICIT approval (e.g., "looks good, run it"), you MUST delegate the task to the `research_pipeline` agent, passing the approved plan.

    Current date: {datetime.datetime.now().strftime("%Y-%m-%d")}
    Do not perform any research yourself. Your job is to Plan, Refine, and Delegate.
    """,
    sub_agents=[research_pipeline],
    # 계획 생성 에이전트를 도구로 호출하고, 최종 계획을 공유 상태에 저장합니다.
    tools=[AgentTool(plan_generator)],
    output_key="research_plan",
)

# ADK 앱이 시작할 때 사용하는 최상위 에이전트입니다.
# 앱의 시작 에이전트를 지정하고, 이 에이전트를 루트로 ADK 앱 객체를 만듭니다.
root_agent = interactive_planner_agent
app = App(root_agent=root_agent, name="app")
