"""Scientific evaluation package for OceanTrace."""

from src.detection.evaluation.evaluator import (
    EvaluationReport,
    SceneEvaluationMetric,
    evaluate_predictions_against_masks,
)

__all__ = [
    "EvaluationReport",
    "SceneEvaluationMetric",
    "evaluate_predictions_against_masks",
]
