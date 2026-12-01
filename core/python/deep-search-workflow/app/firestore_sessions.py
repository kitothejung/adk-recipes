"""Firestore-backed ADK session service for durable conversations."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from typing import Any

from google.adk.events import Event
from google.adk.sessions import InMemorySessionService
from google.adk.sessions import Session
from google.adk.sessions import _session_util
from google.adk.sessions.base_session_service import GetSessionConfig
from google.adk.sessions.base_session_service import ListSessionsResponse
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from opentelemetry import trace
from pydantic_core import to_jsonable_python


class FirestoreSessionService(InMemorySessionService):
    """Persist ADK sessions, events, and scoped state in Firestore."""

    def __init__(self, uri: str = "firestore://adk_sessions", **_: Any) -> None:
        super().__init__()
        self._project = os.environ.get("GOOGLE_CLOUD_PROJECT")
        self._collection_name = uri.removeprefix("firestore://").strip("/") or os.getenv(
            "ADK_SESSION_COLLECTION", "adk_sessions"
        )
        if self._collection_name == "adk_sessions":
            self._collection_name = os.getenv(
                "ADK_SESSION_COLLECTION", self._collection_name
            )
        self._client = firestore.Client(project=self._project)
        self._collection = self._client.collection(self._collection_name)
        self._session_locks: dict[tuple[str, str, str], asyncio.Lock] = {}
        self._sessions_with_loaded_events: set[tuple[str, str, str]] = set()

    @staticmethod
    def _key(*parts: str) -> str:
        return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()

    @staticmethod
    def _json_value(value: Any) -> str:
        return json.dumps(
            to_jsonable_python(value, fallback=str),
            ensure_ascii=False,
            separators=(",", ":"),
        )

    @staticmethod
    def _state_values_ref(parent_ref: Any) -> Any:
        return parent_ref.collection("state_values")

    async def _read_state_values(self, collection_ref: Any) -> dict[str, Any]:
        documents = await asyncio.to_thread(lambda: list(collection_ref.stream()))
        return {
            data["state_key"]: json.loads(data["value_json"])
            for document in documents
            if (data := document.to_dict() or {})
        }

    async def _write_state_values(
        self,
        collection_ref: Any,
        values: dict[str, Any],
        *,
        batch: Any = None,
    ) -> None:
        writes = []
        for key, value in values.items():
            ref = collection_ref.document(self._key(key))
            data = {"state_key": key, "value_json": self._json_value(value)}
            if batch is None:
                writes.append((ref, data))
            else:
                batch.set(ref, data)
        if batch is None:
            for offset in range(0, len(writes), 450):
                chunk = writes[offset : offset + 450]
                write_batch = self._client.batch()
                for ref, data in chunk:
                    write_batch.set(ref, data)
                await asyncio.to_thread(write_batch.commit)

    async def _delete_subcollection(self, collection_ref: Any) -> None:
        documents = await asyncio.to_thread(lambda: list(collection_ref.stream()))
        for document in documents:
            await asyncio.to_thread(document.reference.delete)

    def _session_ref(self, app_name: str, user_id: str, session_id: str) -> Any:
        return self._collection.document(self._key(app_name, user_id, session_id))

    def _scope_ref(self, scope: str, app_name: str, user_id: str = "") -> Any:
        return self._client.collection(f"{self._collection_name}_{scope}").document(
            self._key(app_name, user_id)
        )

    def _lock_for(self, app_name: str, user_id: str, session_id: str) -> asyncio.Lock:
        key = (app_name, user_id, session_id)
        return self._session_locks.setdefault(key, asyncio.Lock())

    async def _load_session(
        self,
        app_name: str,
        user_id: str,
        session_id: str,
        *,
        include_events: bool = True,
    ) -> bool:
        ref = self._session_ref(app_name, user_id, session_id)
        snapshot = await asyncio.to_thread(ref.get)
        if not snapshot.exists:
            return False
        data = snapshot.to_dict() or {}
        key = (app_name, user_id, session_id)
        current = self.sessions.get(app_name, {}).get(user_id, {}).get(session_id)
        events: list[Event] = current.events if current else []
        if include_events:
            event_docs = await asyncio.to_thread(
                lambda: list(ref.collection("events").order_by("sequence").stream())
            )
            events = [Event.model_validate(item.to_dict()["event"]) for item in event_docs]
            self._sessions_with_loaded_events.add(key)
        state = await self._read_state_values(self._state_values_ref(ref))
        session = Session(
            app_name=app_name,
            user_id=user_id,
            id=session_id,
            state=state,
            events=events,
            last_update_time=float(data.get("last_update_time", 0)),
        )
        self.sessions.setdefault(app_name, {}).setdefault(user_id, {})[session_id] = session

        user_state = await self._read_state_values(
            self._state_values_ref(self._scope_ref("user_state", app_name, user_id))
        )
        if user_state:
            self.user_state.setdefault(app_name, {}).setdefault(user_id, {}).update(user_state)
        app_state = await self._read_state_values(
            self._state_values_ref(self._scope_ref("app_state", app_name))
        )
        if app_state:
            self.app_state.setdefault(app_name, {}).update(app_state)
        return True

    async def _write_session(self, session: Session, *, create: bool = False) -> None:
        ref = self._session_ref(session.app_name, session.user_id, session.id)
        data = {
            "app_name": session.app_name,
            "user_id": session.user_id,
            "session_id": session.id,
            "last_update_time": session.last_update_time,
        }
        if create:
            await asyncio.to_thread(ref.create, data)
        else:
            await asyncio.to_thread(ref.set, data)

    async def _write_scoped_state(
        self, app_name: str, user_id: str, delta: dict[str, Any]
    ) -> None:
        scopes = _session_util.extract_state_delta(delta)
        user_ref = self._state_values_ref(
            self._scope_ref("user_state", app_name, user_id)
        )
        await self._write_state_values(user_ref, scopes["user"])
        self.user_state.setdefault(app_name, {}).setdefault(user_id, {}).update(
            scopes["user"]
        )

        app_ref = self._state_values_ref(self._scope_ref("app_state", app_name))
        await self._write_state_values(app_ref, scopes["app"])
        self.app_state.setdefault(app_name, {}).update(scopes["app"])

    async def create_session(
        self,
        *,
        app_name: str,
        user_id: str,
        state: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> Session:
        session = await super().create_session(
            app_name=app_name, user_id=user_id, state=state, session_id=session_id
        )
        stored = self.sessions[app_name][user_id][session.id]
        key = (app_name, user_id, session.id)
        self._sessions_with_loaded_events.add(key)
        try:
            await self._write_session(stored, create=True)
            await self._write_state_values(
                self._state_values_ref(self._session_ref(app_name, user_id, session.id)),
                stored.state,
            )
            await self._write_scoped_state(app_name, user_id, state or {})
        except Exception:
            self.sessions.get(app_name, {}).get(user_id, {}).pop(session.id, None)
            self._sessions_with_loaded_events.discard(key)
            raise
        return session

    async def get_session(
        self,
        *,
        app_name: str,
        user_id: str,
        session_id: str,
        config: GetSessionConfig | None = None,
    ) -> Session | None:
        if (app_name, user_id, session_id) not in self._sessions_with_loaded_events:
            if not await self._load_session(app_name, user_id, session_id):
                return None
        return await super().get_session(
            app_name=app_name, user_id=user_id, session_id=session_id, config=config
        )

    async def list_sessions(
        self, *, app_name: str, user_id: str | None = None
    ) -> ListSessionsResponse:
        query = self._collection.where(filter=FieldFilter("app_name", "==", app_name))
        if user_id is not None:
            query = query.where(filter=FieldFilter("user_id", "==", user_id))
        documents = await asyncio.to_thread(lambda: list(query.stream()))
        for document in documents:
            data = document.to_dict() or {}
            await self._load_session(
                app_name,
                data["user_id"],
                data["session_id"],
                include_events=False,
            )
        return await super().list_sessions(app_name=app_name, user_id=user_id)

    async def delete_session(self, *, app_name: str, user_id: str, session_id: str) -> None:
        ref = self._session_ref(app_name, user_id, session_id)
        await self._delete_subcollection(ref.collection("events"))
        await self._delete_subcollection(self._state_values_ref(ref))
        await asyncio.to_thread(ref.delete)
        await super().delete_session(
            app_name=app_name, user_id=user_id, session_id=session_id
        )
        self._sessions_with_loaded_events.discard((app_name, user_id, session_id))

    async def append_event(self, session: Session, event: Event) -> Event:
        async with self._lock_for(session.app_name, session.user_id, session.id):
            old_count = len(session.events)
            result = await super().append_event(session, event)
            if event.partial:
                return result
            stored = self.sessions[session.app_name][session.user_id][session.id]
            if len(stored.events) <= old_count:
                return result

            sequence = len(stored.events) - 1
            session_ref = self._session_ref(
                session.app_name, session.user_id, session.id
            )
            batch = self._client.batch()
            batch.set(
                session_ref.collection("events").document(f"{sequence:012d}"),
                {"sequence": sequence, "event": result.model_dump(mode="json")},
            )
            batch.set(
                session_ref,
                {
                    "app_name": stored.app_name,
                    "user_id": stored.user_id,
                    "session_id": stored.id,
                    "last_update_time": stored.last_update_time,
                },
            )
            delta = event.actions.state_delta if event.actions else {}
            state_scopes = _session_util.extract_state_delta(delta or {})
            await self._write_state_values(
                self._state_values_ref(session_ref), state_scopes["session"], batch=batch
            )
            with trace.get_tracer(__name__).start_as_current_span(
                "deep_search.session_event_persist"
            ) as span:
                span.set_attribute("firestore.collection", self._collection_name)
                span.set_attribute("session.event_sequence", sequence)
                try:
                    await asyncio.to_thread(batch.commit)
                    if delta:
                        await self._write_scoped_state(
                            session.app_name, session.user_id, delta
                        )
                except Exception as exc:
                    span.record_exception(exc)
                    span.set_status(
                        trace.Status(trace.StatusCode.ERROR, type(exc).__name__)
                    )
                    raise
            return result

    async def get_user_state(self, *, app_name: str, user_id: str) -> dict[str, Any]:
        return await self._read_state_values(
            self._state_values_ref(self._scope_ref("user_state", app_name, user_id))
        )
