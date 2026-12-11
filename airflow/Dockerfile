# Astro Runtime 3.1 (Airflow 3.1). A minor tag without a patch pulls the latest patch;
# pin a full tag such as 3.1-5 for production deployments.
FROM astrocrpublic.azurecr.io/runtime:3.1

# dbt and the platform code run in their own virtual environment, so their dependencies
# can never conflict with Airflow's.
COPY include/platform/requirements-platform.txt /tmp/requirements-platform.txt
RUN python -m venv /usr/local/airflow/platform_venv \
    && /usr/local/airflow/platform_venv/bin/pip install --no-cache-dir -r /tmp/requirements-platform.txt
