"""
Postprocessing sub-package: morphological mask refinement, polygon extraction,
and CRS-aware geodesic property calculation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence, Union

import numpy as np
from rasterio.transform import Affine

from src.detection.postprocessing.geo_properties import (
    GeospatialAnalysisResult,
    extract_geospatial_features,
)
from src.detection.postprocessing.mask_refine import (
    MaskRefinementResult,
    clean_binary_mask,
)


@dataclass
class PostprocessingResult:
    """Combined morphological refinement and geospatial feature output."""

    refinement: MaskRefinementResult
    geospatial: GeospatialAnalysisResult


def postprocess_prediction(
    binary_mask: np.ndarray,
    probability_map: Optional[np.ndarray] = None,
    crs: Optional[str] = None,
    transform: Optional[Union[Affine, Sequence[float]]] = None,
    min_component_pixels: int = 25,
    opening_kernel_size: int = 3,
    closing_kernel_size: int = 5,
) -> PostprocessingResult:
    """Run full morphological cleanup and geospatial feature extraction."""
    refinement = clean_binary_mask(
        binary_mask=binary_mask,
        min_component_pixels=min_component_pixels,
        opening_kernel_size=opening_kernel_size,
        closing_kernel_size=closing_kernel_size,
        probability_map=probability_map,
    )
    geospatial = extract_geospatial_features(
        binary_mask=refinement.cleaned_mask,
        crs=crs,
        transform=transform,
    )
    return PostprocessingResult(refinement=refinement, geospatial=geospatial)


__all__ = [
    "MaskRefinementResult",
    "GeospatialAnalysisResult",
    "PostprocessingResult",
    "clean_binary_mask",
    "extract_geospatial_features",
    "postprocess_prediction",
]
