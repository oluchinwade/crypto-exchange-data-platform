"""Shared settings for the exchange DAGs."""

from __future__ import annotations

import json
import logging
import os
import urllib.request
from datetime import timedelta

PLATFORM = "/usr/local/airflow/include/platform"
PYTHON = "/usr/local/airflow/platform_venv/bin/python"
DBT = "/usr/local/airflow/platform_venv/bin/dbt"

# Environment for every platform command. Secrets (Slack, PII salt, API keys) come from
# Airflow connections or the deployment's environment, never from code.
PLATFORM_ENV = {
    "DBT_TARGET": os.environ.get("DBT_TARGET", "prod"),
    "DUCKDB_PATH": f"{PLATFORM}/warehouse/prod.duckdb",
    "SEEDS_DIR": f"{PLATFORM}/data/seeds",
    "DBT_PROFILES_DIR": f"{PLATFORM}/dbt",
    "PYTHONPATH": PLATFORM,
    "PATH": "/usr/local/airflow/platform_venv/bin:/usr/bin:/bin",
}
for passthrough in ("SLACK_WEBHOOK_URL", "PII_HASH_SALT", "ANTHROPIC_API_KEY"):
    if os.environ.get(passthrough):
        PLATFORM_ENV[passthrough] = os.environ[passthrough]

log = logging.getLogger(__name__)


def alert(context) -> None:
    """on_failure_callback: post to Slack if configured, always log."""
    ti = context["task_instance"]
    text = (f":red_circle: {ti.dag_id}.{ti.task_id} failed (try {ti.try_number}) "
            f"for run {context['run_id']}. Log: {ti.log_url}")
    log.error(text)
    url = os.environ.get("SLACK_WEBHOOK_URL")
    if url:
        req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)  # noqa: S310


DEFAULT_ARGS = {
    "owner": "data-platform",
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=30),
    "execution_timeout": timedelta(minutes=45),
    "on_failure_callback": alert,
}
