"""Graph structure and deterministic routing tests without model calls."""

from unittest.mock import patch

from app.graph import ResearchState, _route_label, build_graph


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
