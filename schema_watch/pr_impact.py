"""PR path, for teams without Flyway history: report the impact of migration files changed
in a pull request.

The GitHub Action (.github/workflows/schema-change.yml) runs this on any pull request that
touches source_db/migrations/, and posts the output as a PR comment, so the people changing
the application database see which reports they are about to break before they merge.

    uv run python -m schema_watch.pr_impact --base origin/main
    uv run python -m schema_watch.pr_impact --files source_db/migrations/V12__x.sql
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from common.settings import ROOT

from .migrations import downstream, load_manifest, parse


def changed_files(base: str) -> list[Path]:
    out = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=AM", f"{base}...HEAD", "--",
         "source_db/migrations/"], capture_output=True, text=True, check=True, cwd=ROOT)
    return [ROOT / f for f in out.stdout.split() if f.endswith(".sql")]


def report(files: list[Path], manifest: dict) -> tuple[str, bool]:
    if not files:
        return "No migration changes in this pull request.", False
    any_breaking = False
    lines = ["## Source schema change impact", ""]
    for path in files:
        changes = parse(path.read_text())
        lines.append(f"### `{path.name}`")
        if not changes:
            lines.append("No table or column changes recognised. Review manually.")
            continue
        lines.append("| Change | Breaking | dbt source | Downstream models | Tests | Exposures |")
        lines.append("|---|---|---|---|---|---|")
        for c in changes:
            d = downstream(manifest, c.table)
            any_breaking |= c.breaking
            models = ", ".join(f"`{m}`" for m in d["models"][:10])
            if len(d["models"]) > 10:
                models += f" and {len(d['models']) - 10} more"
            lines.append(
                f"| {c.table}: {c.detail} | {'**yes**' if c.breaking else 'no'} | "
                f"{', '.join(d['sources']) or 'not ingested'} | {models or 'none'} | "
                f"{d['tests']} | {', '.join(d['exposures']) or 'none'} |")
        lines.append("")
    if any_breaking:
        lines.append("**Breaking change.** Agree the change with the data team and update "
                     "`loader/contracts.yml` (approved renames or contract) in the same release.")
    return "\n".join(lines), any_breaking


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="origin/main")
    p.add_argument("--files", nargs="*")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    files = [Path(f).resolve() for f in args.files] if args.files else changed_files(args.base)
    text, _breaking = report(files, load_manifest())
    if args.out:
        args.out.write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
