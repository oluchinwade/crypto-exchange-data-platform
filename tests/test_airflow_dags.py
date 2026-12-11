"""The DAGs import without errors and have the expected shape. Runs only where Airflow is
installed (the airflow-dags CI job), so the main environment stays free of Airflow."""

from pathlib import Path

import pytest

pytest.importorskip("airflow.models")

from airflow.models.dagbag import DagBag  # noqa: E402

DAGS = Path(__file__).resolve().parent.parent / "airflow" / "dags"


@pytest.fixture(scope="module")
def dagbag():
    return DagBag(dag_folder=str(DAGS), include_examples=False)


def test_no_import_errors(dagbag):
    assert dagbag.import_errors == {}


def test_nightly_dag_order_and_safety(dagbag):
    dag = dagbag.dags["exchange_nightly"]
    order = ["wait_for_extract", "load_raw", "schema_check", "dbt_build", "sla_check"]
    for upstream, downstream in zip(order, order[1:], strict=False):
        assert downstream in dag.get_task(upstream).downstream_task_ids
    assert dag.max_active_runs == 1, "nights must load in order"
    assert dag.get_task("load_raw").retries >= 1
    assert dag.get_task("load_raw").on_failure_callback


def test_backfill_dag_is_manual_and_parameterised(dagbag):
    dag = dagbag.dags["exchange_backfill"]
    assert dag.timetable.summary in ("None", None) or dag.schedule is None
    assert {"batch_ids", "full_refresh", "select"} <= set(dag.params.keys())
