.DEFAULT_GOAL := test

LOCUST_RUNTIME_PHASE ?= mock
LOCUST_REPORT_LABEL ?= learning-baseline
LOCUST_REPORT_CHANGE_NOTE ?= baseline configuration
LOCUST_RAMP_SPAWN_RATE ?= 5
LOCUST_RAMP_STAGES ?= 10x30,20x30,30x30

.PHONY: test lint typecheck docker-build download-model bench monitoring-up load-test load-test-ui load-test-learning load-test-ramp

test:
	uv run pytest tests/ -v --timeout=120

lint:
	uv run ruff check . && uv run ruff format --check .

typecheck:
	uv run mypy agent_router/ --strict

bench:
	uv run --group bench pytest tests/bench/ -v --benchmark-autosave

docker-build:
	docker build -f deploy/Dockerfile -t agent-router:local .

download-model:
	# Set proxy or mirror environment variables here if your network requires them.
	uv run python -c "\
	import huggingface_hub; huggingface_hub.snapshot_download(\
	repo_id='BAAI/bge-small-en-v1.5', local_dir='models/bge-small-en-v1.5')"

monitoring-up:
	docker compose -f deploy/docker-compose.yml up -d agent-router prometheus

load-test:
	uv run --group load locust -f tests/load/locustfile.py \
		--html=load_report.html --host=http://localhost:3721 \
		--headless -u 100 -r 10 -t 60s

load-test-ui:
	uv run --group load locust -f tests/load/locustfile.py --host=http://localhost:3721

load-test-learning:
	uv run --group load locust -f tests/load/locustfile.py \
		--headless -u 30 -r 5 -t 180s \
		--benchmark-mode=learning \
		--stage-profile=learning \
		--runtime-phase=$(LOCUST_RUNTIME_PHASE) \
		--report-label=$(LOCUST_REPORT_LABEL) \
		--report-change-note="$(LOCUST_REPORT_CHANGE_NOTE)" \
		--summary-json=load_learning_summary.json \
		--html=load_learning_report.html --host=http://localhost:3721

load-test-ramp:
	uv run python scripts/run_locust_ramp.py \
		--host=http://localhost:3721 \
		--runtime-phase=$(LOCUST_RUNTIME_PHASE) \
		--spawn-rate=$(LOCUST_RAMP_SPAWN_RATE) \
		--stages="$(LOCUST_RAMP_STAGES)" \
		--report-change-note="$(LOCUST_REPORT_CHANGE_NOTE)" \
		--summary-json=load_ramp_summary.json
