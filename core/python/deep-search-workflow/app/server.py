"""Run ADK API server with Cloud Trace and Logging OTel export.

Cloud Run's native Monitoring metrics already cover request rate, latency,
CPU, memory, and instance count. The ADK 2.15.x OTLP metrics exporter returns
HTTP 400 for its 5-second metric batches in this project, so keep its trace
and log exporters enabled while leaving metric export to Cloud Run Monitoring.
"""

from __future__ import annotations

import logging
from typing import Any

from google.adk.telemetry import google_cloud

from app.graph_overlay import install_workflow_graph_overlay

install_workflow_graph_overlay()

_get_gcp_exporters = google_cloud.get_gcp_exporters
_logger = logging.getLogger(__name__)


def _get_trace_and_log_exporters(
    *,
    enable_cloud_tracing: bool = False,
    enable_cloud_metrics: bool = False,
    enable_cloud_logging: bool = False,
    google_auth: Any = None,
) -> Any:
    exporters = _get_gcp_exporters(
        enable_cloud_tracing=enable_cloud_tracing,
        enable_cloud_metrics=False,
        enable_cloud_logging=enable_cloud_logging,
        google_auth=google_auth,
    )
    _logger.info(
        "Cloud OTel exporters configured: trace_processors=%d "
        "log_processors=%d metrics=disabled",
        len(exporters.span_processors),
        len(exporters.log_record_processors),
    )
    return exporters


google_cloud.get_gcp_exporters = _get_trace_and_log_exporters

from google.adk.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
