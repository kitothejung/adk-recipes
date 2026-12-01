"""Local-only Playwright smoke test for the ADK Web UI."""

from __future__ import annotations

import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Page, sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


@pytest.fixture(scope="module")
def local_adk_web() -> Iterator[str]:
    port = _free_local_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["GOOGLE_CLOUD_PROJECT"] = env.get("GOOGLE_CLOUD_PROJECT", "local-ui-smoke-test")
    env["GOOGLE_CLOUD_LOCATION"] = "global"
    env["MODEL_NAME"] = env.get("MODEL_NAME", "gemini-3.5-flash-lite")

    process = subprocess.Popen(
        [
            "uv",
            "run",
            "--no-sync",
            "python",
            "-m",
            "app.server",
            "web",
            "app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-reload",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 45
    try:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.fail(f"Local ADK Web exited early with status {process.returncode}")
            try:
                with urllib.request.urlopen(base_url, timeout=1) as response:
                    if response.status == 200:
                        break
            except (OSError, urllib.error.URLError):
                time.sleep(0.25)
        else:
            pytest.fail("Local ADK Web did not become ready within 45 seconds")
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def test_adk_web_ui_renders_locally(local_adk_web: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page: Page = browser.new_page()
        try:
            response = page.goto(local_adk_web, wait_until="networkidle", timeout=30_000)
            assert response is not None and response.status == 200
            assert page.locator("body").inner_text().strip()
            assert page.locator("button, input, textarea, [contenteditable='true']").count() > 0
            graph_response = page.request.get(
                f"{local_adk_web}/dev/apps/app/build_graph_image"
            )
            assert graph_response.status == 200
            graphs = graph_response.json()
            pipeline_graph = graphs[""]["dotSrc"]
            assert "section_researcher" in pipeline_graph
            assert "report_composer_with_citations" in pipeline_graph
            assert "research_pipeline [label=" in pipeline_graph
        finally:
            browser.close()
