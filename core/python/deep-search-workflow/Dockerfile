FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY app ./app
EXPOSE 8080
CMD ["uv", "run", "python", "-m", "app.server", "api_server", "app", "--host", "0.0.0.0", "--port", "8080", "--no-reload", "--with_ui", "--otel_to_cloud", "--session_service_uri", "firestore://adk_sessions"]
