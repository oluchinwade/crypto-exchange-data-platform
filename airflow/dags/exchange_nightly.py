"""Nightly pipeline for the exchange data platform.

    wait_for_extract -> load_raw -> schema_check -> dbt_build -> sla_check

* wait_for_extract: the extract is only complete when its control file exists.
* load_raw: idempotent, so a retry or a re-run never duplicates data.
* schema_check: Flyway history comparison; alerts on new migrations. A breaking change
  without an approved contract update is stopped earlier, by the loader's contract check.
* dbt_build: models, snapshots and tests in dependency order. Tier 1 test failures fail
  the task; Tier 2 tests only warn.
* sla_check: finance needs the data by 06:00 UTC. Airflow 3 removed task SLAs, so the
  SLA is an explicit final task that fails (and alerts) if the run finished late.

Trigger a specific night with the batch_id parameter (the demo has batch_001 and batch_002).
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from pathlib import Path

from _common import DBT, DEFAULT_ARGS, PLATFORM, PLATFORM_ENV, PYTHON
from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.sensors.python import PythonSensor
from airflow.sdk import DAG, Param, task

SLA_UTC = time(6, 0)


def _extract_ready(batch_id: str) -> bool:
    return Path(f"{PLATFORM}/data/seeds/oltp/{batch_id}/_batch.json").exists()


with DAG(
    dag_id="exchange_nightly",
    description="Load the nightly extract, check for schema changes, build and test.",
    schedule="15 1 * * *",  # the extract finishes around 01:12 UTC
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,  # nights must load in order
    dagrun_timeout=timedelta(hours=3),
    default_args=DEFAULT_ARGS,
    params={"batch_id": Param("batch_001", type="string", enum=["batch_001", "batch_002"])},
    tags=["exchange", "nightly"],
) as dag:
    wait_for_extract = PythonSensor(
        task_id="wait_for_extract",
        python_callable=_extract_ready,
        op_kwargs={"batch_id": "{{ params.batch_id }}"},
        poke_interval=300,
        timeout=60 * 60 * 2,
        mode="reschedule",  # frees the worker slot between checks
    )

    load_raw = BashOperator(
        task_id="load_raw",
        bash_command=f"cd {PLATFORM} && {PYTHON} -m loader --batch {{{{ params.batch_id }}}}",
        env=PLATFORM_ENV,
    )

    schema_check = BashOperator(
        task_id="schema_check",
        bash_command=f"cd {PLATFORM} && {PYTHON} -m schema_watch.flyway_check",
        env=PLATFORM_ENV,
    )

    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=f"cd {PLATFORM}/dbt && {DBT} build",
        env=PLATFORM_ENV,
        execution_timeout=timedelta(hours=1),
    )

    @task(retries=0)
    def sla_check(data_interval_end=None) -> None:
        deadline = datetime.combine(data_interval_end.date(), SLA_UTC,
                                    tzinfo=data_interval_end.tzinfo)
        now = datetime.now(tz=data_interval_end.tzinfo)
        if now > deadline:
            raise RuntimeError(f"SLA missed: data ready at {now:%H:%M} UTC, due {SLA_UTC} UTC")

    wait_for_extract >> load_raw >> schema_check >> dbt_build >> sla_check()
