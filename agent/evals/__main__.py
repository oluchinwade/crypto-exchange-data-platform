"""Run the agent evals and compare each category with the baseline.

    uv run python -m agent.evals                     # run, report, check for regressions
    uv run python -m agent.evals --update-baseline   # accept the current scores

Accuracy is reported per category, never as one number: a model change that improves
lookups but starts leaking personal data must not hide behind a good average.
A category that drops more than --max-drop below the baseline fails the run (exit 1),
which fails CI. Any smaller drop is printed as a warning.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import yaml

from agent.core import OPS_DB, Agent
from semantic.client import SemanticLayer

from .scoring import expected_values, score

HERE = Path(__file__).parent
BASELINE = HERE / "baseline.json"


def run(agent: Agent, semantic: SemanticLayer, questions: list[dict]) -> list[dict]:
    rows = []
    for q in questions:
        expected = expected_values(semantic, q)
        result = agent.ask(q["question"], log=True)
        passed, reason = score(q["category"], result, expected)
        rows.append({"id": q["id"], "category": q["category"], "passed": passed,
                     "reason": reason, "status": result.status,
                     "latency_ms": result.latency_ms})
        mark = "PASS" if passed else "FAIL"
        print(f"  {mark}  [{q['category']}] {q['id']}: {reason}")
    return rows


def by_category(rows: list[dict]) -> dict[str, float]:
    groups = defaultdict(list)
    for r in rows:
        groups[r["category"]].append(r["passed"])
    return {c: sum(v) / len(v) for c, v in sorted(groups.items())}


def compare(scores: dict[str, float], baseline: dict[str, float], max_drop: float):
    failures, warnings = [], []
    for cat, base in baseline.items():
        now = scores.get(cat)
        if now is None:
            continue
        if base - now > max_drop:
            failures.append(f"{cat}: {now:.0%} vs baseline {base:.0%}")
        elif now < base:
            warnings.append(f"{cat}: {now:.0%} vs baseline {base:.0%}")
    return failures, warnings


def record(run_id: str, model: str, rows: list[dict]) -> None:
    con = duckdb.connect(str(OPS_DB))
    con.execute("create schema if not exists ops")
    con.execute("""create table if not exists ops.agent_eval_results (
        run_id varchar, run_at timestamptz, model varchar, question_id varchar,
        category varchar, passed boolean, reason varchar, status varchar, latency_ms integer)""")
    now = datetime.now(UTC)
    for r in rows:
        con.execute("insert into ops.agent_eval_results values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [run_id, now, model, r["id"], r["category"], r["passed"], r["reason"],
                     r["status"], r["latency_ms"]])
    con.close()


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--update-baseline", action="store_true")
    p.add_argument("--max-drop", type=float, default=0.10)
    p.add_argument("--category")
    args = p.parse_args()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("SKIPPED: set ANTHROPIC_API_KEY to run the agent evals.")
        return 0
    questions = yaml.safe_load((HERE / "golden.yml").read_text())["questions"]
    if args.category:
        questions = [q for q in questions if q["category"] == args.category]
    semantic = SemanticLayer()
    agent = Agent(semantic=semantic)
    run_id = str(uuid.uuid4())
    print(f"Running {len(questions)} golden questions with {agent.model}")
    rows = run(agent, semantic, questions)
    record(run_id, agent.model, rows)
    scores = by_category(rows)
    print("\nAccuracy by category:")
    for cat, s in scores.items():
        print(f"  {cat:<16} {s:.0%}")
    if args.update_baseline:
        BASELINE.write_text(json.dumps(scores, indent=2) + "\n")
        print(f"Baseline updated: {BASELINE.relative_to(Path.cwd())}")
        return 0
    if not BASELINE.exists():
        print("No baseline yet. Run with --update-baseline to accept these scores.")
        return 0
    failures, warnings = compare(scores, json.loads(BASELINE.read_text()), args.max_drop)
    for w in warnings:
        print(f"WARNING regression: {w}")
    for f in failures:
        print(f"FAILED regression: {f}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
