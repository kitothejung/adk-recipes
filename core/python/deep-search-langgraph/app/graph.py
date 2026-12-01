"""LangGraph state graph and Vertex AI Google Search grounding helpers."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any, Literal, NotRequired, TypedDict

from google import genai
from google.genai import types
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .config import (
    GOOGLE_CLOUD_LOCATION,
    GOOGLE_CLOUD_PROJECT,
    MAX_SEARCH_ITERATIONS,
    MODEL_NAME,
)


class ResearchState(TypedDict):
    """그래프의 각 단계가 함께 읽고 쓰는 조사 상태입니다.

    LangGraph의 노드는 필요한 값을 이 상태에서 읽고, 바뀐 값만 반환합니다.
    예를 들어 `research` 노드가 조사 결과를 반환하면 다음 `evaluate` 노드가
    같은 `section_research_findings` 값을 읽습니다.

    `NotRequired`가 붙은 항목은 그래프 시작 시 없어도 되는 값입니다.
    해당 값을 만드는 노드가 실행되면 상태에 추가됩니다.
    """

    # 사용자 질문. 그래프를 시작할 때 반드시 필요합니다.
    topic: str
    # LLM이 작성하고 사용자가 승인한 조사 계획입니다.
    research_plan: NotRequired[str]
    # 계획 수정 요청을 받아 다음 계획 생성에 반영합니다.
    user_feedback: NotRequired[str]
    # 최종 보고서에 사용할 목차입니다.
    report_sections: NotRequired[str]
    # 검색 결과를 요약한 조사 내용입니다.
    section_research_findings: NotRequired[str]
    # 평가 LLM이 만든 통과/실패 판정과 추가 검색 질문입니다.
    research_evaluation: NotRequired[dict[str, Any]]
    # 지금까지 수행한 보완 검색 횟수입니다.
    refinement_count: NotRequired[int]
    # Google Search grounding에서 받은 웹 출처 목록입니다.
    sources: NotRequired[list[dict[str, str]]]
    # 그래프가 마지막에 사용자에게 돌려줄 보고서입니다.
    final_report: NotRequired[str]


@lru_cache(maxsize=1)
def client_for_vertex() -> genai.Client:
    """ADC와 설정값으로 Vertex AI 클라이언트를 만듭니다.

    `lru_cache`가 클라이언트를 한 번만 만들고 다시 사용하게 합니다. 매번
    새 클라이언트를 만들면 연결이 너무 자주 생성되거나 요청 도중 닫힐 수
    있습니다. ADC는 `gcloud auth application-default login` 인증을 사용합니다.
    """
    return genai.Client(
        vertexai=True,
        project=GOOGLE_CLOUD_PROJECT,
        location=GOOGLE_CLOUD_LOCATION,
    )


def _generate(
    prompt: str, *, search: bool = False
) -> tuple[str, list[dict[str, str]]]:
    """Gemini에 프롬프트를 보내고 답변과 검색 출처를 돌려줍니다.

    Args:
        prompt: 모델에게 시킬 작업과 참고할 조사 내용을 담은 문자열입니다.
        search: True이면 Google Search grounding 도구를 모델 요청에 붙입니다.

    Returns:
        (모델의 텍스트 답변, 출처 목록) 튜플입니다. 출처는 제목, URL, 도메인
        세 항목으로 통일해 뒤 단계에서 다루기 쉽게 만듭니다.
    """
    # 모델 출력은 다소 창의적이되 매 실행마다 크게 달라지지 않도록 설정합니다.
    config: types.GenerateContentConfig = types.GenerateContentConfig(
        temperature=0.2,
        max_output_tokens=8192,
    )
    # 검색이 필요한 조사 노드에서만 Google Search grounding을 켭니다.
    if search:
        config.tools = [types.Tool(google_search=types.GoogleSearch())]
    # 공통 클라이언트로 Vertex AI Gemini를 호출합니다.
    response = client_for_vertex().models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
        config=config,
    )
    # Google Search 결과가 답변에 연결되어 있으면 메타데이터에서 웹 페이지를 모읍니다.
    sources: list[dict[str, str]] = []
    candidate = response.candidates[0] if response.candidates else None
    metadata = candidate.grounding_metadata if candidate else None
    # grounding_chunks는 답변의 근거로 사용된 검색 결과 목록입니다.
    for chunk in metadata.grounding_chunks or [] if metadata else []:
        if chunk.web and chunk.web.uri:
            source = {
                "title": chunk.web.title or chunk.web.uri,
                "url": chunk.web.uri,
                "domain": chunk.web.domain or "",
            }
            if source not in sources:
                sources.append(source)
    return response.text or "", sources


def _parse_json(text: str) -> dict[str, Any]:
    """평가 모델의 JSON 문자열을 Python 딕셔너리로 바꿉니다.

    모델이 JSON 앞뒤에 ```json 같은 마크다운 표시를 붙여도 먼저 제거합니다.
    JSON이 아니거나 객체가 아니면 조용히 넘기지 않고 오류를 내서 원인을
    발견할 수 있게 합니다.
    """
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    value = json.loads(cleaned)
    if not isinstance(value, dict):
        raise ValueError("Expected the model to return a JSON object.")
    return value


def draft_plan(state: ResearchState) -> dict[str, Any]:
    """새 조사 계획을 만들거나 사용자의 피드백으로 기존 계획을 고칩니다.

    이 단계에서는 조사 자체를 하지 않습니다. 계획과 피드백을 프롬프트에
    넣어 Gemini를 부르고, 새 계획을 상태 업데이트로 반환합니다.
    """
    previous = state.get("research_plan", "")
    feedback = state.get("user_feedback", "")
    prompt = f"""Create a concise, action-oriented research plan for this exact topic:
{state["topic"]}

Current date: 2026-11-30. Preserve exact entities and time period. Do not
research or answer the question yet. Return 5-7 bullet goals prefixed
[RESEARCH], followed by implied deliverables prefixed [DELIVERABLE].
Existing plan: {previous or "(none)"}
User feedback: {feedback or "(none)"}
"""
    # 이 요청에는 웹 검색을 켜지 않습니다. 주제 조사보다 계획 작성이 목적입니다.
    plan, _ = _generate(prompt)
    # 노드는 전체 상태 대신 바뀐 필드만 반환합니다. LangGraph가 기존 상태와 합칩니다.
    return {"research_plan": plan.strip(), "user_feedback": ""}


def request_approval(
    state: ResearchState,
) -> Command[Literal["outline", "draft_plan"]]:
    """계획을 보여주고 사용자의 승인이나 수정 의견을 기다립니다.

    `interrupt()`는 그래프를 멈춥니다. 체크포인터가 있어야 현재 상태를
    저장할 수 있고, CLI가 같은 thread ID로 `Command(resume=...)`를 보내면
    여기서 이어집니다.
    """
    # CLI가 사용자에게 보여줄 정보를 담아 실행을 일시 정지합니다.
    decision = interrupt(
        {
            "kind": "plan_approval",
            "topic": state["topic"],
            "plan": state.get("research_plan", ""),
            "instructions": "Enter 'approve' to start research, or type feedback to revise the plan.",
        }
    )
    # interrupt가 재개되면 사용자가 입력한 내용을 승인인지 수정인지 판별합니다.
    answer = str(decision).strip()
    if answer.lower() in {"approve", "approved", "yes", "y", "승인", "진행"}:
        # 승인한 경우 보완 검색 횟수를 초기화하고 목차 단계로 이동합니다.
        return Command(update={"refinement_count": 0}, goto="outline")
    # 그 외 입력은 계획 수정 의견으로 저장하고 계획 작성 노드로 돌아갑니다.
    return Command(update={"user_feedback": answer}, goto="draft_plan")


def create_outline(state: ResearchState) -> dict[str, str]:
    """승인된 계획을 바탕으로 보고서 목차를 만듭니다."""
    # 계획에서 주제와 기간을 유지하고, 결과 보고서의 4~6개 섹션을 요청합니다.
    outline, _ = _generate(
        "Create a 4-6 section markdown report outline for the exact approved "
        f"topic {state['topic']!r}, based on this plan:\n{state['research_plan']}\n"
        "Preserve products, entities, and requested date range. Do not add a sources section."
    )
    # 다음 조사 단계가 참고할 목차를 상태에 기록합니다.
    return {"report_sections": outline.strip()}


def research(state: ResearchState) -> dict[str, Any]:
    """승인된 계획과 목차를 Google Search grounding으로 조사합니다."""
    # search=True가 실제 웹 검색을 사용하게 하는 지점입니다.
    findings, sources = _generate(
        f"""Research the exact requested subject and time range. Do not substitute
a generic industry overview. Use authoritative sources and identify whether
evidence is an official survey, a self-selected poll, or anecdotal reporting.
If no representative preference survey exists for the requested period, say so
clearly. Cover each research goal and this report outline.

Topic: {state["topic"]}
Approved plan: {state["research_plan"]}
Outline: {state.get("report_sections", "")}
Previous findings to extend (if any): {state.get("section_research_findings", "")}
Evaluation feedback (if any): {state.get("research_evaluation", {})}
""",
        search=True,
    )
    # 이전 검색 출처를 보존하면서 새 출처만 뒤에 추가합니다.
    all_sources = list(state.get("sources", []))
    for source in sources:
        if source not in all_sources:
            all_sources.append(source)
    # 조사 내용과 출처 목록을 평가 노드가 읽도록 상태에 저장합니다.
    return {"section_research_findings": findings, "sources": all_sources}


def evaluate(state: ResearchState) -> dict[str, Any]:
    """조사 결과가 충분한지 평가하고 부족한 부분을 찾습니다."""
    # 평가 단계는 기존 조사 내용을 읽어 JSON 형식의 통과/실패 판정을 만듭니다.
    text, _ = _generate(
        f"""Critically evaluate the research quality for the exact topic.
Check coverage, source credibility, requested time range, and whether survey
evidence is distinguished from anecdotal polls. Do not dispute the premise.
Return one JSON object with keys grade ('pass' or 'fail'), comment (string),
follow_up_queries (list of specific strings). If adequate, grade pass and use
an empty query list. Be pragmatic: do not demand exhaustive coverage.

Topic: {state["topic"]}
Approved plan: {state["research_plan"]}
Findings: {state.get("section_research_findings", "")}
"""
    )
    # 다음 라우터는 grade와 후속 검색어를 보고 경로를 결정합니다.
    return {"research_evaluation": _parse_json(text)}


def route_evaluation(
    state: ResearchState,
) -> Command[Literal["refine", "compose"]]:
    """평가 결과에 따라 보고서 작성 또는 보완 검색으로 이동합니다.

    이 함수는 `build_graph()`에서 직접 연결하지 않는 보조 라우터입니다.
    현재 그래프는 순수 조건 함수 `_route_label()`과 `add_conditional_edges()`를
    사용합니다. 이 함수는 Command 방식 라우팅을 보여주는 참고 구현입니다.
    """
    count = int(state.get("refinement_count", 0))
    grade = state.get("research_evaluation", {}).get("grade")
    if grade == "pass" or count >= MAX_SEARCH_ITERATIONS:
        return Command(goto="compose")
    return Command(update={"refinement_count": count + 1}, goto="refine")


def refine(state: ResearchState) -> dict[str, Any]:
    """평가에서 찾은 부족한 점만 추가 검색하고 결과를 합칩니다."""
    # 평가 모델이 만든 후속 질문을 사용하면 같은 검색을 불필요하게 반복하지 않습니다.
    queries = state.get("research_evaluation", {}).get("follow_up_queries", [])
    text, sources = _generate(
        f"Search and answer these focused follow-up questions: {queries}\n"
        f"Topic: {state['topic']}\nApproved plan: {state['research_plan']}\n"
        f"Existing findings: {state.get('section_research_findings', '')}\n"
        "Integrate new evidence with the existing findings. Preserve dates and entities.",
        search=True,
    )
    # 보완 검색에서 찾은 출처를 기존 목록과 합치고 중복은 추가하지 않습니다.
    merged_sources = list(state.get("sources", []))
    for source in sources:
        if source not in merged_sources:
            merged_sources.append(source)
    # 검색 결과, 누적 출처, 재시도 횟수를 한 번에 갱신합니다.
    return {
        "section_research_findings": text,
        "sources": merged_sources,
        "refinement_count": int(state.get("refinement_count", 0)) + 1,
    }


def compose_report(state: ResearchState) -> dict[str, str]:
    """조사 결과를 출처 링크가 포함된 최종 보고서로 정리합니다."""
    # 모델에게 조사 내용과 허용된 출처 URL을 함께 주어 인라인 인용을 요청합니다.
    report, _ = _generate(
        f"""Write a clear, balanced markdown research report answering the exact
topic and respecting its time range. Follow this outline:\n{state.get("report_sections", "")}

Topic: {state["topic"]}
Approved plan: {state["research_plan"]}
Research findings: {state.get("section_research_findings", "")}
Evaluation: {state.get("research_evaluation", {})}
Available sources (cite only these URLs inline as [title](url)):
{json.dumps(state.get("sources", []), ensure_ascii=False)}

Never invent a survey or preference data. State evidence limits plainly and
distinguish official surveys from self-selected online polls. Do not state a
percentage, market share, poll result, or trend ratio unless that exact figure
appears in the research findings and you cite a supporting URL from the source
list in the same sentence. Do not infer or fabricate Google Trends percentages.
If a claim has no supporting URL in the source list, omit it or label it as
unverified instead of presenting it as fact. Never cite a URL outside the list.
"""
    )
    # CLI가 출력할 최종 결과를 상태에 넣습니다.
    return {"final_report": report.strip()}


def build_graph(*, checkpointer: Any = None) -> Any:
    """노드와 연결선을 등록해 실행 가능한 LangGraph를 만듭니다.

    노드는 각 작업 함수이고, 엣지는 다음에 실행할 노드를 나타냅니다.
    `checkpointer`를 전달하면 실행 상태를 저장할 수 있습니다. CLI는 여기에
    SQLite 체크포인터를 전달해 승인 대기 상태를 나중에 재개합니다.
    """
    # 상태 구조를 그래프에 알려 노드 간 공유 데이터의 형식을 정합니다.
    graph = StateGraph(ResearchState)
    # 각 작업 함수를 이름과 함께 그래프의 노드로 등록합니다.
    graph.add_node("draft_plan", draft_plan)
    graph.add_node("request_approval", request_approval)
    graph.add_node("outline", create_outline)
    graph.add_node("research", research)
    graph.add_node("evaluate", evaluate)
    graph.add_node("refine", refine)
    graph.add_node("compose", compose_report)
    # 기본 흐름: 시작 → 계획 작성 → 승인 대기.
    graph.add_edge(START, "draft_plan")
    graph.add_edge("draft_plan", "request_approval")
    # 승인된 계획은 목차 → 조사 → 평가 순서로 처리합니다.
    graph.add_edge("outline", "research")
    graph.add_edge("research", "evaluate")
    # 평가 결과에 따라 보완 조사 또는 보고서 작성으로 갈라집니다.
    graph.add_conditional_edges(
        "evaluate", _route_label, {"refine": "refine", "compose": "compose"}
    )
    graph.add_edge("refine", "evaluate")
    # 보고서를 만든 뒤 그래프를 종료합니다.
    graph.add_edge("compose", END)
    # compile 시 체크포인터가 설정되어 있으면 인터럽트/재개용 저장이 활성화됩니다.
    return graph.compile(checkpointer=checkpointer)


def _route_label(state: ResearchState) -> Literal["refine", "compose"]:
    """평가 상태를 보고 다음 노드 이름을 반환하는 순수 분기 함수입니다.

    `pass`이거나 설정된 보완 검색 횟수를 모두 썼으면 `compose`, 그 외에는
    `refine`을 돌려줍니다. 외부 API를 부르지 않으므로 빠르게 단위 테스트할 수 있습니다.
    """
    count = int(state.get("refinement_count", 0))
    if state.get("research_evaluation", {}).get("grade") == "pass":
        return "compose"
    return "compose" if count >= MAX_SEARCH_ITERATIONS else "refine"
