"""
Morphological mask refinement and connected-component filtering for OceanTrace.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np


@dataclass
class MaskRefinementResult:
    """Output of binary mask morphological refinement."""

    cleaned_mask: np.ndarray
    raw_pixel_count: int
    cleaned_pixel_count: int
    retained_components: int
    removed_components: int


def clean_binary_mask(
    binary_mask: np.ndarray,
    min_component_pixels: int = 25,
    opening_kernel_size: int = 3,
    closing_kernel_size: int = 5,
    probability_map: Optional[np.ndarray] = None,
    high_confidence_threshold: float = 0.75,
    high_confidence_min_pixels: int = 8,
) -> MaskRefinementResult:
    """
    Clean a binary oil spill segmentation mask using morphological opening/closing
    and connected-component area filtering.

    To avoid silently erasing genuine small spills, any connected component whose
    mean probability meets ``high_confidence_threshold`` and has at least
    ``high_confidence_min_pixels`` is preserved even if smaller than
    ``min_component_pixels``.
    """
    mask_u8 = (np.asarray(binary_mask) > 0).astype(np.uint8)
    raw_pixel_count = int(mask_u8.sum())

    if raw_pixel_count == 0:
        return MaskRefinementResult(
            cleaned_mask=mask_u8,
            raw_pixel_count=0,
            cleaned_pixel_count=0,
            retained_components=0,
            removed_components=0,
        )

    # Track high-confidence small regions before opening so genuine small slicks survive
    preserved_small = np.zeros_like(mask_u8)
    if probability_map is not None and high_confidence_min_pixels > 0:
        num_raw, raw_labels, raw_stats, _ = cv2.connectedComponentsWithStats(
            mask_u8, connectivity=8
        )
        prob_arr = np.asarray(probability_map, dtype=np.float32)
        for comp_id in range(1, num_raw):
            area = int(raw_stats[comp_id, cv2.CC_STAT_AREA])
            if area >= high_confidence_min_pixels:
                comp_mask = raw_labels == comp_id
                if float(prob_arr[comp_mask].mean()) >= high_confidence_threshold:
                    preserved_small[comp_mask] = 1

    refined = mask_u8.copy()

    # Morphological opening: remove isolated 1-2px radar speckle
    if opening_kernel_size and opening_kernel_size > 1:
        k_open = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (opening_kernel_size, opening_kernel_size)
        )
        refined = cv2.morphologyEx(refined, cv2.MORPH_OPEN, k_open)

    # Restore high-confidence regions that opening may have eroded
    if np.any(preserved_small):
        refined = np.maximum(refined, preserved_small)

    # Morphological closing: bridge small gaps inside spill slicks
    if closing_kernel_size and closing_kernel_size > 1:
        k_close = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (closing_kernel_size, closing_kernel_size)
        )
        refined = cv2.morphologyEx(refined, cv2.MORPH_CLOSE, k_close)

    # Connected-component filtering
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
        refined, connectivity=8
    )
    final_mask = np.zeros_like(refined)
    retained = 0
    removed = 0
    prob_arr = (
        np.asarray(probability_map, dtype=np.float32)
        if probability_map is not None
        else None
    )

    for comp_id in range(1, num_labels):
        area = int(stats[comp_id, cv2.CC_STAT_AREA])
        comp_mask = labels == comp_id
        keep = area >= min_component_pixels

        if not keep and prob_arr is not None and area >= high_confidence_min_pixels:
            if float(prob_arr[comp_mask].mean()) >= high_confidence_threshold:
                keep = True

        if keep:
            final_mask[comp_mask] = 1
            retained += 1
        else:
            removed += 1

    return MaskRefinementResult(
        cleaned_mask=final_mask,
        raw_pixel_count=raw_pixel_count,
        cleaned_pixel_count=int(final_mask.sum()),
        retained_components=retained,
        removed_components=removed,
    )
