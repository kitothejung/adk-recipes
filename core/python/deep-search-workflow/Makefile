install:
	uv sync

run:
	uv run adk run app --in_memory

api-server:
	uv run adk api_server app

web:
	uv run adk web --port 8501

test:
	uv run pytest -q

lint:
	uv sync --dev --extra lint
	uv run codespell
	uv run ruff check . --diff
	uv run ruff format . --check --diff
	uv run mypy .
