"""Graph structure and deterministic routing tests without model calls."""

from unittest.mock import MagicMock, patch

import httpx
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graph import (
    ResearchState,
    _generate,
    _merge_citations,
    _route_label,
    _search_web,
    build_graph,
    local_model,
)


def test_graph_compiles_with_expected_nodes() -> None:
    graph = build_graph()
    assert set(graph.nodes) == {
        "__start__",
        "draft_plan",
        "request_approval",
        "outline",
        "research",
        "evaluate",
        "refine",
        "compose",
    }


def test_pass_routes_to_composition() -> None:
    state: ResearchState = {
        "topic": "test",
        "research_evaluation": {"grade": "pass"},
    }
    assert _route_label(state) == "compose"


def test_failure_routes_to_refinement_under_limit() -> None:
    state: ResearchState = {
        "topic": "test",
        "research_evaluation": {"grade": "fail"},
        "refinement_count": 0,
    }
    with patch("app.graph.MAX_SEARCH_ITERATIONS", 2):
        assert _route_label(state) == "refine"


def test_failure_routes_to_composition_at_limit() -> None:
    state: ResearchState = {
        "topic": "test",
        "research_evaluation": {"grade": "fail"},
        "refinement_count": 2,
    }
    with patch("app.graph.MAX_SEARCH_ITERATIONS", 2):
        assert _route_label(state) == "compose"


def test_zero_refinements_skips_follow_up() -> None:
    state: ResearchState = {
        "topic": "test",
        "research_evaluation": {"grade": "fail"},
        "refinement_count": 0,
    }
    with patch("app.graph.MAX_SEARCH_ITERATIONS", 0):
        assert _route_label(state) == "compose"


def test_citations_only_use_search_result_urls() -> None:
    sources = [
        {
            "title": "Source",
            "url": "https://example.com/a",
            "domain": "example.com",
        }
    ]
    report = "Claim supported by [Source](https://example.com/a)."
    result = _merge_citations(report, sources)
    assert "## References" in result


def test_citations_reject_unknown_urls() -> None:
    sources = [
        {
            "title": "Source",
            "url": "https://example.com/a",
            "domain": "example.com",
        }
    ]
    report = "Unsupported [Source](https://not-searched.example)."
    try:
        _merge_citations(report, sources)
    except ValueError as exc:
        assert "not returned by web search" in str(exc)
    else:
        raise AssertionError("Unknown citation URL should be rejected.")


def test_local_model_is_configured_for_cpu() -> None:
    model = local_model()
    assert model.num_gpu == 0


def test_local_model_connection_error_has_setup_hint() -> None:
    with patch("app.graph.local_model") as model:
        model.return_value.invoke.side_effect = httpx.ConnectError("refused")
        try:
            _generate("hello")
        except RuntimeError as exc:
            assert "Ollama 서버에 연결할 수 없습니다" in str(exc)
            assert "ollama serve" in str(exc)
        else:
            raise AssertionError(
                "Connection failure should include setup guidance."
            )


def test_tavily_results_are_normalized_and_deduplicated() -> None:
    response = MagicMock()
    response.json.return_value = {
        "results": [
            {
                "title": "Search result",
                "url": "https://example.com/article",
                "content": "Relevant excerpt",
                "published_date": "2026-11-30",
            }
        ]
    }
    client = MagicMock()
    client.__enter__.return_value = client
    client.post.return_value = response

    with (
        patch("app.graph.TAVILY_API_KEY", "test-key"),
        patch("app.graph.httpx.Client", return_value=client),
    ):
        excerpts, sources = _search_web(["query one", "query two"])

    assert "Relevant excerpt" in excerpts
    assert sources == [
        {
            "title": "Search result",
            "url": "https://example.com/article",
            "domain": "example.com",
        }
    ]
    assert client.post.call_count == 2


def test_graph_interrupts_for_approval_then_completes_with_citation() -> None:
    source = {
        "title": "Search result",
        "url": "https://example.com/research",
        "domain": "example.com",
    }
    with (
        patch(
            "app.graph._generate",
            side_effect=[
                "- [RESEARCH] Find evidence",
                "# Findings",
                "Verified findings",
                '{"grade":"pass","comment":"complete","follow_up_queries":[]}',
                "A claim [Search result](https://example.com/research).",
            ],
        ),
        patch(
            "app.graph._search_web", return_value=("Search snippet", [source])
        ),
    ):
        graph = build_graph(checkpointer=InMemorySaver())
        config = {"configurable": {"thread_id": "cpu-tavily-test"}}
        paused = graph.invoke({"topic": "example research"}, config)
        assert paused["__interrupt__"][0].value["kind"] == "plan_approval"

        completed = graph.invoke(Command(resume="approve"), config)

    assert (
        "A claim [Search result](https://example.com/research)."
        in completed["final_report"]
    )
    assert "## References" in completed["final_report"]
