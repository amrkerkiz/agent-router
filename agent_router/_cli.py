"""CLI entry points for developer tooling."""

import subprocess  # nosec B404
import sys


def pre_commit() -> None:
    """Run pre-commit, defaulting to 'run --all-files' when called with no arguments."""
    args = sys.argv[1:]
    if not args:
        args = ["run", "--all-files"]
    result = subprocess.run([sys.executable, "-mpre_commit"] + args)  # nosec B603
    sys.exit(result.returncode)
