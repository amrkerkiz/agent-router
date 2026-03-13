from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RampStage:
    users: int
    duration_s: int

    @property
    def name(self) -> str:
        return f"{self.users}u_{self.duration_s}s"


def _parse_stages(raw: str) -> list[RampStage]:
    stages: list[RampStage] = []
    for chunk in raw.split(","):
        item = chunk.strip()
        if not item:
            continue
        users_text, _, duration_text = item.partition("x")
        if not users_text or not duration_text:
            raise ValueError(f"Invalid stage definition: {item!r}")
        stages.append(RampStage(users=int(users_text), duration_s=int(duration_text)))
    if not stages:
        raise ValueError("At least one ramp stage is required")
    return stages


def _run_stage(
    repo_root: Path,
    host: str,
    runtime_phase: str,
    report_change_note: str,
    spawn_rate: float,
    locustfile: str,
    stage: RampStage,
    index: int,
) -> dict:
    stage_summary = repo_root / f"load_ramp_stage_{index:02d}.json"
    stage_report = repo_root / f"load_ramp_stage_{index:02d}.html"
    cmd = [
        "uv",
        "run",
        "--group",
        "load",
        "locust",
        "-f",
        locustfile,
        "--headless",
        "--users",
        str(stage.users),
        "--spawn-rate",
        str(spawn_rate),
        "--run-time",
        f"{stage.duration_s}s",
        "--benchmark-mode=throughput",
        "--stage-profile=single",
        f"--runtime-phase={runtime_phase}",
        f"--report-label=ramp-{stage.name}",
        f"--report-change-note={report_change_note}",
        f"--summary-json={stage_summary.name}",
        f"--html={stage_report.name}",
        f"--host={host}",
    ]
    completed = subprocess.run(
        cmd,
        cwd=repo_root,
        check=False,
        text=True,
        capture_output=True,
    )
    if completed.returncode not in (0, 1):
        raise RuntimeError(
            f"Locust stage {stage.name} failed with exit code {completed.returncode}\n"
            f"STDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
        )
    if not stage_summary.exists():
        raise RuntimeError(f"Expected stage summary at {stage_summary} was not created")
    summary = json.loads(stage_summary.read_text(encoding="utf-8"))
    stage_row = summary["stages"][0] if summary.get("stages") else {}
    return {
        "stage_index": index,
        "stage_name": stage.name,
        "users": stage.users,
        "duration_s": stage.duration_s,
        "spawn_rate": spawn_rate,
        "returncode": completed.returncode,
        "summary_path": stage_summary.name,
        "report_path": stage_report.name,
        "measured": stage_row.get("measured", {}),
        "bottleneck": stage_row.get("bottleneck"),
        "new_measured_limits": stage_row.get("new_measured_limits"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run staged Locust throughput sweeps.")
    parser.add_argument("--host", default="http://127.0.0.1:3721")
    parser.add_argument("--runtime-phase", default="mock", choices=["mock", "onnx_local"])
    parser.add_argument("--spawn-rate", type=float, default=5.0)
    parser.add_argument("--stages", default="10x30,20x30,30x30")
    parser.add_argument("--locustfile", default="tests/load/locustfile.py")
    parser.add_argument("--report-change-note", default="baseline configuration")
    parser.add_argument("--summary-json", default="load_ramp_summary.json")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    stages = _parse_stages(args.stages)

    stage_results = [
        _run_stage(
            repo_root=repo_root,
            host=args.host,
            runtime_phase=args.runtime_phase,
            report_change_note=args.report_change_note,
            spawn_rate=args.spawn_rate,
            locustfile=args.locustfile,
            stage=stage,
            index=index,
        )
        for index, stage in enumerate(stages, start=1)
    ]

    healthy_stages = [
        stage
        for stage in stage_results
        if stage["measured"].get("request_error_rate", 1.0) <= 0.02
        and (stage["measured"].get("route_p95_ms") or 0.0) <= 250.0
        and stage["measured"].get("max_feedback_queue_depth", 999.0) <= 3.0
    ]

    aggregate = {
        "benchmark_mode": "throughput",
        "runtime_phase": args.runtime_phase,
        "host": args.host,
        "stages": stage_results,
        "highest_healthy_stage": healthy_stages[-1]["stage_name"] if healthy_stages else None,
        "highest_healthy_rps": (
            healthy_stages[-1]["measured"].get("achieved_rps") if healthy_stages else None
        ),
    }

    summary_path = repo_root / args.summary_json
    summary_payload = json.dumps(aggregate, indent=2, sort_keys=True) + "\n"
    summary_path.write_text(summary_payload, encoding="utf-8")
    print(json.dumps(aggregate, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
