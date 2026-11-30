"""Environment-backed configuration for the CLI application."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

MODEL_NAME = os.getenv("MODEL_NAME", "gemini-3.7-flash")
MAX_SEARCH_ITERATIONS = max(0, int(os.getenv("MAX_SEARCH_ITERATIONS", "2")))
CHECKPOINT_DB = os.getenv("CHECKPOINT_DB", "deep_search.sqlite")
GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT")
GOOGLE_CLOUD_LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "global")
