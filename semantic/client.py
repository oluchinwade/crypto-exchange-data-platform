"""Query metrics from the dbt semantic layer.

MetricFlow turns a metric request (metrics, group-bys, filters) into SQL from the
definitions in dbt/models/semantic/_semantic_models.yml. This client asks MetricFlow for
that SQL and runs it on a read-only warehouse connection with a row limit and a timeout.

Everything that reads metrics (dashboard, notebook, agent) goes through here, so a metric
can only ever mean what its definition says.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date, datetime
from functools import cached_property
from pathlib import Path

import duckdb
from dbt_metricflow.cli.dbt_connectors.dbt_config_accessor import dbtArtifacts
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlEngine
from metricflow.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from common.settings import DBT_DIR, warehouse_path

MAX_ROWS = 500
TIMEOUT_SECONDS = 20


class SemanticLayerError(RuntimeError):
    pass


class _ExplainOnlySqlClient:
    """MetricFlow needs a SQL client to know the dialect. This one only renders SQL;
    execution happens on our own read-only connection."""

    sql_engine_type = SqlEngine.DUCKDB
    sql_plan_renderer = DuckDbSqlPlanRenderer()

    def query(self, *args, **kwargs):
        raise SemanticLayerError("explain-only client")

    execute = dry_run = query

    def close(self) -> None:
        pass

    def render_bind_parameter_key(self, key: str) -> str:
        return "$" + key


@dataclass
class MetricResult:
    columns: list[str]
    rows: list[tuple]
    sql: str
    truncated: bool

    def records(self) -> list[dict]:
        return [dict(zip(self.columns, r, strict=True)) for r in self.rows]


@dataclass
class MetricInfo:
    name: str
    label: str
    description: str


class SemanticLayer:
    def __init__(self, dbt_dir: Path = DBT_DIR, database: Path | None = None):
        self.dbt_dir = dbt_dir
        self.database = database or warehouse_path()

    @cached_property
    def _engine(self) -> MetricFlowEngine:
        manifest = dbtArtifacts.build_semantic_manifest_from_dbt_project_root(self.dbt_dir)
        return MetricFlowEngine(SemanticManifestLookup(manifest), _ExplainOnlySqlClient())

    # ------------------------------------------------------------- catalogue
    def metrics(self) -> list[MetricInfo]:
        return [MetricInfo(m.name, m.label or m.name, m.description or "")
                for m in sorted(self._engine.list_metrics(), key=lambda m: m.name)]

    def metric_names(self) -> set[str]:
        return {m.name for m in self.metrics()}

    def dimensions(self, metric_names: list[str]) -> list[str]:
        dims = self._engine.simple_dimensions_for_metrics(metric_names)
        return sorted({d.dunder_name for d in dims})

    # ----------------------------------------------------------------- query
    def compile(self, metrics: list[str], group_by: list[str] | None = None,
                where: list[str] | None = None, order_by: list[str] | None = None,
                limit: int | None = None, start: date | None = None,
                end: date | None = None) -> str:
        unknown = set(metrics) - self.metric_names()
        if unknown:
            raise SemanticLayerError(f"unknown metrics: {sorted(unknown)}")
        request = MetricFlowQueryRequest.create(
            metric_names=metrics,
            group_by_names=group_by or [],
            where_constraints=where or [],
            order_by_names=order_by or [],
            limit=min(limit or MAX_ROWS, MAX_ROWS) + 1,
            time_constraint_start=_as_datetime(start),
            time_constraint_end=_as_datetime(end),
        )
        try:
            return self._engine.explain(request).sql_statement.sql
        except Exception as exc:  # MetricFlow raises many error types
            raise SemanticLayerError(str(exc).splitlines()[0]) from exc

    def query(self, metrics: list[str], group_by: list[str] | None = None,
              where: list[str] | None = None, order_by: list[str] | None = None,
              limit: int | None = None, start: date | None = None,
              end: date | None = None, timeout: float = TIMEOUT_SECONDS) -> MetricResult:
        sql = self.compile(metrics, group_by, where, order_by, limit, start, end)
        cap = min(limit or MAX_ROWS, MAX_ROWS)
        con = duckdb.connect(str(self.database), read_only=True)
        timer = threading.Timer(timeout, con.interrupt)
        timer.start()
        try:
            con.execute("set TimeZone = 'UTC'")
            cur = con.execute(sql)
            columns = [d[0] for d in cur.description]
            rows = cur.fetchmany(cap + 1)
        except duckdb.InterruptException as exc:
            raise SemanticLayerError(f"query timed out after {timeout}s") from exc
        finally:
            timer.cancel()
            con.close()
        return MetricResult(columns, rows[:cap], sql, truncated=len(rows) > cap)


def _as_datetime(d: date | None) -> datetime | None:
    if d is None:
        return None
    return d if isinstance(d, datetime) else datetime(d.year, d.month, d.day)
