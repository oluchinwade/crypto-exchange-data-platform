"""Data access for the dashboard. Metrics come only from the semantic layer; operational
tables (load log, test results, agent runs) are read directly."""

from __future__ import annotations

import json
from datetime import date

import duckdb
import pandas as pd
import streamlit as st

from common.settings import DBT_DIR, ROOT, warehouse_path
from semantic.client import SemanticLayer


@st.cache_resource
def semantic_layer() -> SemanticLayer:
    return SemanticLayer()


@st.cache_data(ttl=300)
def metric_frame(metrics: tuple[str, ...], group_by: tuple[str, ...] = (),
                 start: date | None = None, end: date | None = None,
                 where: tuple[str, ...] = ()) -> pd.DataFrame:
    result = semantic_layer().query(list(metrics), list(group_by), list(where),
                                    order_by=list(group_by), start=start, end=end)
    df = pd.DataFrame(result.rows, columns=result.columns)
    for col in metrics:
        if col in df:
            df[col] = pd.to_numeric(df[col])
    return df


@st.cache_data(ttl=300)
def sql(query: str) -> pd.DataFrame:
    con = duckdb.connect(str(warehouse_path()), read_only=True)
    try:
        return con.execute(query).df()
    except duckdb.CatalogException:
        return pd.DataFrame()
    finally:
        con.close()


@st.cache_data(ttl=60)
def ops_sql(query: str) -> pd.DataFrame:
    """Agent run logs live in their own store, so the agent never writes to the warehouse."""
    path = ROOT / "warehouse" / "agent_ops.duckdb"
    if not path.exists():
        return pd.DataFrame()
    con = duckdb.connect(str(path), read_only=True)
    try:
        return con.execute(query).df()
    except duckdb.CatalogException:
        return pd.DataFrame()
    finally:
        con.close()


@st.cache_data(ttl=300)
def run_results() -> pd.DataFrame:
    path = DBT_DIR / "target" / "run_results.json"
    manifest_path = DBT_DIR / "target" / "manifest.json"
    if not path.exists() or not manifest_path.exists():
        return pd.DataFrame()
    results = json.loads(path.read_text())["results"]
    nodes = json.loads(manifest_path.read_text())["nodes"]
    rows = []
    for r in results:
        node = nodes.get(r["unique_id"], {})
        if node.get("resource_type") != "test":
            continue
        tags = node.get("tags", [])
        tier = next((t for t in tags if t.startswith("tier")), "untiered")
        rows.append({"test": node.get("name"), "tier": tier, "status": r["status"],
                     "failures": r.get("failures") or 0,
                     "execution_seconds": round(r.get("execution_time", 0), 2)})
    return pd.DataFrame(rows)
