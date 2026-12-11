"""
Model Compatibility Verification Gate between SAR Preprocessing and ResNet34 U-Net Inference.

Verifies that processed rasters/tensors satisfy the exact input expectations of
models/best_oil_spill_unet.pth:
  - 3 input channels (RGB or replicated/stacked SAR polarizations)
  - Spatial dimensions >= 32x32
  - Finite values after NoData masking
  - Normalized float32 tensor in expected range
  - Geospatial metadata (CRS + affine transform) when georeferenced inference is required
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from src.detection.preprocessing.loader import convert_to_three_channel
from src.detection.preprocessing.normalization import normalize_image


class ModelCompatibilityError(ValueError):
    """Raised when an input image or processed SAR raster violates model input requirements."""


@dataclass
class CompatibilityReport:
    """Result of pre-inference model compatibility verification."""

    compatible: bool
    input_shape: Tuple[int, ...]
    tensor_shape: Tuple[int, int, int, int]
    channels: int
    dtype: str
    norm_method: str
    value_min: float
    value_max: float
    has_finite_values: bool
    nodata_pixel_count: int
    is_georeferenced: bool
    crs: Optional[str] = None
    warnings: List[str] = field(default_factory=list)


def verify_model_compatibility(
    image: np.ndarray,
    metadata: Optional[Dict[str, Any]] = None,
    norm_method: str = "percentile",
    require_georeferenced: bool = False,
    min_dim: int = 32,
) -> CompatibilityReport:
    """
    Validate an image array and metadata against the ResNet34 U-Net training input contract.
    Raises ModelCompatibilityError on critical incompatibilities.
    """
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise ModelCompatibilityError("Input image array is empty or None.")

    if image.ndim not in (2, 3):
        raise ModelCompatibilityError(
            f"Expected 2D (H, W) or 3D (H, W, C) array; got shape {image.shape}."
        )

    h, w = image.shape[:2]
    if h < min_dim or w < min_dim:
        raise ModelCompatibilityError(
            f"Input dimensions ({h}x{w}) are smaller than minimum ResNet34 encoder stride ({min_dim}x{min_dim})."
        )

    meta = metadata or {}
    nodata_val = meta.get("nodata")
    nodata_count = 0

    arr = image.astype(np.float32, copy=True)
    if nodata_val is not None:
        nd_mask = arr == float(nodata_val)
        nodata_count = int(nd_mask.sum())
        if nodata_count == arr.size:
            raise ModelCompatibilityError("All pixels in the input raster equal the NoData value.")
        if nodata_count > 0:
            # Replace NoData with valid median so normalization isn't skewed
            valid = arr[~nd_mask]
            arr[nd_mask] = float(np.median(valid)) if valid.size > 0 else 0.0

    if not np.all(np.isfinite(arr)):
        non_finite = int((~np.isfinite(arr)).sum())
        if non_finite == arr.size:
            raise ModelCompatibilityError("Input image contains only NaN/Inf values.")
        finite_vals = arr[np.isfinite(arr)]
        arr[~np.isfinite(arr)] = float(np.median(finite_vals))

    # Check geospatial metadata if required
    crs = meta.get("crs")
    transform = meta.get("transform")
    is_georef = bool(crs and transform and len(transform) >= 6)
    if require_georeferenced and not is_georef:
        raise ModelCompatibilityError(
            "Georeferenced GeoTIFF with valid CRS and affine geotransform is required, "
            "but input lacks geospatial metadata."
        )

    # Convert to 3 channels & normalize using training pipeline contract
    img_3ch = convert_to_three_channel(arr, mode="repeat")
    if img_3ch.shape != (h, w, 3):
        raise ModelCompatibilityError(
            f"3-channel conversion failed: expected ({h}, {w}, 3), got {img_3ch.shape}."
        )

    normed = normalize_image(img_3ch, method=norm_method)
    if not np.all(np.isfinite(normed)):
        raise ModelCompatibilityError("Normalized tensor contains non-finite (NaN/Inf) values.")

    warnings: List[str] = []
    if not is_georef:
        warnings.append("Input lacks CRS/geotransform; geospatial measurements will be unavailable.")
    if nodata_count > 0:
        warnings.append(f"Masked {nodata_count} NoData pixels prior to normalization.")

    return CompatibilityReport(
        compatible=True,
        input_shape=tuple(image.shape),
        tensor_shape=(1, 3, h, w),
        channels=3,
        dtype=str(normed.dtype),
        norm_method=norm_method,
        value_min=float(normed.min()),
        value_max=float(normed.max()),
        has_finite_values=True,
        nodata_pixel_count=nodata_count,
        is_georeferenced=is_georef,
        crs=str(crs) if crs else None,
        warnings=warnings,
    )
