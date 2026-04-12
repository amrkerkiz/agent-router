"""Download the production embedding model into the configured local cache."""

from __future__ import annotations

import os
from pathlib import Path

import huggingface_hub


def main() -> None:
    """Download the configured Hugging Face model snapshot."""
    model_name = os.environ.get("EMBED_MODEL_NAME", "BAAI/bge-small-en-v1.5")
    model_path = Path(os.environ.get("EMBED_MODEL_PATH", "models/bge-small-en-v1.5"))
    model_path.mkdir(parents=True, exist_ok=True)
    huggingface_hub.snapshot_download(repo_id=model_name, local_dir=str(model_path))


if __name__ == "__main__":
    main()
