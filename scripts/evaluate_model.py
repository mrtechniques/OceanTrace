#!/usr/bin/env python3
"""
OceanTrace — Reproducible Scientific Model Evaluation CLI.

Evaluates the trained ResNet34 U-Net checkpoint (without retraining) against
paired SAR images and ground-truth binary masks.

Usage:
    python scripts/evaluate_model.py --images-dir path/to/images --masks-dir path/to/masks
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.detection.evaluation import evaluate_predictions_against_masks
from src.detection.preprocessing.loader import load_image
from src.detection.segmentation.model import load_oil_spill_model
from src.detection.segmentation.predict import predict_oil_spill


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate OceanTrace ResNet34 U-Net on labelled masks.")
    parser.add_argument("--images-dir", required=True, type=Path, help="Directory of SAR images (GeoTIFF/PNG)")
    parser.add_argument("--masks-dir", required=True, type=Path, help="Directory of matching ground-truth masks")
    parser.add_argument("--model-path", default="models/best_oil_spill_unet.pth", type=str)
    parser.add_argument("--threshold", default=0.5, type=float)
    parser.add_argument("--norm", default="percentile", type=str)
    parser.add_argument("--dataset-name", default="Independent Sentinel-1 Evaluation Set", type=str)
    parser.add_argument("--output-json", default=None, type=Path)
    args = parser.parse_args()

    if not args.images_dir.exists() or not args.masks_dir.exists():
        print("Error: --images-dir and --masks-dir must exist.", file=sys.stderr)
        return 1

    image_files = sorted(
        p for p in args.images_dir.iterdir()
        if p.suffix.lower() in (".tif", ".tiff", ".geotiff", ".png", ".jpg", ".jpeg")
    )
    if not image_files:
        print(f"No image files found in {args.images_dir}", file=sys.stderr)
        return 1

    model, _ = load_oil_spill_model(args.model_path, device="cpu")
    probs = []
    gts = []
    scene_ids = []

    for img_path in image_files:
        mask_candidates = list(args.masks_dir.glob(f"{img_path.stem}.*"))
        if not mask_candidates:
            print(f"Warning: skipping {img_path.name} (no matching mask in {args.masks_dir})")
            continue
        res = predict_oil_spill(img_path, model=model, threshold=args.threshold, norm_method=args.norm)
        gt_arr, _ = load_image(mask_candidates[0])
        if gt_arr.ndim == 3:
            gt_arr = gt_arr[:, :, 0]
        probs.append(res.probability_map)
        gts.append(gt_arr)
        scene_ids.append(img_path.stem)

    if not probs:
        print("Error: no paired image/mask samples could be matched.", file=sys.stderr)
        return 1

    report = evaluate_predictions_against_masks(
        probability_maps=probs,
        ground_truth_masks=gts,
        scene_ids=scene_ids,
        threshold=args.threshold,
        evaluation_type="independent_test",
        dataset_name=args.dataset_name,
    )
    out_str = json.dumps(report.to_dict(), indent=2)
    if args.output_json:
        args.output_json.write_text(out_str, encoding="utf-8")
    print(out_str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
