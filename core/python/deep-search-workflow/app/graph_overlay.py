"""Expand workflow tool internals in ADK's developer graph endpoint."""

from __future__ import annotations

from typing import Any

import graphviz
from google.adk.agents.base_agent import BaseAgent
from google.adk.tools._node_tool import NodeTool
from google.adk.workflow import Workflow


def install_workflow_graph_overlay() -> None:
    """Work around ADK Dev UI graph serialization that treats Workflow tools as opaque."""
    from google.adk.cli import agent_graph
    from google.adk.cli import dev_server
    from google.adk.cli.utils import graph_serialization

    original = agent_graph.get_agent_graph

    async def get_agent_graph_with_workflows(
        root_agent: Any,
        highlights_pairs: Any,
        image: bool = False,
        dark_mode: bool = True,
    ) -> Any:
        graph = await original(
            root_agent,
            highlights_pairs,
            image=False,
            dark_mode=dark_mode,
        )
        if not isinstance(graph, graphviz.Digraph):
            return graph

        tools = await root_agent.canonical_tools()
        for tool in tools:
            workflow = tool.node if isinstance(tool, NodeTool) else tool
            if not isinstance(workflow, Workflow) or workflow.graph is None:
                continue

            cluster = graphviz.Digraph(name=f"cluster_workflow_{workflow.name}")
            cluster.attr(
                label=workflow.name,
                style="rounded,dashed",
                color="#64748B",
                fontcolor="#CBD5E1",
            )
            start_names: list[str] = []
            for edge in workflow.graph.edges:
                if edge.from_node.name == "__START__":
                    start_names.append(edge.to_node.name)
                if edge.to_node.name == "__START__":
                    continue
                edge_label = str(edge.route) if edge.route is not None else ""
                cluster.edge(
                    edge.from_node.name,
                    edge.to_node.name,
                    label=edge_label,
                    color="#94A3B8",
                    fontcolor="#CBD5E1",
                )

            node_names = {node.name for node in workflow.graph.nodes}
            node_names.discard("__START__")
            for node in workflow.graph.nodes:
                if node.name == "__START__":
                    continue
                caption = f"✦ {node.name}" if isinstance(node, BaseAgent) else f"ƒ {node.name}"
                cluster.node(
                    node.name,
                    caption,
                    shape="box",
                    style="rounded,filled",
                    fillcolor="#1E293B",
                    color="#64748B",
                    fontcolor="#F8FAFC",
                )
            graph.subgraph(cluster)
            for name in start_names:
                if name in node_names:
                    graph.edge(root_agent.name, name, color="#60A5FA")

        if image:
            return graph.pipe(format="png")
        return graph

    agent_graph.get_agent_graph = get_agent_graph_with_workflows

    original_serialize_app_info = graph_serialization.serialize_app_info

    def serialize_app_info_with_workflows(app: Any, readme: str | None = None) -> dict[str, Any]:
        app_info = original_serialize_app_info(app, readme)
        root = app.root_agent
        workflow = None
        for tool in getattr(root, "tools", []):
            candidate = tool.node if isinstance(tool, NodeTool) else tool
            if isinstance(candidate, Workflow) and candidate.graph is not None:
                workflow = candidate
                break
        if workflow is None:
            return app_info

        root_info = app_info.get("root_agent", {})
        root_tools = [
            tool for tool in root_info.get("tools", [])
            if tool.get("name") != workflow.name
        ]
        root_info["tools"] = root_tools

        nodes = [{
            "name": root.name,
            "type": "agent",
            "tools": root_tools,
        }, {"name": workflow.name, "type": "workflow"}]
        edges = []
        for tool in root_tools:
            edges.append({
                "from_node": {"name": root.name},
                "to_node": {"name": tool["name"]},
                "is_tool_edge": True,
            })

        edges.append({
            "from_node": {"name": root.name},
            "to_node": {"name": workflow.name},
        })
        start_nodes = []
        for node in workflow.graph.nodes:
            if node.name == "__START__":
                continue
            nodes.append({
                "name": node.name,
                "type": "agent" if isinstance(node, BaseAgent) else "function",
            })
        for edge in workflow.graph.edges:
            from_name = edge.from_node.name
            to_name = edge.to_node.name
            if from_name == "__START__":
                start_nodes.append(to_name)
                continue
            if to_name == "__START__" or to_name == "__END__":
                continue
            edge_data = {
                "from_node": {"name": from_name},
                "to_node": {"name": to_name},
            }
            if edge.route is not None:
                edge_data["route"] = str(edge.route)
            edges.append(edge_data)
        for name in start_nodes:
            edges.append({
                "from_node": {"name": workflow.name},
                "to_node": {"name": name},
            })

        # The workflow is a tool at runtime. This root graph is a display-only
        # projection so the Dev UI can show the complete approved-research path.
        root_info["graph"] = {"nodes": nodes, "edges": edges}
        return app_info

    graph_serialization.serialize_app_info = serialize_app_info_with_workflows
    dev_server.serialize_app_info = serialize_app_info_with_workflows
