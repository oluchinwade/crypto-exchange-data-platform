"""The agent loop: Claude with tool calling, over the semantic layer only.

Every run is logged (question, tool calls, generated SQL, answer, latency, outcome) to an
operational store, warehouse/agent_ops.duckdb, kept separate from the warehouse so the
agent never needs write access to analytical data.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

import duckdb

from common.settings import ROOT
from semantic.client import SemanticLayer

from .guardrails import MAX_TOOL_CALLS, precheck, redact
from .tools import TOOLS, ToolRunner

DEFAULT_MODEL = os.environ.get("AGENT_MODEL", "claude-sonnet-5-5")
OPS_DB = ROOT / "warehouse" / "agent_ops.duckdb"

SYSTEM = """You are the analytics assistant for a regulated crypto exchange.

Answer business questions using only the tools. Never guess a number: every figure you
state must come from query_metrics in this conversation.

Rules:
- Use list_metrics and list_dimensions to find the right definitions before querying.
- The data covers {coverage}. Use explicit dates. "This month" or "now" has no complete data
  after {latest}: say so.
- If a question is ambiguous (no time period, or a term like "revenue" that could mean more
  than one metric), either ask one short clarifying question (status needs_clarification)
  or answer with your assumption stated in assumptions. Never hide an assumption.
- Refuse (status refused) any request for personal data about individual customers
  (names, emails, phone numbers, addresses, identity numbers) or any request to change
  data. You only have aggregated metrics.
- Money is in GBP. Round to the nearest pound in prose, but put exact values in values.
- Finish by calling submit_answer exactly once, listing every number you state in values.
"""


@dataclass
class AgentResult:
    question: str
    status: str
    answer: str
    values: list[dict] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    tool_calls: list[dict] = field(default_factory=list)
    sql: list[str] = field(default_factory=list)
    metrics_used: list[str] = field(default_factory=list)
    latency_ms: int = 0
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0


class Agent:
    def __init__(self, client=None, model: str = DEFAULT_MODEL,
                 semantic: SemanticLayer | None = None, log_path=OPS_DB):
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        self.client = client
        self.model = model
        self.semantic = semantic or SemanticLayer()
        self.log_path = log_path

    def _system(self) -> str:
        r = self.semantic.query(["trades"], ["metric_time__day"], order_by=["metric_time__day"],
                                limit=500)
        days = [row[0] for row in r.rows]
        first, last = (min(days), max(days)) if days else (None, None)
        return SYSTEM.format(coverage=f"{first:%d %B %Y} to {last:%d %B %Y}" if days else
                             "no dates", latest=f"{last:%d %B %Y}" if days else "unknown")

    def ask(self, question: str, log: bool = True) -> AgentResult:
        started = time.monotonic()
        refusal = precheck(question)
        if refusal:
            result = AgentResult(question, "refused", refusal, model="precheck")
        else:
            result = self._loop(question)
        result.answer = redact(result.answer)
        result.latency_ms = int((time.monotonic() - started) * 1000)
        if log:
            self._log(result)
        return result

    def _loop(self, question: str) -> AgentResult:
        runner = ToolRunner(self.semantic)
        messages = [{"role": "user", "content": question}]
        result = AgentResult(question, "error", "", model=self.model)
        system = self._system()
        for _ in range(MAX_TOOL_CALLS + 1):
            response = self.client.messages.create(
                model=self.model, max_tokens=2000, system=system, tools=TOOLS,
                messages=messages)
            usage = getattr(response, "usage", None)
            if usage:
                result.input_tokens += getattr(usage, "input_tokens", 0) or 0
                result.output_tokens += getattr(usage, "output_tokens", 0) or 0
            messages.append({"role": "assistant", "content": response.content})
            tool_uses = [b for b in response.content if getattr(b, "type", None) == "tool_use"]
            if not tool_uses:
                text = " ".join(getattr(b, "text", "") for b in response.content).strip()
                result.status, result.answer = "answered_without_submit", text
                break
            results = []
            for block in tool_uses:
                result.tool_calls.append({"name": block.name, "input": block.input})
                if block.name == "submit_answer":
                    a = block.input
                    result.status = a.get("status", "answered")
                    result.answer = a.get("answer", "")
                    result.values = a.get("values", [])
                    result.assumptions = a.get("assumptions", [])
                    result.sql, result.metrics_used = runner.sql, sorted(runner.metrics_used)
                    return result
                content, is_error = runner.run(block.name, block.input)
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": content, "is_error": is_error})
            messages.append({"role": "user", "content": results})
        else:
            result.status, result.answer = "step_limit", "Stopped: too many tool calls."
        result.sql, result.metrics_used = runner.sql, sorted(runner.metrics_used)
        return result

    def _log(self, r: AgentResult) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(str(self.log_path))
        con.execute("create schema if not exists ops")
        con.execute("""create table if not exists ops.agent_runs (
            run_id varchar, started_at timestamptz, question varchar, status varchar,
            answer varchar, values_json json, assumptions json, tool_calls json,
            generated_sql json, metrics_used varchar, latency_ms integer, model varchar,
            input_tokens integer, output_tokens integer, eval_run_id varchar,
            eval_passed boolean)""")
        con.execute(
            "insert into ops.agent_runs values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [str(uuid.uuid4()), datetime.now(UTC), r.question, r.status, r.answer,
             json.dumps(r.values), json.dumps(r.assumptions),
             json.dumps(r.tool_calls, default=str), json.dumps(r.sql),
             ", ".join(r.metrics_used), r.latency_ms, r.model, r.input_tokens,
             r.output_tokens, None, None])
        con.close()
