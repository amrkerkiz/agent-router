from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .agents import AGENTS

_PALETTE = {
    "primary": "#1f4b99",
    "accent": "#f59e0b",
    "error": "#dc2626",
    "success": "#16a34a",
    "ink": "#10233f",
    "muted": "#54657d",
    "surface": "#f7f9fc",
    "line": "#d8e0ee",
}


def _load_chart_js() -> str:
    vendor_path = Path(__file__).with_name("vendor") / "chart.umd.min.js"
    return vendor_path.read_text(encoding="utf-8")


def _summary_bullets(results: dict[str, Any]) -> list[str]:
    accuracy = results["static"]["accuracy"]
    best_router = results["metadata"]["best_router"]
    best_accuracy = accuracy[best_router]["mean"] * 100
    baseline_cost = results["cost"]["baseline_cost_per_task"]
    linucb_cost = results["cost"]["expected_cost_per_task"]["linucb"]
    annual_savings = next(
        row["annual_savings"]
        for row in results["cost"]["savings_table"]
        if row["strategy"] == "linucb"
    )
    threshold = results["calibration"]["recommended"]["threshold"]
    coverage = results["calibration"]["recommended"]["coverage"] * 100
    return [
        f"{accuracy[best_router]['label']} delivered the strongest offline accuracy at {best_accuracy:.1f}% on the held-out benchmark.",
        f"Routing with LinUCB reduces expected spend from ${baseline_cost:.4f} to ${linucb_cost:.4f} per task, worth about ${annual_savings:,.0f} each year at 1,000 tasks/day.",
        f"A confidence threshold of {threshold:.2f} keeps roughly {coverage:.0f}% of tasks on the low-latency path before escalating ambiguous cases to an expensive fallback.",
    ]


def _accuracy_chart_data(results: dict[str, Any]) -> dict[str, Any]:
    accuracy = results["static"]["accuracy"]
    labels = [accuracy[key]["label"] for key in ("random", "semantic", "linucb")]
    values = [round(accuracy[key]["mean"] * 100, 2) for key in ("random", "semantic", "linucb")]
    return {
        "labels": labels,
        "datasets": [
            {
                "label": "Held-out accuracy (%)",
                "data": values,
                "backgroundColor": [_PALETTE["error"], _PALETTE["accent"], _PALETTE["success"]],
                "borderRadius": 8,
            }
        ],
    }


def _cost_chart_data(results: dict[str, Any]) -> dict[str, Any]:
    savings_rows = results["cost"]["savings_table"]
    labels = []
    values = []
    for strategy in ("always_opus", "random", "semantic", "linucb"):
        row = next(item for item in savings_rows if item["strategy"] == strategy)
        labels.append(strategy.replace("_", " ").title())
        values.append(round(float(row["daily_cost"]), 2))
    return {
        "labels": labels,
        "datasets": [
            {
                "label": "Daily routing cost ($)",
                "data": values,
                "backgroundColor": [
                    _PALETTE["ink"],
                    _PALETTE["error"],
                    _PALETTE["accent"],
                    _PALETTE["success"],
                ],
                "borderRadius": 8,
            }
        ],
    }


def _learning_curve_data(results: dict[str, Any]) -> dict[str, Any]:
    return {
        "labels": results["online"]["rounds"],
        "datasets": [
            {
                "label": "Random",
                "data": results["online"]["cumulative_accuracy"]["random"],
                "borderColor": _PALETTE["error"],
                "backgroundColor": "transparent",
                "tension": 0.25,
            },
            {
                "label": "Semantic",
                "data": results["online"]["cumulative_accuracy"]["semantic"],
                "borderColor": _PALETTE["accent"],
                "backgroundColor": "transparent",
                "tension": 0.25,
            },
            {
                "label": "LinUCB",
                "data": results["online"]["cumulative_accuracy"]["linucb"],
                "borderColor": _PALETTE["success"],
                "backgroundColor": "transparent",
                "tension": 0.25,
            },
        ],
    }


def _latency_chart_data(results: dict[str, Any]) -> dict[str, Any]:
    latency = results["static"]["latency"]
    return {
        "labels": ["p50", "p95", "p99"],
        "datasets": [
            {
                "label": "Random",
                "data": [latency["random"]["p50"], latency["random"]["p95"], latency["random"]["p99"]],
                "backgroundColor": _PALETTE["error"],
            },
            {
                "label": "Semantic",
                "data": [
                    latency["semantic"]["p50"],
                    latency["semantic"]["p95"],
                    latency["semantic"]["p99"],
                ],
                "backgroundColor": _PALETTE["accent"],
            },
            {
                "label": "LinUCB",
                "data": [latency["linucb"]["p50"], latency["linucb"]["p95"], latency["linucb"]["p99"]],
                "backgroundColor": _PALETTE["success"],
            },
        ],
    }


def _pareto_chart_data(results: dict[str, Any]) -> dict[str, Any]:
    points = results["calibration"]["points"]
    return {
        "datasets": [
            {
                "label": "All thresholds",
                "showLine": True,
                "borderColor": _PALETTE["primary"],
                "backgroundColor": _PALETTE["accent"],
                "data": [
                    {
                        "x": round(float(point["cost"]) * 1_000, 3),
                        "y": round(float(point["quality"]) * 100, 2),
                        "label": f"t={float(point['threshold']):.2f}",
                    }
                    for point in points
                ],
            },
            {
                "label": "Pareto frontier",
                "showLine": True,
                "borderColor": _PALETTE["success"],
                "backgroundColor": _PALETTE["success"],
                "data": [
                    {
                        "x": round(float(point["cost"]) * 1_000, 3),
                        "y": round(float(point["quality"]) * 100, 2),
                        "label": f"t={float(point['threshold']):.2f}",
                    }
                    for point in points
                    if bool(point["frontier"])
                ],
            },
        ]
    }


def _savings_table(results: dict[str, Any]) -> str:
    rows = []
    for row in results["cost"]["savings_table"]:
        strategy = str(row["strategy"]).replace("_", " ").title()
        rows.append(
            "<tr>"
            f"<td>{html.escape(strategy)}</td>"
            f"<td>${float(row['daily_cost']):,.2f}</td>"
            f"<td>${float(row['monthly_cost']):,.2f}</td>"
            f"<td>${float(row['annual_cost']):,.2f}</td>"
            f"<td>${float(row['annual_savings']):,.2f}</td>"
            "</tr>"
        )
    return "\n".join(rows)


def _architecture_svg() -> str:
    return f"""
    <svg viewBox="0 0 940 210" role="img" aria-label="Routing evaluation architecture">
      <defs>
        <style>
          .box {{ fill: {_PALETTE['surface']}; stroke: {_PALETTE['primary']}; stroke-width: 2; rx: 18; }}
          .label {{ fill: {_PALETTE['ink']}; font: 600 16px sans-serif; }}
          .sub {{ fill: {_PALETTE['muted']}; font: 13px sans-serif; }}
          .arrow {{ stroke: {_PALETTE['primary']}; stroke-width: 3; fill: none; marker-end: url(#arrow); }}
        </style>
        <marker id="arrow" markerWidth="12" markerHeight="12" refX="10" refY="6" orient="auto">
          <path d="M0,0 L12,6 L0,12 z" fill="{_PALETTE['primary']}" />
        </marker>
      </defs>
      <rect class="box" x="20" y="42" width="170" height="92" />
      <text class="label" x="46" y="78">Synthetic Dataset</text>
      <text class="sub" x="46" y="104">80 benchmark tasks</text>
      <text class="sub" x="46" y="124">Natural traffic mix</text>
      <rect class="box" x="250" y="20" width="180" height="58" />
      <text class="label" x="288" y="56">Random Router</text>
      <rect class="box" x="250" y="86" width="180" height="58" />
      <text class="label" x="280" y="122">Semantic Router</text>
      <rect class="box" x="250" y="152" width="180" height="58" />
      <text class="label" x="292" y="188">LinUCB Router</text>
      <rect class="box" x="500" y="42" width="180" height="92" />
      <text class="label" x="528" y="78">Benchmark Engine</text>
      <text class="sub" x="528" y="104">Accuracy, latency,</text>
      <text class="sub" x="528" y="124">cost, calibration</text>
      <rect class="box" x="750" y="42" width="170" height="92" />
      <text class="label" x="780" y="78">HTML Report</text>
      <text class="sub" x="780" y="104">Chart.js visuals</text>
      <text class="sub" x="780" y="124">Stakeholder-ready</text>
      <path class="arrow" d="M190 88 H236" />
      <path class="arrow" d="M430 49 H476" />
      <path class="arrow" d="M430 115 H476" />
      <path class="arrow" d="M430 181 H476" />
      <path class="arrow" d="M680 88 H736" />
    </svg>
    """


def generate_report(results: dict[str, Any], output_path: str) -> None:
    chart_js = _load_chart_js()
    bullets_html = "".join(f"<li>{html.escape(item)}</li>" for item in _summary_bullets(results))
    confusion = results["static"]["confusion"][results["metadata"]["best_router"]]
    calibration = results["calibration"]["recommended"]
    methodology = [
        "The benchmark is fully offline and uses a fixed synthetic dataset of 80 prompts, ten per agent persona.",
        "Random and Semantic are static baselines; LinUCB updates online with binary rewards after each simulated decision.",
        "The calibration curve assumes low-confidence tasks escalate to a premium fallback path with near-perfect quality but higher cost.",
        "Routing latency covers decision time inside the harness only; it excludes embedding model calls, database work, and network overhead.",
        "Langfuse remains optional and is disabled by default so the harness works without any external services.",
    ]
    methodology_html = "".join(f"<li>{html.escape(item)}</li>" for item in methodology)
    output = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Agent Router Evaluation Report</title>
  <style>
    :root {{
      --primary: {_PALETTE['primary']}; --accent: {_PALETTE['accent']}; --error: {_PALETTE['error']};
      --success: {_PALETTE['success']}; --ink: {_PALETTE['ink']}; --muted: {_PALETTE['muted']};
      --surface: {_PALETTE['surface']}; --line: {_PALETTE['line']};
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; font-family: "Segoe UI", sans-serif; color: var(--ink);
      background: radial-gradient(circle at top left, rgba(31, 75, 153, 0.14), transparent 34%), linear-gradient(180deg, #ffffff 0%, #f5f8fd 100%);
    }}
    main {{ max-width: 1180px; margin: 0 auto; padding: 32px 20px 48px; }}
    h1, h2 {{ margin: 0 0 12px; }}
    p {{ color: var(--muted); line-height: 1.6; }}
    .hero {{
      padding: 28px; border: 1px solid var(--line); border-radius: 24px; background: rgba(255, 255, 255, 0.86);
      box-shadow: 0 18px 48px rgba(16, 35, 63, 0.08);
    }}
    .meta {{ display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }}
    .chip {{
      border-radius: 999px; border: 1px solid var(--line); background: var(--surface);
      padding: 8px 12px; color: var(--muted); font-size: 14px;
    }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 18px; margin-top: 20px; }}
    section {{
      padding: 22px; border: 1px solid var(--line); border-radius: 20px; background: rgba(255, 255, 255, 0.92);
      box-shadow: 0 14px 36px rgba(16, 35, 63, 0.05);
    }}
    .full {{ grid-column: 1 / -1; }}
    .chart-wrap {{ position: relative; height: 320px; margin-top: 12px; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
    th, td {{ padding: 12px 10px; border-bottom: 1px solid var(--line); text-align: left; }}
    .callout {{
      margin-top: 14px; padding: 14px 16px; border-left: 4px solid var(--success);
      background: #f3fbf5; color: var(--ink);
    }}
    ul {{ margin: 0; padding-left: 20px; }}
    .footnote {{ font-size: 14px; color: var(--muted); }}
    @media (max-width: 720px) {{
      main {{ padding: 18px 14px 28px; }}
      section, .hero {{ padding: 18px; }}
    }}
  </style>
</head>
<body>
  <main>
    <div class="hero">
      <h1>Agent Router Evaluation Report</h1>
      <p>Standalone offline benchmark for Random, Semantic, and LinUCB routing strategies, generated without importing the production service package.</p>
      <ul>{bullets_html}</ul>
      <div class="meta">
        <span class="chip">{results['metadata']['tasks']} tasks</span>
        <span class="chip">{results['metadata']['reps']} repetitions</span>
        <span class="chip">{results['metadata']['rounds']} online rounds</span>
        <span class="chip">Best router: {html.escape(results['static']['accuracy'][results['metadata']['best_router']]['label'])}</span>
        <span class="chip">Langfuse enabled: {results['metadata']['langfuse_enabled']}</span>
      </div>
    </div>
    <div class="grid">
      <section>
        <h2>1. Executive Summary</h2>
        <p>The harness compares routing quality, cost, and responsiveness using a reproducible synthetic benchmark that mirrors the service's intended task mix.</p>
        <ul>{bullets_html}</ul>
      </section>
      <section>
        <h2>2. Accuracy Comparison</h2>
        <p>Held-out accuracy across repeated train/test splits of the 80-task benchmark.</p>
        <div class="chart-wrap"><canvas id="accuracy-chart"></canvas></div>
      </section>
      <section>
        <h2>3. Cost Savings</h2>
        <p>Expected daily routing cost at 1,000 tasks per day using the natural task distribution.</p>
        <div class="chart-wrap"><canvas id="cost-chart"></canvas></div>
      </section>
      <section>
        <h2>4. Bandit Learning Curve</h2>
        <p>Cumulative online accuracy over {results['metadata']['rounds']} simulated rounds.</p>
        <div class="chart-wrap"><canvas id="learning-chart"></canvas></div>
      </section>
      <section>
        <h2>5. Latency Percentiles</h2>
        <p>Routing-decision latency measured inside the harness in milliseconds.</p>
        <div class="chart-wrap"><canvas id="latency-chart"></canvas></div>
      </section>
      <section class="full">
        <h2>6. Per-Agent Confusion Matrix</h2>
        <p>True agent on rows, predicted agent on columns, using the best-performing router.</p>
        <div class="chart-wrap"><canvas id="confusion-chart"></canvas></div>
      </section>
      <section>
        <h2>7. Calibration Pareto Curve</h2>
        <p>Each point shows average quality versus cost per task when low-confidence routes escalate to a premium fallback.</p>
        <div class="chart-wrap"><canvas id="pareto-chart"></canvas></div>
        <div class="callout">
          Recommended threshold: <strong>{float(calibration['threshold']):.2f}</strong> with {float(calibration['coverage']) * 100:.0f}% coverage and ${float(calibration['cost']) * 1000:.2f} cost per 1,000 tasks.
        </div>
      </section>
      <section>
        <h2>8. Savings Estimate</h2>
        <p>Projected cost profile assuming 1,000 routed tasks per day.</p>
        <table>
          <thead><tr><th>Strategy</th><th>Daily</th><th>Monthly</th><th>Annual</th><th>Annual Savings</th></tr></thead>
          <tbody>{_savings_table(results)}</tbody>
        </table>
      </section>
      <section class="full">
        <h2>9. Architecture Overview</h2>
        <p>The eval package is intentionally self-contained: dataset generation, routers, measurement, calibration, and HTML rendering all live under <code>eval/</code>.</p>
        {_architecture_svg()}
      </section>
      <section class="full">
        <h2>10. Methodology Notes</h2>
        <ul>{methodology_html}</ul>
        <p class="footnote">Agents covered: {", ".join(agent.name for agent in AGENTS)}.</p>
      </section>
    </div>
  </main>
  <script>{chart_js}</script>
  <script>
    const accuracyData = {json.dumps(_accuracy_chart_data(results))};
    const costData = {json.dumps(_cost_chart_data(results))};
    const learningData = {json.dumps(_learning_curve_data(results))};
    const latencyData = {json.dumps(_latency_chart_data(results))};
    const paretoData = {json.dumps(_pareto_chart_data(results))};
    const confusionData = {json.dumps(confusion)};
    const confusionLabels = {json.dumps([agent.name for agent in AGENTS])};
    const palette = {json.dumps(_PALETTE)};
    const axisStyle = {{ ticks: {{ color: palette.ink }}, grid: {{ color: palette.line }} }};

    new Chart(document.getElementById("accuracy-chart"), {{
      type: "bar",
      data: accuracyData,
      options: {{ maintainAspectRatio: false, responsive: true, plugins: {{ legend: {{ display: false }} }}, scales: {{ x: axisStyle, y: {{ ...axisStyle, beginAtZero: true, max: 100 }} }} }},
    }});
    new Chart(document.getElementById("cost-chart"), {{
      type: "bar",
      data: costData,
      options: {{ maintainAspectRatio: false, responsive: true, plugins: {{ legend: {{ display: false }} }}, scales: {{ x: axisStyle, y: {{ ...axisStyle, beginAtZero: true }} }} }},
    }});
    new Chart(document.getElementById("learning-chart"), {{
      type: "line",
      data: learningData,
      options: {{ maintainAspectRatio: false, responsive: true, interaction: {{ mode: "index", intersect: false }}, scales: {{ x: axisStyle, y: {{ ...axisStyle, beginAtZero: true, max: 1 }} }} }},
    }});
    new Chart(document.getElementById("latency-chart"), {{
      type: "bar",
      data: latencyData,
      options: {{ maintainAspectRatio: false, responsive: true, scales: {{ x: axisStyle, y: {{ ...axisStyle, beginAtZero: true }} }} }},
    }});
    new Chart(document.getElementById("pareto-chart"), {{
      type: "scatter",
      data: paretoData,
      options: {{
        maintainAspectRatio: false, responsive: true, parsing: false,
        scales: {{
          x: {{ ...axisStyle, title: {{ display: true, text: "Cost per task (mills)" }} }},
          y: {{ ...axisStyle, title: {{ display: true, text: "Quality (%)" }}, min: 0, max: 100 }},
        }},
        plugins: {{ tooltip: {{ callbacks: {{ label: (ctx) => `${{ctx.raw.label}}: quality=${{ctx.raw.y}}%, cost=${{ctx.raw.x}} mills` }} }} }},
      }},
    }});

    const confusionCanvas = document.getElementById("confusion-chart");
    const confusionCtx = confusionCanvas.getContext("2d");
    const rows = confusionData.length;
    const cols = confusionData[0].length;
    confusionCanvas.width = confusionCanvas.clientWidth * window.devicePixelRatio;
    confusionCanvas.height = confusionCanvas.clientHeight * window.devicePixelRatio;
    confusionCtx.scale(window.devicePixelRatio, window.devicePixelRatio);
    const drawWidth = confusionCanvas.clientWidth;
    const drawHeight = confusionCanvas.clientHeight;
    const marginLeft = 120;
    const marginTop = 24;
    const cellWidth = (drawWidth - marginLeft - 12) / cols;
    const cellHeight = (drawHeight - marginTop - 80) / rows;
    const maxValue = Math.max(...confusionData.flat());
    confusionCtx.font = "12px Segoe UI";
    confusionCtx.fillStyle = palette.ink;
    confusionCtx.textAlign = "center";
    confusionCtx.textBaseline = "middle";
    confusionLabels.forEach((label, col) => {{
      confusionCtx.save();
      confusionCtx.translate(marginLeft + col * cellWidth + cellWidth / 2, 12);
      confusionCtx.rotate(-Math.PI / 4);
      confusionCtx.fillText(label, 0, 0);
      confusionCtx.restore();
    }});
    confusionLabels.forEach((label, row) => {{
      confusionCtx.textAlign = "right";
      confusionCtx.fillText(label, marginLeft - 8, marginTop + row * cellHeight + cellHeight / 2);
    }});
    confusionData.forEach((rowValues, row) => {{
      rowValues.forEach((value, col) => {{
        const intensity = maxValue === 0 ? 0 : value / maxValue;
        confusionCtx.fillStyle = `rgba(31, 75, 153, ${{0.08 + intensity * 0.82}})`;
        confusionCtx.fillRect(marginLeft + col * cellWidth, marginTop + row * cellHeight, cellWidth - 2, cellHeight - 2);
        confusionCtx.fillStyle = intensity > 0.55 ? "#ffffff" : palette.ink;
        confusionCtx.textAlign = "center";
        confusionCtx.fillText(String(value), marginLeft + col * cellWidth + cellWidth / 2, marginTop + row * cellHeight + cellHeight / 2);
      }});
    }});
  </script>
</body>
</html>
"""
    Path(output_path).write_text(output, encoding="utf-8")
