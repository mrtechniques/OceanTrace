"""
Scientific Model Evaluation Framework for OceanTrace ResNet34 U-Net.

Calculates pixel-level segmentation metrics against ground-truth masks without
retraining or modifying checkpoint weights:
  - Precision, Recall, F1-Score, Specificity
  - Global Dice, Mean Dice, Global IoU, Mean IoU
  - False-Positive Rate (FPR), False-Negative Rate (FNR)
  - ROC-AUC (when both foreground and background classes are present)
  - Per-scene and polarization breakdowns
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np


@dataclass
class SceneEvaluationMetric:
    """Evaluation metrics for a single scene/chip."""

    scene_id: str
    polarization: str
    gt_positive_pixels: int
    pred_positive_pixels: int
    tp: int
    fp: int
    tn: int
    fn: int
    precision: float
    recall: float
    f1_score: float
    dice: float
    iou: float
    specificity: float
    fpr: float
    fnr: float


@dataclass
class EvaluationReport:
    """Aggregate scientific evaluation report."""

    evaluation_type: str  # "independent_test" | "synthetic_fixture" | "real_world_field"
    dataset_name: str
    threshold: float
    scene_count: int
    precision: float
    recall: float
    f1_score: float
    global_dice: float
    mean_dice: float
    global_iou: float
    mean_iou: float
    specificity: float
    roc_auc: Optional[float]
    false_positive_rate: float
    false_negative_rate: float
    per_scene: List[SceneEvaluationMetric] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _safe_div(num: float, den: float) -> float:
    return float(num / den) if den > 0 else 0.0


def _compute_roc_auc(y_true: np.ndarray, y_scores: np.ndarray) -> Optional[float]:
    """Compute ROC-AUC using trapezoidal rule; returns None if only one class exists."""
    y_t = y_true.ravel().astype(np.uint8)
    y_s = y_scores.ravel().astype(np.float64)
    n_pos = int((y_t == 1).sum())
    n_neg = int((y_t == 0).sum())
    if n_pos == 0 or n_neg == 0:
        return None

    # Sort descending by score
    order = np.argsort(-y_s, kind="mergesort")
    y_sorted = y_t[order]
    tps = np.cumsum(y_sorted == 1, dtype=np.float64)
    fps = np.cumsum(y_sorted == 0, dtype=np.float64)
    tpr = np.concatenate([[0.0], tps / n_pos])
    fpr = np.concatenate([[0.0], fps / n_neg])
    return float(np.trapezoid(tpr, fpr))


def evaluate_predictions_against_masks(
    probability_maps: Sequence[np.ndarray],
    ground_truth_masks: Sequence[np.ndarray],
    scene_ids: Optional[Sequence[str]] = None,
    polarizations: Optional[Sequence[str]] = None,
    threshold: float = 0.5,
    evaluation_type: str = "independent_test",
    dataset_name: str = "Unspecified Dataset",
) -> EvaluationReport:
    """
    Evaluate predicted probability maps against binary ground-truth masks.
    """
    if len(probability_maps) != len(ground_truth_masks):
        raise ValueError("probability_maps and ground_truth_masks must have the same length.")
    if len(probability_maps) == 0:
        raise ValueError("Cannot evaluate an empty dataset.")

    total_tp = 0
    total_fp = 0
    total_tn = 0
    total_fn = 0
    per_scene: List[SceneEvaluationMetric] = []
    all_gt: List[np.ndarray] = []
    all_prob: List[np.ndarray] = []

    for idx, (prob, gt) in enumerate(zip(probability_maps, ground_truth_masks)):
        p_arr = np.asarray(prob, dtype=np.float32)
        g_arr = (np.asarray(gt) > 0).astype(np.uint8)
        if p_arr.shape != g_arr.shape:
            raise ValueError(
                f"Shape mismatch at index {idx}: prob {p_arr.shape} vs gt {g_arr.shape}"
            )

        pred_bin = (p_arr >= threshold).astype(np.uint8)
        tp = int(np.sum((pred_bin == 1) & (g_arr == 1)))
        fp = int(np.sum((pred_bin == 1) & (g_arr == 0)))
        tn = int(np.sum((pred_bin == 0) & (g_arr == 0)))
        fn = int(np.sum((pred_bin == 0) & (g_arr == 1)))

        total_tp += tp
        total_fp += fp
        total_tn += tn
        total_fn += fn

        prec = _safe_div(tp, tp + fp)
        rec = _safe_div(tp, tp + fn)
        f1 = _safe_div(2 * prec * rec, prec + rec)
        dice = _safe_div(2 * tp, 2 * tp + fp + fn)
        iou = _safe_div(tp, tp + fp + fn)
        spec = _safe_div(tn, tn + fp)
        fpr = _safe_div(fp, fp + tn)
        fnr = _safe_div(fn, fn + tp)

        sid = scene_ids[idx] if scene_ids and idx < len(scene_ids) else f"scene_{idx+1}"
        pol = polarizations[idx] if polarizations and idx < len(polarizations) else "unknown"

        per_scene.append(
            SceneEvaluationMetric(
                scene_id=sid,
                polarization=pol,
                gt_positive_pixels=int(g_arr.sum()),
                pred_positive_pixels=int(pred_bin.sum()),
                tp=tp,
                fp=fp,
                tn=tn,
                fn=fn,
                precision=round(prec, 6),
                recall=round(rec, 6),
                f1_score=round(f1, 6),
                dice=round(dice, 6),
                iou=round(iou, 6),
                specificity=round(spec, 6),
                fpr=round(fpr, 6),
                fnr=round(fnr, 6),
            )
        )
        all_gt.append(g_arr.ravel())
        all_prob.append(p_arr.ravel())

    g_prec = _safe_div(total_tp, total_tp + total_fp)
    g_rec = _safe_div(total_tp, total_tp + total_fn)
    g_f1 = _safe_div(2 * g_prec * g_rec, g_prec + g_rec)
    g_dice = _safe_div(2 * total_tp, 2 * total_tp + total_fp + total_fn)
    g_iou = _safe_div(total_tp, total_tp + total_fp + total_fn)
    g_spec = _safe_div(total_tn, total_tn + total_fp)
    g_fpr = _safe_div(total_fp, total_fp + total_tn)
    g_fnr = _safe_div(total_fn, total_fn + total_tp)

    mean_dice = float(np.mean([s.dice for s in per_scene]))
    mean_iou = float(np.mean([s.iou for s in per_scene]))
    roc_auc = _compute_roc_auc(np.concatenate(all_gt), np.concatenate(all_prob))

    return EvaluationReport(
        evaluation_type=evaluation_type,
        dataset_name=dataset_name,
        threshold=threshold,
        scene_count=len(per_scene),
        precision=round(g_prec, 6),
        recall=round(g_rec, 6),
        f1_score=round(g_f1, 6),
        global_dice=round(g_dice, 6),
        mean_dice=round(mean_dice, 6),
        global_iou=round(g_iou, 6),
        mean_iou=round(mean_iou, 6),
        specificity=round(g_spec, 6),
        roc_auc=round(roc_auc, 6) if roc_auc is not None else None,
        false_positive_rate=round(g_fpr, 6),
        false_negative_rate=round(g_fnr, 6),
        per_scene=per_scene,
    )
