.PHONY: install run test lint

install:
	uv sync

run:
	uv run python -m app.cli

search:
	uv run python -m app.cli "$(TOPIC)"

test:
	uv run pytest -q

lint:
	uv sync --extra lint
	uv run ruff check app tests
	uv run ruff format app tests --check
