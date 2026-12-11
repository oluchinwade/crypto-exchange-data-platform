"""Write each dbt model's YAML from the data dictionary and the model specs.

    uv run python scripts/build_dbt_properties.py          # write the YAML files
    uv run python scripts/build_dbt_properties.py --check  # CI: fail if they are stale

Inputs:
  governance/column_registry.yml  one definition and PII class per column name
  governance/model_specs.yml      description, owner, tier, materialisation reason, tests
  the built warehouse             actual column names and types of every model

Why generate: a column means the same thing in every model, every column gets a PII
class, and a model with an unclassified column fails CI instead of slipping through.
Tier 3 models get an enforced contract (names and types) taken from what was built.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import duckdb
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from common.settings import DBT_DIR, warehouse_path  # noqa: E402

GOV = ROOT / "governance"
SKIP = {"metricflow_time_spine"}  # defined with its time spine config in _semantic_models.yml
TIER_CONFIG = {
    1: {"severity": "error", "store_failures": True, "tags": ["tier1"]},
    2: {"severity": "warn", "tags": ["tier2"]},
}
INCREMENTAL_WINDOW = "source_lsn > {{ var('test_since_lsn', 0) }}"


class Dumper(yaml.SafeDumper):
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def model_files() -> dict[str, Path]:
    return {p.stem: p for p in (DBT_DIR / "models").rglob("*.sql")}


def materialisation(path: Path) -> str:
    text = path.read_text().replace('"', "'")
    for m in ("ephemeral", "incremental", "view", "table"):
        if f"materialized='{m}'" in text:
            return m
    folder = path.relative_to(DBT_DIR / "models").parts[0]
    return {"staging": "view", "intermediate": "ephemeral", "restricted": "view",
            "marts": "table", "ml": "table", "semantic": "table"}[folder]


def warehouse_columns() -> dict[str, list[tuple[str, str]]]:
    """Column names and types of every model, from its compiled SQL (dbt compile), so a
    changed model can be described before it is built. Falls back to the built relation."""
    manifest = json.loads((DBT_DIR / "target" / "manifest.json").read_text())
    con = duckdb.connect(str(warehouse_path()), read_only=True)
    con.execute("set TimeZone = 'UTC'")
    out: dict[str, list] = {}
    for node in manifest["nodes"].values():
        if node["resource_type"] != "model" or node["config"]["materialized"] == "ephemeral":
            continue
        sql = node.get("compiled_code")
        try:
            if not sql:
                raise duckdb.Error("not compiled")
            rows = con.execute(f"describe ({sql})").fetchall()
            out[node["name"]] = [(r[0], r[1]) for r in rows]
        except duckdb.Error:
            rows = con.execute(
                "select column_name, data_type from information_schema.columns "
                "where table_name = ? order by ordinal_position", [node["name"]]).fetchall()
            out[node["name"]] = rows
    return out


def test_entry(test, tier: int, incremental: bool):
    """incremental: the model is incremental and has a source_lsn column."""
    name, args = (test, {}) if isinstance(test, str) else next(iter(test.items()))
    entry: dict = {}
    if args:
        entry["arguments"] = args
    config = dict(TIER_CONFIG.get(tier, {}))
    if incremental and name in ("not_null", "accepted_values"):
        config["where"] = INCREMENTAL_WINDOW
    if config:
        entry["config"] = config
    return {name: entry} if entry else name


def build() -> dict[Path, str]:
    registry = yaml.safe_load((GOV / "column_registry.yml").read_text())
    specs = yaml.safe_load((GOV / "model_specs.yml").read_text())
    files = model_files()
    columns = warehouse_columns()
    missing_specs = sorted(set(files) - set(specs) - SKIP)
    if missing_specs:
        raise SystemExit(f"models without a spec in governance/model_specs.yml: {missing_specs}")

    by_folder: dict[Path, list] = defaultdict(list)
    unclassified: dict[str, list[str]] = {}
    for name in sorted(specs):
        if name in SKIP or name not in files:
            continue
        spec = specs[name]
        path = files[name]
        mat = materialisation(path)
        tier = spec["tier"]
        meta = {k: spec[k] for k in ("owner", "materialisation_reason", "deletes", "full_refresh")
                if k in spec}
        meta["tier"] = tier
        config: dict = {"tags": [f"tier{tier}"], "meta": meta}
        enforce = tier == 3 and mat != "ephemeral"
        if enforce:
            config["contract"] = {"enforced": True}
        model: dict = {"name": name, "description": spec["description"], "config": config}
        if spec.get("tests"):
            model["data_tests"] = [test_entry(t, tier, False) for t in spec["tests"]]
        col_tests = spec.get("columns", {})
        windowed = mat == "incremental" and any(
            c == "source_lsn" for c, _ in columns.get(name, []))
        cols_out = []
        for col, dtype in columns.get(name, []):
            info = registry.get(col)
            if info is None:
                unclassified.setdefault(name, []).append(col)
                continue
            c: dict = {"name": col}
            if enforce:
                c["data_type"] = dtype.lower()
            c["description"] = info["description"]
            c["config"] = {"meta": {"pii": info["pii"], "sensitivity": info["sensitivity"]}}
            if col in col_tests:
                c["data_tests"] = [test_entry(t, tier, windowed) for t in col_tests[col]]
            cols_out.append(c)
        if mat != "ephemeral" and not columns.get(name):
            raise SystemExit(f"{name} is not in the warehouse: run dbt build first")
        if cols_out:
            model["columns"] = cols_out
        by_folder[path.parent].append(model)

    if unclassified:
        lines = [f"  {m}: {', '.join(cols)}" for m, cols in unclassified.items()]
        raise SystemExit("columns missing from governance/column_registry.yml:\n"
                         + "\n".join(lines))

    header = ("# Generated by scripts/build_dbt_properties.py from governance/. Do not edit by "
              "hand.\n")
    out = {}
    for folder, models in by_folder.items():
        name = "_" + "_".join(folder.relative_to(DBT_DIR / "models").parts) + "__models.yml"
        body = yaml.dump({"version": 2, "models": models}, Dumper=Dumper, sort_keys=False,
                         allow_unicode=True, width=100)
        out[folder / name] = header + body
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    files = build()
    stale = [f for f, text in files.items() if not f.exists() or f.read_text() != text]
    if args.check:
        if stale:
            raise SystemExit("stale model YAML, run scripts/build_dbt_properties.py: "
                             + ", ".join(str(f.relative_to(ROOT)) for f in stale))
        print("Model YAML is up to date and every column is classified.")
        return
    for f, text in files.items():
        f.write_text(text)
    print(f"Wrote {len(files)} property files ({len(stale)} changed).")


if __name__ == "__main__":
    main()
