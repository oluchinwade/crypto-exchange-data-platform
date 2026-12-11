"""Backfill: reload a range of nightly extracts in order, then rebuild.

Parameters:
* batch_ids: the extracts to load, in order. Loads are idempotent, so including a night
  that is already loaded is safe: it is skipped.
* full_refresh: rebuild incremental models from scratch (after a logic change).
* select: limit the rebuild to part of the graph, for example "fct_trade_legs+".
"""

from __future__ import annotations

from datetime import datetime, timedelta

from _common import DBT, DEFAULT_ARGS, PLATFORM, PLATFORM_ENV, PYTHON
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Param

with DAG(
    dag_id="exchange_backfill",
    description="Reload nightly extracts in order and rebuild, optionally from scratch.",
    schedule=None,
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    params={
        "batch_ids": Param(["batch_001", "batch_002"], type="array"),
        "full_refresh": Param(False, type="boolean"),
        "select": Param("", type="string"),
    },
    tags=["exchange", "backfill"],
) as dag:
    load_in_order = BashOperator(
        task_id="load_in_order",
        bash_command=(
            f"cd {PLATFORM} && "
            "for b in {{ params.batch_ids | join(' ') }}; do "
            f"{PYTHON} -m loader --batch $b || exit 1; done"),
        env=PLATFORM_ENV,
        execution_timeout=timedelta(hours=2),
    )

    rebuild = BashOperator(
        task_id="rebuild",
        bash_command=(
            f"cd {PLATFORM}/dbt && {DBT} build"
            "{% if params.full_refresh %} --full-refresh{% endif %}"
            "{% if params.select %} --select {{ params.select }}{% endif %}"),
        env=PLATFORM_ENV,
        execution_timeout=timedelta(hours=3),
    )

    load_in_order >> rebuild
