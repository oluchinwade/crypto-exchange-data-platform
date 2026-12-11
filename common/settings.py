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
    """The DuckDB file for the current target (dev by default).

    Matches the Makefile and dbt/profiles.yml: dev is exchange.duckdb, any other target
    is <target>.duckdb, so code run outside make (pytest in CI) finds the built file.
    """
    env = os.environ.get("DUCKDB_PATH")
    if env:
        p = Path(env)
        return p if p.is_absolute() else (DBT_DIR / p).resolve()
    t = target()
    name = "exchange" if t == "dev" else t
    return ROOT / "warehouse" / f"{name}.duckdb"


def target() -> str:
    return os.environ.get("DBT_TARGET") or "dev"
