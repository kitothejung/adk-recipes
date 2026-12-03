# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Approval UI frontend — thin FastAPI proxy to the ADK backend.

Serves the approval HTML and queries the backend's built-in ADK session
APIs to find expenses pending human approval:

- ``GET /pending-approvals`` → queries ADK session APIs on the backend
- ``POST /approve`` → backend ``POST /run`` (resumes HITL workflow)

On Cloud Run, uses ID tokens for service-to-service authentication.
Locally, calls the backend directly without auth.
"""

import asyncio
import base64
import json
import logging
import os
from urllib.parse import quote, urlsplit

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

logger = logging.getLogger(__name__)

BACKEND_URL = os.environ.get("BACKEND_URL", "http://localhost:8080")
USE_SERVICE_AUTH = os.environ.get("USE_SERVICE_AUTH", "false").lower() == "true"
APP_NAME = os.environ.get("APP_NAME", "expense_agent")

# Production matches the bundled ADK Dev UI's fixed ``user`` ID. Locally,
# keep using the subscription name sent by the local trigger test helper.
PUBSUB_SESSION_USER_ID = os.environ.get(
    "PUBSUB_SESSION_USER_ID", os.environ.get("PUBSUB_SUBSCRIPTION", "test-sub")
)
PUBSUB_TOPIC = os.environ.get("PUBSUB_TOPIC", "")

# Minimum expense amount that triggers the review path.
REVIEW_THRESHOLD = 100

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

app = FastAPI(title="Expense Approval UI")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


async def _get_auth_headers() -> dict[str, str]:
    """Get ID token headers for authenticated calls to the backend.

    On Cloud Run, the frontend's service account must have
    ``roles/run.invoker`` on the backend service. The metadata server
    provides an ID token scoped to the backend URL.
    """
    if not USE_SERVICE_AUTH:
        return {}

    import google.auth.transport.requests
    import google.oauth2.id_token

    auth_req = google.auth.transport.requests.Request()
    token = google.oauth2.id_token.fetch_id_token(auth_req, BACKEND_URL)
    return {"Authorization": f"Bearer {token}"}


def _extract_pending_approval(session: dict, user_id: str) -> dict | None:
    """Extract pending approval info from a session's events.

    Scans for an ``adk_request_input`` function call without a matching
    response, and collects the review context from
    ``emit_expense_alert`` if present.
    """
    request_input = None
    responded = False
    review_summary = None

    for event in session.get("events", []):
        content = event.get("content") or {}
        parts = content.get("parts") or []

        for part in parts:
            fc = part.get("functionCall")
            if fc:
                name = fc.get("name")
                if name == "emit_expense_alert":
                    args = fc.get("args", {})
                    if args.get("risk_summary"):
                        review_summary = args["risk_summary"]
                elif name == "adk_request_input":
                    args = fc.get("args", {})
                    payload = args.get("payload")
                    if isinstance(payload, str):
                        try:
                            payload = json.loads(payload)
                        except (json.JSONDecodeError, ValueError):
                            pass
                    request_input = {
                        "interrupt_id": fc.get("id", ""),
                        "message": args.get("message", ""),
                        "payload": payload,
                    }

            fr = part.get("functionResponse")
            if fr and fr.get("name") == "adk_request_input":
                responded = True

    if not request_input or responded:
        return None

    item = {
        "session_id": session["id"],
        "user_id": user_id,
        **request_input,
    }
    if review_summary:
        item["review"] = review_summary
    return item


@app.get("/")
async def root() -> RedirectResponse:
    """Send the service root to the approval UI."""
    return RedirectResponse("/approval", status_code=307)

@app.get("/approval")
async def approval_ui() -> FileResponse:
    """Serve the approval UI."""
    return FileResponse(os.path.join(STATIC_DIR, "approval.html"))


@app.get("/pending-approvals")
async def pending_approvals():
    """List expenses waiting for manager approval.

    Queries the backend's built-in ADK session APIs to find sessions
    with a pending ``adk_request_input`` function call. The ``user_id``
    is the Pub/Sub subscription name, set automatically by the ADK
    trigger handler when processing incoming messages.
    """
    user_id = PUBSUB_SESSION_USER_ID
    encoded_uid = quote(user_id, safe="")
    headers = await _get_auth_headers()

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            # List all sessions for this Pub/Sub subscription user.
            url = f"{BACKEND_URL}/apps/{APP_NAME}/users/{encoded_uid}/sessions"
            resp = await client.get(url, headers=headers)
            if resp.status_code != 200:
                return []
            sessions = resp.json()

            # Pre-filter: only sessions that went through the review path
            # (amount >= threshold). The state is populated in list response.
            review_ids = [
                s["id"]
                for s in sessions
                if s.get("state", {}).get("expense_data", {}).get("amount", 0)
                >= REVIEW_THRESHOLD
            ]
            if not review_ids:
                return []

            # Fetch full session details (with events) concurrently.
            async def fetch_session(sid: str) -> dict | None:
                r = await client.get(
                    f"{BACKEND_URL}/apps/{APP_NAME}/users/{encoded_uid}/sessions/{sid}",
                    headers=headers,
                )
                return r.json() if r.status_code == 200 else None

            full_sessions = await asyncio.gather(
                *(fetch_session(sid) for sid in review_ids)
            )

            pending = []
            for session in full_sessions:
                if not session:
                    continue
                item = _extract_pending_approval(session, user_id)
                if item:
                    pending.append(item)
            return pending

    except Exception:
        return []


@app.post("/submit-expense")
async def submit_expense(request: Request):
    """Publish a test expense to the configured Pub/Sub topic."""
    body = await request.json()
    if not isinstance(body, dict):
        from fastapi import HTTPException

        raise HTTPException(status_code=400, detail="Expected a JSON object.")
    try:
        amount = float(body.get("amount", 0))
    except (TypeError, ValueError):
        from fastapi import HTTPException

        raise HTTPException(status_code=400, detail="Amount must be a number.")
    if amount <= 0:
        from fastapi import HTTPException

        raise HTTPException(status_code=400, detail="Amount must be greater than zero.")

    expense = {
        "amount": amount,
        "submitter": str(body.get("submitter", "")).strip(),
        "category": str(body.get("category", "")).strip(),
        "description": str(body.get("description", "")).strip(),
        "date": str(body.get("date", "")).strip(),
    }
    if not all(expense.values()):
        from fastapi import HTTPException

        raise HTTPException(status_code=400, detail="All expense fields are required.")

    if not PUBSUB_TOPIC:
        from fastapi import HTTPException

        raise HTTPException(status_code=503, detail="PUBSUB_TOPIC is not configured.")

    def publish() -> dict:
        """Call Pub/Sub REST with the Cloud Run service account credentials."""
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/pubsub"]
        )
        url = f"https://pubsub.googleapis.com/v1/{PUBSUB_TOPIC}:publish"
        message = {
            "data": base64.b64encode(json.dumps(expense).encode()).decode(),
            "attributes": {"source": "approval-ui-test"},
        }
        with AuthorizedSession(credentials) as session:
            response = session.post(
                url, json={"messages": [message]}, timeout=30
            )
        response.raise_for_status()
        return response.json()

    try:
        result = await asyncio.to_thread(publish)
    except Exception as exc:
        logger.exception("Failed to publish test expense to Pub/Sub")
        from fastapi import HTTPException

        raise HTTPException(
            status_code=502, detail="Could not publish the expense to Pub/Sub."
        ) from exc

    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=202, content=result)


@app.post("/approve")
async def approve(request: Request):
    """Proxy an approval/rejection decision to the backend's POST /run."""
    body = await request.json()
    headers = await _get_auth_headers()
    headers["Content-Type"] = "application/json"
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{BACKEND_URL}/run", json=body, headers=headers, timeout=30.0
        )
    return resp.json()


@app.api_route("/adk", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
async def adk_ui_redirect():
    """Keep the ADK UI entry URL consistent with its path prefix."""
    return RedirectResponse(url="/adk/", status_code=307)


@app.get("/adk/")
async def adk_ui_entry():
    """Open the bundled ADK UI at its expected path."""
    return RedirectResponse(url="/adk/dev-ui/", status_code=307)


@app.api_route(
    "/adk/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
)
async def adk_ui_proxy(path: str, request: Request) -> StreamingResponse:
    """Proxy the ADK development UI through this IAP-protected service.

    The backend stays private to Cloud Run invokers. This frontend obtains its
    normal service identity token and forwards ADK UI/API traffic over the
    existing authenticated service-to-service connection.
    """
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower()
        not in {
            "host",
            "authorization",
            "x-serverless-authorization",
            "forwarded",
            "x-forwarded-host",
            "x-forwarded-proto",
            "content-length",
            "connection",
            "transfer-encoding",
        }
    }
    # The ADK server checks same-origin requests. Preserve the browser's
    # IAP-protected origin instead of forwarding Cloud Run's internal host.
    origin = request.headers.get("origin")
    if origin:
        parsed_origin = urlsplit(origin)
        headers["x-forwarded-host"] = parsed_origin.netloc
        headers["x-forwarded-proto"] = parsed_origin.scheme
    else:
        headers["x-forwarded-host"] = request.headers.get(
            "host", request.url.netloc
        )
        headers["x-forwarded-proto"] = request.url.scheme
    headers.update(await _get_auth_headers())
    # ADK's UI lives at /dev-ui/. Its compiled assets use the configured
    # /adk prefix, while API calls use /adk/apps, /adk/run, and /adk/dev.
    if path.startswith("dev-ui/"):
        upstream_path = path
    elif path.startswith("assets/") or (
        "." in path.rsplit("/", 1)[-1]
        and path.rsplit(".", 1)[-1] in {"js", "css", "ico", "svg", "png", "woff", "woff2"}
    ):
        upstream_path = f"dev-ui/{path}"
    else:
        upstream_path = path
    upstream_url = f"{BACKEND_URL}/{upstream_path}"
    if request.url.query:
        upstream_url = f"{upstream_url}?{request.url.query}"

    client = httpx.AsyncClient(timeout=None, follow_redirects=False)
    try:
        upstream_request = client.build_request(
            request.method,
            upstream_url,
            headers=headers,
            content=await request.body(),
        )
        upstream_response = await client.send(upstream_request, stream=True)
    except Exception:
        await client.aclose()
        raise

    response_headers = {
        key: value
        for key, value in upstream_response.headers.items()
        if key.lower()
        not in {"connection", "keep-alive", "transfer-encoding", "content-length"}
    }

    async def close_upstream() -> None:
        await upstream_response.aclose()
        await client.aclose()

    return StreamingResponse(
        upstream_response.aiter_raw(),
        status_code=upstream_response.status_code,
        headers=response_headers,
        background=BackgroundTask(close_upstream),
    )


if __name__ == "__main__":
    # Port resolution:
    #   * Cloud Run injects PORT into every container, so honouring it is
    #     required for the deployed frontend to receive traffic.
    #   * Locally, the backend also reads PORT (with default 8080). If both
    #     services shared a single PORT from .env, they'd collide on one
    #     port. FRONTEND_PORT is the local-only escape hatch: set it in
    #     .env alongside a distinct PORT for the backend to keep the two
    #     services on separate ports. Default 8081 preserves the original
    #     behaviour for a plain `make dev-frontend` with no env config.
    port = int(
        os.environ.get("FRONTEND_PORT") or os.environ.get("PORT", "8081")
    )
    uvicorn.run(app, host="0.0.0.0", port=port)  # noqa: S104

