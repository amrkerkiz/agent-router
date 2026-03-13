from __future__ import annotations

import argparse

from eval.benchmark import run_all
from eval.report import generate_report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=300)
    parser.add_argument("--reps", type=int, default=200)
    parser.add_argument("--out", default="report.html")
    parser.add_argument("--langfuse", action="store_true")
    args = parser.parse_args()
    results = run_all(rounds=args.rounds, reps=args.reps, langfuse_enabled=args.langfuse)
    generate_report(results, output_path=args.out)
    print(f"Report written to {args.out}")
