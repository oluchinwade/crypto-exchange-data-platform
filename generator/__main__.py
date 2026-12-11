"""Generate the seed files.

    uv run python -m generator --scale small
    uv run python -m generator --customers 1200 --seed 7 --out /tmp/seeds

Same seed and size always give byte-identical files.
"""

import argparse
import shutil
import time
from pathlib import Path

from . import config as c
from .extract import Extractor
from .formats import write_json
from .simulate import Change, Entity, World
from .sources import Sources

ROOT = Path(__file__).resolve().parent.parent


def resolve_key(key):
    if isinstance(key, Entity):
        return key.id
    if isinstance(key, Change):
        return {"table": key.entity.table, "_lsn": key.lsn}
    return key


def generate(customers: int, seed: int, out: Path, migrations: Path, scale: str) -> dict:
    if out.exists():
        shutil.rmtree(out)
    world = World(seed, customers).run()
    extractor = Extractor(world, out, migrations)
    extractor.run()
    sources = Sources(world, out)
    sources.run()

    for b in c.BATCHES:
        write_json(out / "oltp" / b["batch_id"] / "_batch.json", {
            "batch_id": b["batch_id"],
            "source_system": "exchange_prod_postgres",
            "window_start": b["start"].isoformat(),
            "extracted_through": b["cutoff"].isoformat(),
            "extract_completed_at": (b["cutoff"].replace(hour=1, minute=12)).isoformat(),
            "files": extractor.files[b["batch_id"]],
        })

    problems = []
    for item in sorted(world.problems.items.values(), key=lambda x: (x["id"], x["source"])):
        keys = [resolve_key(k) for k in item["keys"]]
        problems.append({**item, "count": len(keys), "keys": keys})
    manifest = {
        "generator": {"version": c.GENERATOR_VERSION, "seed": seed, "scale": scale,
                      "customers": customers, "window_start": c.WINDOW_START.isoformat(),
                      "window_end": c.CUTOFF_2.isoformat()},
        "batches": [b["batch_id"] for b in c.BATCHES],
        "other_files": sources.files,
        "problems": problems,
    }
    write_json(out / "_manifest.json", manifest)
    return manifest


def main() -> None:
    p = argparse.ArgumentParser(description="Generate seed files for the exchange platform.")
    p.add_argument("--scale", choices=list(c.SCALES), default="small")
    p.add_argument("--customers", type=int, help="override the number of customers")
    p.add_argument("--seed", type=int, default=c.DEFAULT_SEED)
    p.add_argument("--out", type=Path, default=ROOT / "data" / "seeds")
    p.add_argument("--migrations", type=Path, default=ROOT / "source_db" / "migrations")
    args = p.parse_args()
    customers = args.customers or c.SCALES[args.scale]
    started = time.monotonic()
    manifest = generate(customers, args.seed, args.out, args.migrations, args.scale)
    secs = time.monotonic() - started
    print(f"Generated seeds for {customers:,} customers (seed {args.seed}) in {secs:.1f}s")
    print(f"Output: {args.out}")
    print(f"Deliberate problems recorded: {len(manifest['problems'])} types, "
          f"{sum(p['count'] for p in manifest['problems']):,} keys in _manifest.json")


if __name__ == "__main__":
    main()
