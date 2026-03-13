from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class CalibrationPoint:
    threshold: float
    quality: float
    cost: float
    coverage: float
    fallback_rate: float
    frontier: bool = False

    def to_dict(self) -> dict[str, float | bool]:
        return asdict(self)


def pareto_curve(
    predictions: list[dict[str, float | bool | str]],
    fallback_cost: float,
    fallback_quality: float = 1.0,
) -> list[CalibrationPoint]:
    thresholds = [round(step / 20, 2) for step in range(20)]
    points: list[CalibrationPoint] = []
    for threshold in thresholds:
        total_cost = 0.0
        total_quality = 0.0
        covered = 0
        for prediction in predictions:
            confidence = float(prediction["confidence"])
            if confidence >= threshold:
                total_cost += float(prediction["cost"])
                total_quality += 1.0 if bool(prediction["correct"]) else 0.0
                covered += 1
            else:
                total_cost += fallback_cost
                total_quality += fallback_quality
        count = len(predictions) or 1
        coverage = covered / count
        points.append(
            CalibrationPoint(
                threshold=threshold,
                quality=total_quality / count,
                cost=total_cost / count,
                coverage=coverage,
                fallback_rate=1.0 - coverage,
            )
        )
    return _mark_frontier(points)


def _mark_frontier(points: list[CalibrationPoint]) -> list[CalibrationPoint]:
    frontier: list[CalibrationPoint] = []
    for point in points:
        dominated = any(
            other.cost <= point.cost
            and other.quality >= point.quality
            and (other.cost < point.cost or other.quality > point.quality)
            for other in points
        )
        frontier.append(
            CalibrationPoint(
                threshold=point.threshold,
                quality=point.quality,
                cost=point.cost,
                coverage=point.coverage,
                fallback_rate=point.fallback_rate,
                frontier=not dominated,
            )
        )
    return frontier


def recommend_threshold(points: list[CalibrationPoint]) -> CalibrationPoint:
    max_quality = max(point.quality for point in points)
    candidates = [point for point in points if point.quality >= max_quality - 0.02]
    return min(candidates, key=lambda point: (point.cost, -point.coverage))
