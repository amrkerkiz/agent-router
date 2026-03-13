.PHONY: test lint typecheck docker-build download-model bench load-test load-test-ui monitoring-up

test:
	uv run pytest tests/ -v --timeout=60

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
