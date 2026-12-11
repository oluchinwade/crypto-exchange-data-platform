"""Load one night's files into the raw layer.

    uv run python -m loader --batch batch_001
    uv run python -m loader --all
"""

import argparse
import sys

import duckdb

from common.settings import SEEDS_DIR, warehouse_path

from .load import Loader, LoadError

BATCHES = ["batch_001", "batch_002"]


def main() -> int:
    p = argparse.ArgumentParser(description="Load seed files into the raw layer.")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--batch", choices=BATCHES)
    group.add_argument("--all", action="store_true", help="load every night in order")
    args = p.parse_args()

    path = warehouse_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    loader = Loader(con, SEEDS_DIR)
    for batch in BATCHES if args.all else [args.batch]:
        try:
            s = loader.load_night(batch)
        except LoadError as exc:
            print(f"LOAD FAILED: {exc}", file=sys.stderr)
            return 1
        print(f"{batch}: loaded {len(s.loaded)} files ({s.rows():,} rows), "
              f"reloaded {len(s.reloaded)}, skipped {len(s.skipped)} already loaded")
        for _b, table, col, kind, detail in s.schema_changes:
            print(f"  schema change in {table}: {kind} {col} ({detail})")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
