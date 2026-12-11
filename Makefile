# One command runs the whole platform on DuckDB with no accounts: `make demo`.
#
# The demo plays two real nights: load the first nightly extract and build, then load the
# second (late updates, deletes, schema changes) and build again incrementally.

SCALE ?= small
SEED ?= 20261211
TARGET ?= dev
export DBT_TARGET := $(TARGET)
export DUCKDB_PATH := $(CURDIR)/warehouse/$(if $(filter dev,$(TARGET)),exchange,$(TARGET)).duckdb
DBT = cd dbt && DBT_PROFILES_DIR=. uv run dbt

.DEFAULT_GOAL := help
.PHONY: help check-uv setup seeds reset-warehouse load-night-1 load-night-2 build dbt-debug \
        demo test test-pipeline lint properties schema-check semantic-views dashboard \
        agent evals erase docs airflow-sync airflow-up airflow-down ci clean

help: ## Show the available commands
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

check-uv:
	@command -v uv >/dev/null 2>&1 || { echo "uv is not installed. Install it with: brew install uv  (or see https://docs.astral.sh/uv/)"; exit 1; }

setup: check-uv ## Install Python and all dependencies from the lockfile
	uv sync --frozen

seeds: setup ## Generate the seed files (SCALE=tiny|small|medium|large, SEED=n)
	uv run python -m generator --scale $(SCALE) --seed $(SEED)

reset-warehouse: ## Delete the DuckDB file for the current TARGET
	rm -f $(DUCKDB_PATH) $(DUCKDB_PATH).wal

load-night-1: setup ## Load the first nightly extract into the raw layer
	uv run python -m loader --batch batch_001

load-night-2: setup ## Load the second nightly extract into the raw layer
	uv run python -m loader --batch batch_002

build: setup ## dbt build: seeds, models, snapshots and tests
	$(DBT) build

dbt-debug: setup ## Check dbt can connect to the warehouse
	@mkdir -p warehouse
	$(DBT) debug

schema-check: setup ## Flyway path: alert on new source migrations
	uv run python -m schema_watch.flyway_check

demo: seeds reset-warehouse ## Run everything end to end on DuckDB (two nights)
	@echo "\n=== Night 1: load the first extract and build ==="
	$(MAKE) --no-print-directory load-night-1 schema-check build
	@echo "\n=== Night 2: schema check, load the second extract, build incrementally ==="
	$(MAKE) --no-print-directory load-night-2 schema-check build
	@uv run python scripts/demo_summary.py

test: setup ## Run the Python tests (generator, loader, schema watch, agent harness)
	uv run pytest -q -m "not pipeline"

test-pipeline: setup ## Run the end-to-end pipeline tests against the built warehouse
	uv run pytest -q -m pipeline

lint: setup ## Lint Python (ruff) and SQL (sqlfluff)
	uv run ruff check .
	uv run sqlfluff lint dbt/models dbt/tests dbt/macros

properties: setup ## Regenerate model YAML from governance/ (needs a built warehouse)
	uv run python scripts/build_dbt_properties.py

semantic-views: setup ## Regenerate the Snowflake semantic view DDL
	uv run python -m semantic.snowflake_views

dashboard: setup ## Open the Streamlit dashboard
	PYTHONPATH=$(CURDIR) uv run streamlit run dashboard/Overview.py

agent: setup ## Ask the agent a question: make agent Q="What was trading volume in November?"
	uv run python -m agent "$(Q)"

evals: setup ## Run the agent evals by category (needs ANTHROPIC_API_KEY)
	uv run python -m agent.evals

erase: setup ## Right to erasure: make erase CUSTOMER_ID=123
	uv run python -m privacy.erase --customer-id $(CUSTOMER_ID)
	$(DBT) build --select +dim_customers fct_product_events snap_customer_profiles ml

docs: setup ## Generate and serve dbt docs
	$(DBT) docs generate && $(DBT) docs serve

airflow-sync: ## Copy the platform code into the Astro project (airflow/include/platform)
	rm -rf airflow/include/platform && mkdir -p airflow/include/platform/warehouse
	cp -R common generator loader privacy schema_watch semantic source_db airflow/include/platform/
	mkdir -p airflow/include/platform/dbt && cd dbt && cp -R dbt_project.yml profiles.yml macros models seeds snapshots tests analyses ../airflow/include/platform/dbt/
	mkdir -p airflow/include/platform/data && cp -R data/seeds airflow/include/platform/data/
	uv export --frozen --no-default-groups --no-hashes --no-emit-project > airflow/include/platform/requirements-platform.txt

airflow-up: airflow-sync ## Start Airflow locally with Astro CLI (needs Docker and the astro CLI)
	cd airflow && astro dev start

airflow-down: ## Stop the local Airflow
	cd airflow && astro dev stop

ci: ## What CI runs: lint, unit tests, demo, pipeline tests, generated-file checks
	$(MAKE) --no-print-directory lint test demo test-pipeline
	uv run python scripts/build_dbt_properties.py --check
	uv run python -m semantic.snowflake_views --check

clean: ## Remove generated seeds, warehouse files and dbt build output
	rm -rf data/seeds warehouse/*.duckdb warehouse/*.wal dbt/target dbt/logs dbt/dbt_packages
