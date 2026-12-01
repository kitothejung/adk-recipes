"""Environment-backed configuration for the CLI application."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b-instruct")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
MAX_SEARCH_ITERATIONS = max(0, int(os.getenv("MAX_SEARCH_ITERATIONS", "2")))
CHECKPOINT_DB = os.getenv("CHECKPOINT_DB", "deep_search.sqlite")
