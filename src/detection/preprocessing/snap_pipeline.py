"""
Production Sentinel-1 GRD Preprocessing Pipeline using ESA SNAP GPT (Graph Processing Tool).

Stages implemented in the SNAP XML Graph:
  1. Read (.SAFE / manifest.safe)
  2. Remove-GRD-Border-Noise
  3. ThermalNoiseRemoval
  4. Apply-Orbit-File
  5. Calibration (Sigma0 backscatter)
  6. Speckle-Filter (Refined Lee)
  7. Terrain-Correction (Range-Doppler, SRTM 3Sec, EPSG:4326)
  8. Write (GeoTIFF)

If ESA SNAP GPT is not installed, raises SNAPNotAvailableError rather than
silently falling back to uncalibrated imagery.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

logger = logging.getLogger(__name__)


class SNAPNotAvailableError(RuntimeError):
    """Raised when ESA SNAP GPT executable cannot be located."""


class SNAPProcessingError(RuntimeError):
    """Raised when SNAP GPT execution fails, times out, or produces invalid output."""


@dataclass
class SNAPProcessingConfig:
    """Configuration parameters for Sentinel-1 GRD preprocessing."""

    polarizations: List[str] = field(default_factory=lambda: ["VV", "VH"])
    speckle_filter: str = "Refined Lee"
    dem_name: str = "SRTM 3Sec"
    pixel_spacing_m: float = 10.0
    output_crs: str = "EPSG:4326"
    timeout_seconds: int = 1800
    snap_gpt_path: Optional[str] = None


@dataclass
class SafeArchiveMetadata:
    """Metadata extracted from a Sentinel-1 .SAFE or .zip product."""

    product_id: str
    platform: str
    product_type: str
    acquisition_utc: Optional[str]
    polarizations: List[str]
    safe_dir: Path


@dataclass
class SNAPProcessingResult:
    """Outputs and provenance from a completed SNAP GRD preprocessing run."""

    geotiff_path: Path
    metadata_path: Path
    graph_xml_path: Path
    safe_metadata: SafeArchiveMetadata
    crs: str
    transform: List[float]
    dimensions: tuple[int, int]
    bands: int
    nodata: Optional[float]
    snap_logs: str


def find_snap_gpt(explicit_path: Optional[str] = None) -> Optional[Path]:
    """Locate ESA SNAP 'gpt' executable from explicit path, env var, PATH, or common install dirs."""
    candidates: List[Path] = []
    if explicit_path:
        candidates.append(Path(explicit_path))
    env_path = os.getenv("SNAP_GPT_PATH", "").strip()
    if env_path:
        candidates.append(Path(env_path))

    which_gpt = shutil.which("gpt") or shutil.which("gpt.exe")
    if which_gpt:
        candidates.append(Path(which_gpt))

    candidates.extend(
        [
            Path(r"C:\Program Files\esa-snap\bin\gpt.exe"),
            Path(r"C:\Program Files\snap\bin\gpt.exe"),
            Path(r"D:\Program Files\esa-snap\bin\gpt.exe"),
            Path("/usr/local/snap/bin/gpt"),
            Path("/opt/snap/bin/gpt"),
        ]
    )

    for c in candidates:
        if c.exists() and c.is_file():
            return c
    return None


def get_snap_status(explicit_path: Optional[str] = None) -> Dict[str, Any]:
    """Report whether ESA SNAP GPT is installed and available."""
    gpt = find_snap_gpt(explicit_path)
    return {
        "snap_available": gpt is not None,
        "gpt_path": str(gpt) if gpt else None,
        "install_hint": (
            "Install ESA SNAP (https://step.esa.int/main/download/snap-download/) "
            "and ensure 'gpt' is on PATH or set SNAP_GPT_PATH."
        )
        if gpt is None
        else None,
    }


def extract_safe_metadata(product_path: Union[str, Path], extract_dir: Path) -> SafeArchiveMetadata:
    """
    Validate and extract (if .zip) a Sentinel-1 SAFE archive, inspecting
    manifest.safe and measurement TIFFs for platform, product type, and polarizations.
    """
    path = Path(product_path)
    if not path.exists():
        raise FileNotFoundError(f"Sentinel-1 product not found: {path}")

    if path.is_file() and path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(path, "r") as zf:
                zf.extractall(extract_dir)
        except zipfile.BadZipFile as exc:
            raise SNAPProcessingError(f"Corrupt Sentinel-1 ZIP archive: {exc}") from exc

        safe_dirs = [p for p in extract_dir.iterdir() if p.is_dir() and p.name.endswith(".SAFE")]
        if not safe_dirs:
            raise SNAPProcessingError("No .SAFE directory found inside Sentinel-1 ZIP archive.")
        safe_dir = safe_dirs[0]
    elif path.is_dir() and path.name.endswith(".SAFE"):
        safe_dir = path
    else:
        raise SNAPProcessingError(
            f"Unsupported Sentinel-1 product format '{path.name}'. Expected .SAFE directory or .zip archive."
        )

    manifest = safe_dir / "manifest.safe"
    if not manifest.exists():
        raise SNAPProcessingError(f"Missing manifest.safe in {safe_dir}")

    # Parse measurement filenames for available polarizations
    meas_dir = safe_dir / "measurement"
    polarizations: List[str] = []
    if meas_dir.exists():
        for tif in sorted(meas_dir.glob("*.tif*")):
            name_l = tif.name.lower()
            for pol in ("vv", "vh", "hh", "hv"):
                if f"-{pol}-" in name_l and pol.upper() not in polarizations:
                    polarizations.append(pol.upper())

    if not polarizations:
        raise SNAPProcessingError(f"No polarization measurement TIFFs found in {safe_dir / 'measurement'}")

    prod_id = safe_dir.stem
    platform = "Sentinel-1A" if prod_id.upper().startswith("S1A") else (
        "Sentinel-1B" if prod_id.upper().startswith("S1B") else "Sentinel-1"
    )
    product_type = "GRD" if "GRD" in prod_id.upper() else "UNKNOWN"

    # Attempt to parse startTime from manifest.safe XML
    acq_utc: Optional[str] = None
    try:
        tree = ET.parse(manifest)
        for elem in tree.iter():
            if elem.tag.endswith("startTime") and elem.text:
                acq_utc = elem.text.strip()
                break
    except Exception:
        pass

    return SafeArchiveMetadata(
        product_id=prod_id,
        platform=platform,
        product_type=product_type,
        acquisition_utc=acq_utc,
        polarizations=polarizations,
        safe_dir=safe_dir,
    )


def build_s1_grd_graph_xml(
    input_manifest: Path,
    output_geotiff: Path,
    config: SNAPProcessingConfig,
) -> str:
    """
    Generate an ESA SNAP GPT XML graph for Sentinel-1 GRD -> Terrain-Corrected Sigma0 GeoTIFF.
    """
    pol_str = ",".join(config.polarizations)
    source_bands = ",".join(f"Sigma0_{p}" for p in config.polarizations)

    return f"""<graph id="OceanTrace_S1_GRD_Preprocessing">
  <version>1.0</version>
  <node id="Read">
    <operator>Read</operator>
    <sources/>
    <parameters class="com.bc.ceres.binding.dom.XppDomElement">
      <file>{input_manifest}</file>
    </parameters>
  </node>
  <node id="Remove-GRD-Border-Noise">
    <operator>Remove-GRD-Border-Noise</operator>
    <sources>
      <sourceProduct refid="Read"/>
    </sources>
    <parameters class="com.bc.ceres.binding.dom.XppDomElement">
      <selectedPolarisations>{pol_str}</selectedPolarisations>
      <borderLimit>500</borderLimit>
      <trimThreshold>0.5</trimThreshold>
    </parameters>
  </node>
  <node id="ThermalNoiseRemoval">
    <operator>ThermalNoiseRemoval</operator>
    <sources>
      <sourceProduct refid="Remove-GRD-Border-Noise"/>
    </sources>
    <parameters class="com.bc.ceres.binding.dom.XppDomElement">
      <selectedPolarisations>{pol_str}</selectedPolarisations>
      <removeThermalNoise>true</removeThermalNoise>
    </parameters>
  </node>
  <node id="Apply-Orbit-File">
    <operator>Apply-Orbit-File</operator>
    <sources>
      <sourceProduct refid="ThermalNoiseRemoval"/>
    </sources>
    <parameters class="com.bc.ceres.binding.dom.XppDomElement">
      <orbitType>Sentinel Precise (Auto Download)</orbitType>
      <polyDegree>3</polyDegree>
      <continueOnFail>true</continueOnFail>
    </parameters>
  </node>
  <node id="Calibration">
    <operator>Calibration</operator>
    <sources>
      <sourceProduct refid="Apply-Orbit-File"/>
    </sources>
    <parameters class="com.bc.ceres.binding.dom.XppDomElement">
      <sourceBands/>
      <auxFile>Product Auxiliary File</auxFile>
      <selectedPolarisations>{pol_str}</selectedPolarisations>
      <outputImageInComplex>false</outputImageInComplex>
      <outputImageScaleInDb>false</outputImageScaleInDb>
      <createGammaBand>false</createGammaBand>
      <createBetaBand>false</createBetaBand>
      <outputSigmaBand>true</outputSigmaBand>
      <outputGammaBand>false</outputGammaBand>
      <outputBetaBand>false</outputBetaBand>
    </parameters>
  </node>
  <node id="Speckle-Filter">
    <operator>Speckle-Filter</operator>
    <sources>
      <sourceProduct refid="Calibration"/>
    </sources>
    <parameters class="com.bc.ceres.binding.dom.XppDomElement">
      <sourceBands>{source_bands}</sourceBands>
      <filter>{config.speckle_filter}</filter>
      <filterSizeX>7</filterSizeX>
      <filterSizeY>7</filterSizeY>
    </parameters>
  </node>
  <node id="Terrain-Correction">
    <operator>Terrain-Correction</operator>
    <sources>
      <sourceProduct refid="Speckle-Filter"/>
    </sources>
    <parameters class="com.bc.ceres.binding.dom.XppDomElement">
      <sourceBands>{source_bands}</sourceBands>
      <demName>{config.dem_name}</demName>
      <demResamplingMethod>BILINEAR_INTERPOLATION</demResamplingMethod>
      <imgResamplingMethod>BILINEAR_INTERPOLATION</imgResamplingMethod>
      <pixelSpacingInMeter>{config.pixel_spacing_m}</pixelSpacingInMeter>
      <mapProjection>{config.output_crs}</mapProjection>
      <nodataValueAtSea>false</nodataValueAtSea>
      <saveSelectedSourceBand>true</saveSelectedSourceBand>
    </parameters>
  </node>
  <node id="Write">
    <operator>Write</operator>
    <sources>
      <sourceProduct refid="Terrain-Correction"/>
    </sources>
    <parameters class="com.bc.ceres.binding.dom.XppDomElement">
      <file>{output_geotiff}</file>
      <formatName>GeoTIFF-BigTIFF</formatName>
    </parameters>
  </node>
</graph>
"""


def process_sentinel1_grd(
    product_path: Union[str, Path],
    output_dir: Union[str, Path],
    config: Optional[SNAPProcessingConfig] = None,
) -> SNAPProcessingResult:
    """
    Execute the full ESA SNAP GPT preprocessing chain on a Sentinel-1 GRD product
    (.zip or .SAFE), producing a georeferenced Sigma0 GeoTIFF and provenance metadata.
    """
    cfg = config or SNAPProcessingConfig()
    gpt_exe = find_snap_gpt(cfg.snap_gpt_path)
    if gpt_exe is None:
        raise SNAPNotAvailableError(
            "ESA SNAP GPT executable not found. Install ESA SNAP and set SNAP_GPT_PATH "
            "or add SNAP's bin/ directory to PATH. Cannot process raw Sentinel-1 GRD products without SNAP."
        )

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="oceantrace_snap_") as tmp:
        tmp_path = Path(tmp)
        safe_meta = extract_safe_metadata(product_path, tmp_path / "extracted")

        # Filter requested polarizations to those actually present in product
        active_pols = [p for p in cfg.polarizations if p in safe_meta.polarizations]
        if not active_pols:
            active_pols = safe_meta.polarizations[:1]
        run_cfg = SNAPProcessingConfig(
            polarizations=active_pols,
            speckle_filter=cfg.speckle_filter,
            dem_name=cfg.dem_name,
            pixel_spacing_m=cfg.pixel_spacing_m,
            output_crs=cfg.output_crs,
            timeout_seconds=cfg.timeout_seconds,
            snap_gpt_path=str(gpt_exe),
        )

        out_tif = out_dir / f"{safe_meta.product_id}_sigma0.tif"
        graph_xml_path = out_dir / f"{safe_meta.product_id}_graph.xml"
        graph_xml = build_s1_grd_graph_xml(
            input_manifest=safe_meta.safe_dir / "manifest.safe",
            output_geotiff=out_tif,
            config=run_cfg,
        )
        graph_xml_path.write_text(graph_xml, encoding="utf-8")

        try:
            proc = subprocess.run(
                [str(gpt_exe), str(graph_xml_path)],
                capture_output=True,
                text=True,
                timeout=run_cfg.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise SNAPProcessingError(
                f"ESA SNAP GPT timed out after {run_cfg.timeout_seconds}s on {safe_meta.product_id}."
            ) from exc

        logs = (proc.stdout or "") + "\n" + (proc.stderr or "")
        if proc.returncode != 0:
            raise SNAPProcessingError(
                f"ESA SNAP GPT failed (exit code {proc.returncode}): {logs.strip()[:1000]}"
            )

        if not out_tif.exists() or out_tif.stat().st_size == 0:
            raise SNAPProcessingError(
                f"SNAP GPT finished but did not produce output GeoTIFF: {out_tif}"
            )

        # Validate generated GeoTIFF with rasterio
        import rasterio
        with rasterio.open(out_tif) as src:
            if not src.crs or not src.transform or src.transform.a == 0 or src.transform.e == 0:
                raise SNAPProcessingError("SNAP output GeoTIFF is missing valid CRS or geotransform.")
            crs_str = str(src.crs)
            transform_list = list(src.transform)[:6]
            dims = (src.height, src.width)
            bands = src.count
            nodata = float(src.nodata) if src.nodata is not None else None

        meta_path = out_dir / f"{safe_meta.product_id}_sigma0.metadata.json"
        meta_path.write_text(
            json.dumps(
                {
                    "product_id": safe_meta.product_id,
                    "platform": safe_meta.platform,
                    "product_type": safe_meta.product_type,
                    "acquisition_utc": safe_meta.acquisition_utc,
                    "polarizations": active_pols,
                    "crs": crs_str,
                    "transform": transform_list,
                    "dimensions": list(dims),
                    "bands": bands,
                    "nodata": nodata,
                    "speckle_filter": run_cfg.speckle_filter,
                    "dem": run_cfg.dem_name,
                    "pixel_spacing_m": run_cfg.pixel_spacing_m,
                    "processed_utc": datetime.now(timezone.utc).isoformat(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        return SNAPProcessingResult(
            geotiff_path=out_tif,
            metadata_path=meta_path,
            graph_xml_path=graph_xml_path,
            safe_metadata=safe_meta,
            crs=crs_str,
            transform=transform_list,
            dimensions=dims,
            bands=bands,
            nodata=nodata,
            snap_logs=logs,
        )
