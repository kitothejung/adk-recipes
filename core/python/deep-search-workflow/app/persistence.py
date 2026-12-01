"""Persist public research sources and completed reports to Google Cloud."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import os
import socket
import ssl
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urldefrag, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from google.cloud import firestore, storage
from opentelemetry import _logs
from opentelemetry import trace
from opentelemetry._logs import SeverityNumber

_MAX_SOURCE_BYTES = 5 * 1024 * 1024
_FETCH_TIMEOUT_SECONDS = 15
_USER_AGENT = "DeepSearchWorkflow/1.0 (public research source archive)"

def _emit_otel_log(
    *,
    event_name: str,
    body: str,
    severity_text: str,
    severity_number: SeverityNumber,
    attributes: dict[str, Any],
) -> None:
    """Look up the OTel logger at call time after ADK initializes providers."""
    _logs.get_logger(__name__).emit(
        event_name=event_name,
        body=body,
        severity_text=severity_text,
        severity_number=severity_number,
        attributes=attributes,
    )


def validate_public_https_url(url: str) -> str:
    """Return a normalized public HTTPS URL; reject local and private targets."""
    normalized, _fragment = urldefrag(url.strip())
    parsed = urlparse(normalized)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        raise ValueError("Only public HTTPS URLs on the default port are allowed")

    hostname = parsed.hostname.rstrip(".")
    if hostname.lower() == "localhost" or hostname.lower().endswith(".localhost"):
        raise ValueError("Localhost URLs cannot be archived")
    try:
        addresses = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("The source hostname could not be resolved") from exc
    if not addresses:
        raise ValueError("The source hostname did not resolve")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0].split("%")[0])
        if not ip.is_global:
            raise ValueError("Private or reserved network addresses cannot be archived")
    return normalized


class _SafeRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req: Request, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> Request | None:
        validate_public_https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_public_document(url: str) -> tuple[bytes, str, str]:
    safe_url = validate_public_https_url(url)
    request = Request(safe_url, headers={"User-Agent": _USER_AGENT})
    opener = build_opener(_SafeRedirectHandler())
    with opener.open(request, timeout=_FETCH_TIMEOUT_SECONDS) as response:
        final_url = validate_public_https_url(response.geturl())
        content_type = response.headers.get_content_type() or "application/octet-stream"
        content = response.read(_MAX_SOURCE_BYTES + 1)
    if len(content) > _MAX_SOURCE_BYTES:
        raise ValueError("Source document exceeds the 5 MiB archive limit")
    return content, content_type, final_url


def archive_source(source: dict[str, Any], session_id: str) -> dict[str, Any]:
    """Fetch a public grounding URL and archive its original response in GCS."""
    bucket_name = os.getenv("SOURCE_BUCKET")
    if not bucket_name:
        return {"archive_status": "skipped", "archive_reason": "SOURCE_BUCKET is unset"}

    url = str(source.get("url", ""))
    url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
    with trace.get_tracer(__name__).start_as_current_span(
        "deep_search.source_archive"
    ) as span:
        span.set_attribute("source.id", str(source.get("short_id", "unknown")))
        span.set_attribute("gcs.bucket", bucket_name)
        try:
            content, content_type, final_url = _fetch_public_document(url)
            bucket = storage.Client().bucket(bucket_name)
            session_key = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:24]
            blob = bucket.blob(
                f"sources/{session_key}/{source.get('short_id', url_hash)}-{url_hash[:12]}"
            )
            digest = hashlib.sha256(content).hexdigest()
            blob.metadata = {
                "source-url": url[:1800],
                "source-title": str(source.get("title", ""))[:500],
                "sha256": digest,
            }
            blob.upload_from_string(
                content, content_type=content_type, if_generation_match=0
            )
            span.set_attribute("archive.status", "archived")
            span.set_attribute("archive.bytes", len(content))
            _emit_otel_log(
                event_name="deep_search.source_archived",
                body="Public research source archived",
                severity_text="INFO",
                severity_number=SeverityNumber.INFO,
                attributes={
                    "source.id": source.get("short_id", "unknown"),
                    "archive.status": "archived",
                    "archive.size_bytes": len(content),
                },
            )
            return {
                "archive_status": "archived",
                "gcs_uri": f"gs://{bucket_name}/{blob.name}",
                "archive_content_type": content_type,
                "archive_size_bytes": len(content),
                "archive_final_url": final_url,
                "archive_sha256": digest,
                "archived_at": datetime.now(timezone.utc).isoformat(),
            }
        except Exception as exc:  # Keep the research result usable if one public page cannot be fetched.
            span.set_attribute("archive.status", "failed")
            span.record_exception(exc)
            _emit_otel_log(
                event_name="deep_search.source_archive_failed",
                body="Public research source archive failed",
                severity_text="WARNING",
                severity_number=SeverityNumber.WARN,
                attributes={
                    "source.id": source.get("short_id", "unknown"),
                    "archive.status": "failed",
                    "error.type": type(exc).__name__,
                },
            )
            logging.warning(
                "Could not archive source %s (%s)",
                source.get("short_id", "unknown"),
                type(exc).__name__,
            )
            return {"archive_status": "failed", "archive_error": type(exc).__name__}


def persist_report(
    *,
    session_id: str,
    user_id: str,
    report: str,
    research_plan: str,
    sources: dict[str, dict[str, Any]],
) -> str | None:
    """Write the final report and source archive references to Firestore."""
    project_id = os.getenv("GOOGLE_CLOUD_PROJECT")
    if not project_id:
        logging.info("Firestore report persistence skipped: project ID is unset")
        return None

    collection_name = os.getenv("REPORT_COLLECTION", "research_reports")
    stored_sources = {
        key: {
            name: value
            for name, value in source.items()
            if name in {
                "short_id", "title", "url", "domain", "archive_status",
                "archive_reason", "archive_error", "gcs_uri", "archive_content_type",
                "archive_size_bytes", "archive_final_url", "archive_sha256", "archived_at",
            }
        }
        for key, source in sources.items()
    }
    document = firestore.Client(project=project_id).collection(collection_name).document()
    with trace.get_tracer(__name__).start_as_current_span(
        "deep_search.report_persist"
    ) as span:
        span.set_attribute("firestore.collection", collection_name)
        span.set_attribute("report.source_count", len(stored_sources))
        try:
            document.set(
                {
                    "created_at": firestore.SERVER_TIMESTAMP,
                    "session_id": session_id,
                    "user_id": user_id,
                    "research_plan": research_plan[:100_000],
                    "report_markdown": report[:700_000],
                    "sources": stored_sources,
                    "source_count": len(stored_sources),
                    "report_sha256": hashlib.sha256(report.encode("utf-8")).hexdigest(),
                }
            )
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(trace.Status(trace.StatusCode.ERROR, type(exc).__name__))
            _emit_otel_log(
                event_name="deep_search.report_persist_failed",
                body="Research report persistence failed",
                severity_text="ERROR",
                severity_number=SeverityNumber.ERROR,
                attributes={
                    "report.source_count": len(stored_sources),
                    "error.type": type(exc).__name__,
                },
            )
            raise
    _emit_otel_log(
        event_name="deep_search.report_persisted",
        body="Research report persisted",
        severity_text="INFO",
        severity_number=SeverityNumber.INFO,
        attributes={
            "report.source_count": len(stored_sources),
            "firestore.collection": collection_name,
        },
    )
    logging.info(
        "Saved research report to Firestore collection=%s document=%s sources=%d",
        collection_name,
        document.id,
        len(stored_sources),
    )
    return document.id
