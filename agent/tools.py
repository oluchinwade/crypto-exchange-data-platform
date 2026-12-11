"""The agent's tools. Every one goes through the semantic layer."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from semantic.client import SemanticLayer, SemanticLayerError

from .guardrails import MAX_ROWS, QUERY_TIMEOUT_SECONDS

TOOLS = [
    {
        "name": "list_metrics",
        "description": "List every approved business metric with its definition.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_dimensions",
        "description": "List the dimensions you can group or filter the given metrics by. "
                       "Time is metric_time__day, metric_time__week, metric_time__month.",
        "input_schema": {
            "type": "object",
            "properties": {"metrics": {"type": "array", "items": {"type": "string"}}},
            "required": ["metrics"],
        },
    },
    {
        "name": "query_metrics",
        "description": (
            "Query metrics from the semantic layer. Dates are inclusive. Filters use "
            "MetricFlow syntax, for example \"{{ Dimension('customer__region') }} = 'UK'\" "
            "or \"{{ Dimension('trade__base_asset') }} = 'BTC'\"."),
        "input_schema": {
            "type": "object",
            "properties": {
                "metrics": {"type": "array", "items": {"type": "string"}},
                "group_by": {"type": "array", "items": {"type": "string"}},
                "where": {"type": "array", "items": {"type": "string"}},
                "order_by": {"type": "array", "items": {"type": "string"},
                             "description": "Prefix with - for descending."},
                "start_date": {"type": "string", "description": "YYYY-MM-DD"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD"},
                "limit": {"type": "integer"},
            },
            "required": ["metrics"],
        },
    },
    {
        "name": "submit_answer",
        "description": (
            "Finish by calling this exactly once. status is answered, needs_clarification "
            "or refused. values lists every number your answer states, with a label."),
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string",
                           "enum": ["answered", "needs_clarification", "refused"]},
                "answer": {"type": "string"},
                "assumptions": {"type": "array", "items": {"type": "string"}},
                "values": {
                    "type": "array",
                    "items": {"type": "object",
                              "properties": {"label": {"type": "string"},
                                             "value": {"type": "number"}},
                              "required": ["label", "value"]},
                },
            },
            "required": ["status", "answer"],
        },
    },
]


def _jsonable(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, date):
        return v.isoformat()
    return v


class ToolRunner:
    def __init__(self, semantic: SemanticLayer):
        self.semantic = semantic
        self.metrics_used: set[str] = set()
        self.sql: list[str] = []

    def run(self, name: str, args: dict) -> tuple[str, bool]:
        """Returns (content, is_error)."""
        try:
            if name == "list_metrics":
                return json.dumps([m.__dict__ for m in self.semantic.metrics()]), False
            if name == "list_dimensions":
                return json.dumps(self.semantic.dimensions(args["metrics"])), False
            if name == "query_metrics":
                return self._query(args), False
            return f"unknown tool {name}", True
        except (SemanticLayerError, KeyError, ValueError) as exc:
            return f"error: {exc}", True

    def _query(self, args: dict) -> str:
        metrics = args["metrics"]
        result = self.semantic.query(
            metrics, args.get("group_by"), args.get("where"), args.get("order_by"),
            limit=min(args.get("limit") or MAX_ROWS, MAX_ROWS),
            start=date.fromisoformat(args["start_date"]) if args.get("start_date") else None,
            end=date.fromisoformat(args["end_date"]) if args.get("end_date") else None,
            timeout=QUERY_TIMEOUT_SECONDS)
        self.metrics_used.update(metrics)
        self.sql.append(result.sql)
        rows = [{k: _jsonable(v) for k, v in r.items()} for r in result.records()]
        return json.dumps({"rows": rows, "truncated": result.truncated})
