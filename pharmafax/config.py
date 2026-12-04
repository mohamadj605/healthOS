"""Settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    return Path(os.environ.get("HEALTHOS_DATA_DIR", REPO_ROOT / "data"))


def synthetic_dir() -> Path:
    return data_dir() / "synthetic"


def db_path() -> Path:
    return data_dir() / "app.db"


def extractor_name() -> str:
    # "mock" needs no API key and makes no network calls; "claude" calls the API.
    return os.environ.get("HEALTHOS_EXTRACTOR", "mock")


def model() -> str:
    return os.environ.get("HEALTHOS_MODEL", "claude-opus-5-5")


def effort() -> str:
    return os.environ.get("HEALTHOS_EFFORT", "medium")
