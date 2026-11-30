"""Interactive command-line entry point with resumable SQLite checkpoints."""

from __future__ import annotations

import argparse
import sys
import uuid

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from .config import CHECKPOINT_DB
from .graph import build_graph


def main() -> None:
    """Run a research conversation in the terminal."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    # 검색 주제를 명령 뒤에 직접 쓸 수 있습니다.
    # 예: python -m app.cli "Galaxy Fold preference survey"
    parser = argparse.ArgumentParser(
        description="Research a topic with a resumable LangGraph workflow."
    )
    parser.add_argument(
        "topic",
        nargs="?",
        help="Research topic to search, or 'resume' to continue a saved thread.",
    )
    args = parser.parse_args()
    # 주제를 인자로 받지 않았으면 기존처럼 실행 후 터미널에서 입력받습니다.
    topic = (
        args.topic
        or input("Research topic (or 'resume' to continue a thread): ").strip()
    )
    with SqliteSaver.from_conn_string(CHECKPOINT_DB) as checkpointer:
        graph = build_graph(checkpointer=checkpointer)
        if topic.lower() == "resume":
            thread_id = input("Thread ID: ").strip()
            config = {"configurable": {"thread_id": thread_id}}
            snapshot = graph.get_state(config)
            if not snapshot.values:
                print("No saved research thread found.")
                return
            pending_interrupts = [
                item for task in snapshot.tasks for item in task.interrupts
            ]
            if pending_interrupts:
                payload = pending_interrupts[0].value
                print("\nProposed research plan:\n")
                print(payload["plan"])
                print(f"\n{payload['instructions']}")
                answer = input("> ").strip()
                result = graph.invoke(Command(resume=answer), config)
            else:
                print(
                    "This thread has no pending approval and is already complete."
                )
                if snapshot.values.get("final_report"):
                    print("\nFinal research report\n")
                    print(snapshot.values["final_report"])
                return
        else:
            thread_id = str(uuid.uuid4())
            config = {"configurable": {"thread_id": thread_id}}
            result = graph.invoke({"topic": topic}, config)
        print(f"\nThread ID: {thread_id}")

        while True:
            interrupts = result.get("__interrupt__", [])
            if interrupts:
                payload = interrupts[0].value
                print("\nProposed research plan:\n")
                print(payload["plan"])
                print(f"\n{payload['instructions']}")
                answer = input("> ").strip()
                result = graph.invoke(Command(resume=answer), config)
                continue
            report = result.get("final_report")
            if report:
                print("\nFinal research report\n")
                print(report)
            break


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
