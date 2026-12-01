from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "test-project")
os.environ.setdefault("MODEL_NAME", "gemini-3.5-flash")
with patch("google.auth.default", return_value=(MagicMock(), "test-project")):
    from app.firestore_sessions import FirestoreSessionService
    from app.persistence import archive_source, persist_report, validate_public_https_url


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/article",
        "https://localhost/article",
        "https://127.0.0.1/article",
        "https://user:pass@example.com/article",
        "https://example.com:8443/article",
    ],
)
def test_validate_public_https_url_rejects_unsafe_targets(url: str) -> None:
    with pytest.raises(ValueError):
        validate_public_https_url(url)


def test_validate_public_https_url_removes_fragment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.persistence.socket.getaddrinfo",
        lambda *_args, **_kwargs: [(None, None, None, None, ("8.8.8.8", 443))],
    )
    assert validate_public_https_url("https://example.com/path#section") == (
        "https://example.com/path"
    )


def test_archive_source_is_skipped_without_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOURCE_BUCKET", raising=False)
    assert archive_source({"url": "https://example.com", "short_id": "src-1"}, "s") == {
        "archive_status": "skipped",
        "archive_reason": "SOURCE_BUCKET is unset",
    }


def test_report_persistence_is_skipped_without_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    assert persist_report(
        session_id="session",
        user_id="user",
        report="# Report",
        research_plan="plan",
        sources={},
    ) is None


def test_firestore_session_state_json_supports_reserved_field_names() -> None:
    value = {"__session_metadata__": {"clientId": "dev-ui"}, "topic": "test"}
    assert FirestoreSessionService._json_value(value) == (
        '{"__session_metadata__":{"clientId":"dev-ui"},"topic":"test"}'
    )
