"""Settings from the environment and the repo-root `.env` file.

Precedence: command-line flag > real environment variable > `.env`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# database/tsmdb/config.py -> repo root. The package is installed editable, so
# this always points at the checkout.
REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"

DEFAULT_REPO = "Undertoe/tsm_historical_data"

BUNDLES_DIRNAME = "bundles"
DB_FILENAME = "tsm.duckdb"
ANALYSIS_DB_FILENAME = "analysis.duckdb"


class ConfigError(RuntimeError):
    """A setting is missing or unusable; the message says how to fix it."""


def _load_env() -> None:
    # override=False: a real environment variable beats the .env file.
    load_dotenv(ENV_FILE, override=False)


@dataclass(frozen=True)
class Paths:
    data_dir: Path

    @property
    def bundles(self) -> Path:
        return self.data_dir / BUNDLES_DIRNAME

    @property
    def db(self) -> Path:
        return self.data_dir / DB_FILENAME

    @property
    def analysis_db(self) -> Path:
        return self.data_dir / ANALYSIS_DB_FILENAME


def paths(data_dir: str | os.PathLike | None = None) -> Paths:
    """Resolve the data dir from the argument, TSM_DATA_DIR, or `.env`."""
    _load_env()
    value = data_dir or os.environ.get("TSM_DATA_DIR")
    if not value:
        raise ConfigError(
            f"No data dir. Set TSM_DATA_DIR in {ENV_FILE} (see .env.example) "
            "or pass --data-dir."
        )
    return Paths(Path(value).expanduser())


def github_token() -> str:
    _load_env()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token or token.startswith("github_pat_xxxx"):
        raise ConfigError(
            f"No GitHub token. Put a fine-grained PAT (this repo only, Actions: read) "
            f"in {ENV_FILE} as GITHUB_TOKEN. See README.md, 'Local database'."
        )
    return token


def github_repo() -> str:
    _load_env()
    return os.environ.get("TSM_GITHUB_REPO", DEFAULT_REPO)
