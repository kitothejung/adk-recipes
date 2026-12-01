"""Register project-specific ADK service backends."""

from google.adk.cli.service_registry import get_service_registry

from app.firestore_sessions import FirestoreSessionService


get_service_registry().register_session_service(
    "firestore",
    lambda uri, **kwargs: FirestoreSessionService(uri=uri, **kwargs),
)
