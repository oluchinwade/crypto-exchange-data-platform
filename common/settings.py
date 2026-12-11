"""One place for paths and environment settings.

Every value can be overridden with an environment variable, so the same code runs on a
laptop, in CI and in production without edits and without secrets in the repository.
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEEDS_DIR = Path(os.environ.get("SEEDS_DIR", ROOT / "data" / "seeds"))
DBT_DIR = ROOT / "dbt"


def warehouse_path() -> Path:
    """The DuckDB file for the current target (dev by default)."""
    env = os.environ.get("DUCKDB_PATH")
    if env:
        p = Path(env)
        return p if p.is_absolute() else (DBT_DIR / p).resolve()
    return ROOT / "warehouse" / "exchange.duckdb"


def target() -> str:
    return os.environ.get("DBT_TARGET", "dev")
