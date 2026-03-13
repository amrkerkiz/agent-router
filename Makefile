.PHONY: test lint typecheck docker-build download-model

test:
	uv run pytest tests/ -v --timeout=60

lint:
	uv run ruff check . && uv run ruff format --check .

typecheck:
	uv run mypy agent_router/ --strict

docker-build:
	docker build -f deploy/Dockerfile -t agent-router:local .

download-model:
	# Set proxy or mirror environment variables here if your network requires them.
	uv run python -c "\
	import huggingface_hub; huggingface_hub.snapshot_download(\
	repo_id='BAAI/bge-small-en-v1.5', local_dir='models/bge-small-en-v1.5')"
