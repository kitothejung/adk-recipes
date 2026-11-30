"""LangGraph state graph with local Ollama inference and Tavily web search."""

from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from typing import Any, Literal, NotRequired, TypedDict

import httpx
from langchain_ollama import ChatOllama
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .config import (
    MAX_SEARCH_ITERATIONS,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    TAVILY_API_KEY,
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
    # Tavily 검색 응답에서 받은 웹 출처 목록입니다.
    sources: NotRequired[list[dict[str, str]]]
    # 그래프가 마지막에 사용자에게 돌려줄 보고서입니다.
    final_report: NotRequired[str]


@lru_cache(maxsize=1)
def local_model() -> ChatOllama:
    """Ollama에 설치된 로컬 모델을 재사용합니다.

    `num_gpu=0`으로 GPU 사용을 끄고 CPU 추론을 요청합니다. Ollama는 Windows에서
    로컬 서버를 제공합니다. 모델 크기는 `OLLAMA_MODEL`로 바꿀 수 있습니다.
    """
    return ChatOllama(
        model=OLLAMA_MODEL,
        base_url=OLLAMA_BASE_URL,
        temperature=0.2,
        reasoning=False,
        num_gpu=0,
        num_ctx=8192,
        num_predict=4096,
    )


def _generate(prompt: str) -> str:
    """프롬프트를 로컬 Ollama 모델에 보내 답변 문자열을 돌려줍니다."""
    # 모델 추론은 Ollama 로컬 API에만 요청합니다. 인터넷 검색과는 별도입니다.
    try:
        response = local_model().invoke(prompt)
    except httpx.ConnectError as exc:
        raise RuntimeError(
            f"Ollama 서버에 연결할 수 없습니다 ({OLLAMA_BASE_URL}). "
            "Windows Ollama 앱을 실행하거나 별도 터미널에서 `ollama serve`를 "
            "실행한 뒤 다시 시도하세요."
        ) from exc
    return str(response.content)


def _search_web(queries: list[str]) -> tuple[str, list[dict[str, str]]]:
    """Tavily로 웹 검색을 하고 검색 본문과 출처 링크를 정규화합니다.

    Tavily API 키는 이 함수에서만 사용합니다. 웹 검색에는 인터넷 연결이
    필요하지만, 검색 결과를 읽고 요약하는 LLM은 계속 로컬 Ollama입니다.
    """
    if not TAVILY_API_KEY:
        raise RuntimeError(
            "TAVILY_API_KEY가 없습니다. app/.env에 Tavily API 키를 설정하세요."
        )

    excerpts: list[str] = []
    sources_by_url: dict[str, dict[str, str]] = {}
    with httpx.Client(timeout=60.0) as client:
        # 검색 목표마다 질의하되, 호출 비용과 대기 시간을 위해 최대 5개로 제한합니다.
        for query in queries[:3]:
            response = client.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {TAVILY_API_KEY}"},
                json={
                    "query": query,
                    "search_depth": "basic",
                    "max_results": 3,
                    "include_raw_content": False,
                },
            )
            response.raise_for_status()
            for item in response.json().get("results", []):
                url = str(item.get("url", ""))
                if not url:
                    continue
                title = str(item.get("title") or url)
                sources_by_url[url] = {
                    "title": title,
                    "url": url,
                    "domain": url.split("/")[2] if "://" in url else "",
                }
                excerpts.append(
                    f"Query: {query}\nTitle: {title}\nURL: {url}\n"
                    f"Published: {item.get('published_date', 'unknown')}\n"
                    f"Content: {str(item.get('content', ''))[:1200]}"
                )
    return "\n\n---\n\n".join(excerpts), list(sources_by_url.values())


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
    넣어 로컬 모델을 부르고, 새 계획을 상태 업데이트로 반환합니다.
    """
    previous = state.get("research_plan", "")
    feedback = state.get("user_feedback", "")
    prompt = f"""Create a concise, action-oriented research plan for this exact topic:
{state["topic"]}

Current date: {date.today().isoformat()}. Preserve exact entities and time period. Do not
research or answer the question yet. Return 5-7 bullet goals prefixed
[RESEARCH], followed by implied deliverables prefixed [DELIVERABLE].
Existing plan: {previous or "(none)"}
User feedback: {feedback or "(none)"}
"""
    # 이 요청에는 웹 검색을 켜지 않습니다. 주제 조사보다 계획 작성이 목적입니다.
    plan = _generate(prompt)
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
    outline = _generate(
        "Create a 4-6 section markdown report outline for the exact approved "
        f"topic {state['topic']!r}, based on this plan:\n{state['research_plan']}\n"
        "Preserve products, entities, and requested date range. Do not add a sources section."
    )
    # 다음 조사 단계가 참고할 목차를 상태에 기록합니다.
    return {"report_sections": outline.strip()}


def research(state: ResearchState) -> dict[str, Any]:
    """Tavily 검색 결과를 모으고 로컬 모델이 조사 내용을 요약합니다."""
    # 승인된 계획에서 [RESEARCH]로 표시된 목표를 개별 검색 질의로 뽑습니다.
    plan_queries = [
        re.sub(r"^\s*[-*]\s*\[RESEARCH\]\s*", "", line).strip()
        for line in state["research_plan"].splitlines()
        if "[RESEARCH]" in line
    ]
    # 주제 자체와 가장 중요한 조사 목표를 검색합니다. API 호출 수를 제한합니다.
    queries = [state["topic"], *plan_queries[:2]]
    search_results, sources = _search_web(queries)
    # 인터넷에서 받은 검색 결과를 로컬 모델에 전달해 조사 요약을 작성합니다.
    findings = _generate(
        f"""Research the exact requested subject and time range. Do not substitute
a generic industry overview. Use authoritative sources and identify whether
evidence is an official survey, a self-selected poll, or anecdotal reporting.
If no representative preference survey exists for the requested period, say so
clearly. Cover each research goal and this report outline.

Topic: {state["topic"]}
Current date: {date.today().isoformat()}
Approved plan: {state["research_plan"]}
Outline: {state.get("report_sections", "")}
Tavily web search results:
{search_results}
Previous findings to extend (if any): {state.get("section_research_findings", "")}
Evaluation feedback (if any): {state.get("research_evaluation", {})}
""",
    )
    # 이전 검색 출처를 보존하면서 새 출처만 뒤에 추가합니다.
    all_sources = list(state.get("sources", []))
    for source in sources:
        all_sources = [
            item for item in all_sources if item["url"] != source["url"]
        ]
        all_sources.append(source)
    # 조사 내용과 출처 목록을 평가 노드가 읽도록 상태에 저장합니다.
    return {"section_research_findings": findings, "sources": all_sources}


def evaluate(state: ResearchState) -> dict[str, Any]:
    """조사 결과가 충분한지 평가하고 부족한 부분을 찾습니다."""
    # 평가 단계는 기존 조사 내용을 읽어 JSON 형식의 통과/실패 판정을 만듭니다.
    text = _generate(
        f"""Critically evaluate the research quality for the exact topic.
Check coverage, source credibility, requested time range, and whether survey
evidence is distinguished from anecdotal polls. Do not dispute the premise.
Return one JSON object with keys grade ('pass' or 'fail'), comment (string),
follow_up_queries (list of specific strings). If adequate, grade pass and use
an empty query list. Be pragmatic: do not demand exhaustive coverage.

Topic: {state["topic"]}
Current date: {date.today().isoformat()}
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
    search_results, sources = _search_web([str(query) for query in queries[:3]])
    text = _generate(
        f"Use these Tavily search results to answer the focused follow-up questions: {queries}\n"
        f"Topic: {state['topic']}\nCurrent date: {date.today().isoformat()}\n"
        f"Approved plan: {state['research_plan']}\n"
        f"New web search results:\n{search_results}\n"
        f"Existing findings: {state.get('section_research_findings', '')}\n"
        "Integrate new evidence with the existing findings. Preserve dates and entities.",
    )
    # 보완 검색에서 찾은 출처를 기존 목록과 합치고 중복은 추가하지 않습니다.
    merged_sources = list(state.get("sources", []))
    for source in sources:
        merged_sources = [
            item for item in merged_sources if item["url"] != source["url"]
        ]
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
    report = _generate(
        f"""Write a clear, balanced markdown research report answering the exact
topic and respecting its time range. Follow this outline:\n{state.get("report_sections", "")}

Topic: {state["topic"]}
Current date: {date.today().isoformat()}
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
    # 허용된 검색 출처만 링크되었는지 확인하고 실제 인용 목록을 붙입니다.
    report = _merge_citations(report.strip(), state.get("sources", []))
    # CLI가 출력할 최종 결과를 상태에 넣습니다.
    return {"final_report": report}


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


def _merge_citations(report: str, sources: list[dict[str, str]]) -> str:
    """보고서 링크를 실제 검색 결과에 있는 URL로 제한합니다."""
    allowed_urls = {source["url"] for source in sources}
    links = re.findall(r"\[([^\]]+)\]\((https?://[^)]+)\)", report)
    if any(url not in allowed_urls for _, url in links):
        raise ValueError(
            "The model cited a URL that was not returned by web search."
        )

    # 보고서가 실제로 인용한 출처만 참고문헌에 표시합니다.
    cited_urls = {url for _, url in links}
    cited_sources = [
        source for source in sources if source["url"] in cited_urls
    ]
    if cited_sources:
        references = "\n".join(
            f"- [{source['title']}]({source['url']})"
            for source in cited_sources
        )
        report = f"{report.rstrip()}\n\n## References\n\n{references}\n"
    return report
