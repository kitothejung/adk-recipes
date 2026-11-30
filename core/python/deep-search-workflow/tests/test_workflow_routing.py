"""Deterministic tests for ADK workflow routing without external API calls."""

import os
from unittest.mock import MagicMock, patch

os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "test-project")
os.environ.setdefault("MODEL_NAME", "gemini-3.5-flash")

with patch("google.auth.default", return_value=(MagicMock(), "test-project")):
    from app.agent import research_pipeline, select_research_route


def test_research_workflow_is_a_graph() -> None:
    """The autonomous research pipeline is an ADK Workflow graph."""
    assert research_pipeline.name == "research_pipeline"
    node_names = {node.name for node in research_pipeline.graph.nodes}
    assert {
        "prepare_research",
        "section_planner",
        "section_researcher",
        "research_evaluator",
        "route_after_evaluation",
        "enhanced_search_executor",
        "report_composer_with_citations",
    } <= node_names


def test_pass_routes_to_report_without_more_refinement() -> None:
    """A passing evaluation ends the loop immediately."""
    assert select_research_route("pass", 0, 2) == ("finish", 0)


def test_failed_evaluation_routes_to_refinement_and_increments_count() -> None:
    """A failed evaluation gets another search while below the configured cap."""
    assert select_research_route("fail", 0, 2) == ("refine", 1)


def test_retry_cap_routes_to_report_even_after_failure() -> None:
    """The loop exits after the configured number of follow-up passes."""
    assert select_research_route("fail", 2, 2) == ("finish", 2)


def test_zero_retry_cap_skips_follow_up_search() -> None:
    """A zero retry cap still allows initial research and report composition."""
    assert select_research_route("fail", 0, 0) == ("finish", 0)
