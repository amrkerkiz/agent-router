"""Run repo quality tools with sensible skips for a docs-first repository."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {
    ".git",
    ".venv",
    ".zenflow",
    "__pycache__",
    "build",
    "dist",
    "htmlcov",
    "node_modules",
}


def iter_python_files() -> list[Path]:
    return [
        path
        for path in ROOT.rglob("*.py")
        if not any(part in SKIP_DIRS for part in path.parts)
    ]


def package_targets() -> list[str]:
    preferred = ["agent_router", "tests", "scripts"]
    targets = [name for name in preferred if (ROOT / name).exists()]
    if targets:
        return targets
    return sorted({str(path.parent.relative_to(ROOT)) for path in iter_python_files()})


def has_tests() -> bool:
    tests_dir = ROOT / "tests"
    return tests_dir.exists() and any(tests_dir.rglob("test_*.py"))


def run(*args: str) -> int:
    completed = subprocess.run(args, cwd=ROOT, check=False)
    return completed.returncode


def skip(message: str) -> int:
    print(f"skip: {message}")
    return 0


def run_pytest(with_coverage: bool) -> int:
    if not has_tests():
        return skip("no pytest suite found")

    command = ["uv", "run", "pytest"]
    if with_coverage:
        coverage_target = "agent_router" if (ROOT / "agent_router").exists() else None
        if coverage_target is None:
            return skip("no package directory found for coverage")
        command.extend(["--cov", coverage_target, "--cov-report", "term-missing"])
    return run(*command)


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: run_hook.py <hook>", file=sys.stderr)
        return 2

    hook = sys.argv[1]
    targets = package_targets()

    if hook in {"ruff", "pyright", "xenon", "bandit", "interrogate", "skylos"} and not targets:
        return skip("no Python sources found")

    if hook == "ruff":
        return run("uv", "run", "ruff", "check", *targets)
    if hook == "pyright":
        return run("uv", "run", "pyright")
    if hook == "pytest":
        return run_pytest(with_coverage=False)
    if hook == "pytest-cov":
        return run_pytest(with_coverage=True)
    if hook == "xenon":
        return run(
            "uv",
            "run",
            "xenon",
            "--max-absolute",
            "B",
            "--max-modules",
            "A",
            "--max-average",
            "A",
            *targets,
        )
    if hook == "bandit":
        return run("uv", "run", "bandit", "-q", "-r", *targets)
    if hook == "interrogate":
        return run(
            "uv",
            "run",
            "interrogate",
            "--ignore-init-module",
            "--ignore-init-method",
            "--ignore-magic",
            "--fail-under",
            "80",
            *targets,
        )
    if hook == "skylos":
        return run("uv", "run", "skylos", ".", "--danger", "--quality")

    print(f"unknown hook: {hook}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
