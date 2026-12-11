"""
Automated tests for OceanTrace Phase 6:
  - ESA SNAP GPT pipeline (SAFE inspection, XML graph, mocked execution, failures/timeouts)
  - Model compatibility verification gate
  - Scientific evaluation framework & metrics
  - Provider-independent AIS abstraction & migration
"""

from __future__ import annotations

import io
import json
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from PIL import Image
from rasterio.transform import from_origin

from src.api.main import app
from src.detection.evaluation import evaluate_predictions_against_masks
from src.detection.preprocessing.model_compatibility import (
    ModelCompatibilityError,
    verify_model_compatibility,
)
from src.detection.preprocessing.snap_pipeline import (
    SNAPNotAvailableError,
    SNAPProcessingConfig,
    SNAPProcessingError,
    build_s1_grd_graph_xml,
    extract_safe_metadata,
    get_snap_status,
    process_sentinel1_grd,
)
from src.simulation.ais_base import AISProviderBase, CommercialAISAdapter
from src.simulation.correlation import VesselCorrelationEngine
from src.simulation.models import VesselAISData
from src.simulation.providers import ProviderManager

client = TestClient(app)


def _create_fake_safe_zip(zip_path: Path) -> None:
    manifest_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <xfdu:XFDU xmlns:xfdu="urn:ccsds:schema:xfdu:1">
      <metadataSection>
        <metadataObject ID="acquisitionPeriod">
          <metadataWrap><xmlData><safe:acquisitionPeriod xmlns:safe="http://www.esa.int/safe/sentinel-1.0">
            <safe:startTime>2026-11-25T05:42:11.000000Z</safe:startTime>
          </safe:acquisitionPeriod></xmlData></metadataWrap>
        </metadataObject>
      </metadataSection>
    </xfdu:XFDU>"""
    safe_root = "S1A_IW_GRDH_1SDV_20261125T054211.SAFE"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(f"{safe_root}/manifest.safe", manifest_xml)
        zf.writestr(f"{safe_root}/measurement/s1a-iw-grd-vv-001.tiff", b"dummy")
        zf.writestr(f"{safe_root}/measurement/s1a-iw-grd-vh-002.tiff", b"dummy")


# ---------------------------------------------------------------------------
# 1. SNAP Pipeline: SAFE inspection, XML graph, failure & timeout handling
# ---------------------------------------------------------------------------


def test_safe_archive_inspection_and_polarization_extraction(tmp_path: Path):
    zip_path = tmp_path / "S1A_IW_GRDH_1SDV_20261125T054211.zip"
    _create_fake_safe_zip(zip_path)

    meta = extract_safe_metadata(zip_path, tmp_path / "out")
    assert meta.platform == "Sentinel-1A"
    assert meta.product_type == "GRD"
    assert meta.acquisition_utc == "2026-11-25T05:42:11.000000Z"
    assert "VV" in meta.polarizations and "VH" in meta.polarizations


def test_snap_xml_graph_generation_contains_all_stages(tmp_path: Path):
    cfg = SNAPProcessingConfig(polarizations=["VV", "VH"], speckle_filter="Refined Lee")
    xml_str = build_s1_grd_graph_xml(
        input_manifest=tmp_path / "manifest.safe",
        output_geotiff=tmp_path / "out.tif",
        config=cfg,
    )
    root = ET.fromstring(xml_str)
    node_ids = [n.attrib["id"] for n in root.findall("node")]
    assert node_ids == [
        "Read",
        "Remove-GRD-Border-Noise",
        "ThermalNoiseRemoval",
        "Apply-Orbit-File",
        "Calibration",
        "Speckle-Filter",
        "Terrain-Correction",
        "Write",
    ]


def test_snap_missing_raises_clear_error(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("SNAP_GPT_PATH", raising=False)
    with patch("src.detection.preprocessing.snap_pipeline.find_snap_gpt", return_value=None):
        status = get_snap_status()
        assert status["snap_available"] is False
        assert "Install ESA SNAP" in status["install_hint"]

        zip_path = tmp_path / "S1A_IW_GRDH_1SDV_20261125T054211.zip"
        _create_fake_safe_zip(zip_path)
        with pytest.raises(SNAPNotAvailableError):
            process_sentinel1_grd(zip_path, tmp_path / "out")


def test_snap_mocked_execution_success_and_geotiff_preservation(tmp_path: Path):
    zip_path = tmp_path / "S1A_IW_GRDH_1SDV_20261125T054211.zip"
    _create_fake_safe_zip(zip_path)
    out_dir = tmp_path / "snap_out"
    fake_gpt = tmp_path / "gpt.exe"
    fake_gpt.write_text("mock", encoding="utf-8")

    def fake_run(cmd, capture_output, text, timeout, check):
        # Write a valid georeferenced GeoTIFF where SNAP Write node expects it
        tif_path = out_dir / "S1A_IW_GRDH_1SDV_20261125T054211_sigma0.tif"
        arr = np.full((2, 64, 64), 0.05, dtype=np.float32)
        with rasterio.open(
            tif_path, "w", driver="GTiff", height=64, width=64, count=2, dtype="float32",
            crs="EPSG:4326", transform=from_origin(57.0, 25.0, 0.0001, 0.0001), nodata=-9999.0,
        ) as dst:
            dst.write(arr)
        return subprocess.CompletedProcess(cmd, 0, stdout="SNAP OK", stderr="")

    with patch("src.detection.preprocessing.snap_pipeline.find_snap_gpt", return_value=fake_gpt):
        with patch("subprocess.run", side_effect=fake_run):
            res = process_sentinel1_grd(zip_path, out_dir)

    assert res.geotiff_path.exists()
    assert res.metadata_path.exists()
    assert res.crs == "EPSG:4326"
    assert res.bands == 2
    assert res.nodata == -9999.0


def test_snap_failure_and_timeout_handling(tmp_path: Path):
    zip_path = tmp_path / "S1A_IW_GRDH_1SDV_20261125T054211.zip"
    _create_fake_safe_zip(zip_path)
    fake_gpt = tmp_path / "gpt.exe"
    fake_gpt.write_text("mock", encoding="utf-8")

    with patch("src.detection.preprocessing.snap_pipeline.find_snap_gpt", return_value=fake_gpt):
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, stdout="", stderr="OutOfMemory")):
            with pytest.raises(SNAPProcessingError, match="exit code 1"):
                process_sentinel1_grd(zip_path, tmp_path / "fail")

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="gpt", timeout=5)):
            with pytest.raises(SNAPProcessingError, match="timed out"):
                process_sentinel1_grd(zip_path, tmp_path / "timeout")


# ---------------------------------------------------------------------------
# 2. Model Compatibility Verification Gate
# ---------------------------------------------------------------------------


def test_model_compatibility_gate_valid_nodata_and_rejections():
    # Valid 1-channel SAR with partial NoData
    arr = np.full((64, 64), 0.15, dtype=np.float32)
    arr[0:4, 0:4] = -9999.0
    rep = verify_model_compatibility(
        arr,
        metadata={"crs": "EPSG:4326", "transform": [0.0001, 0, 57.0, 0, -0.0001, 25.0], "nodata": -9999.0},
        require_georeferenced=True,
    )
    assert rep.compatible is True
    assert rep.tensor_shape == (1, 3, 64, 64)
    assert rep.nodata_pixel_count == 16
    assert rep.is_georeferenced is True

    # Reject all-NoData
    all_nd = np.full((64, 64), -9999.0, dtype=np.float32)
    with pytest.raises(ModelCompatibilityError, match="NoData"):
        verify_model_compatibility(all_nd, metadata={"nodata": -9999.0})

    # Reject dimensions < 32
    tiny = np.zeros((16, 16, 3), dtype=np.uint8)
    with pytest.raises(ModelCompatibilityError, match="smaller than minimum"):
        verify_model_compatibility(tiny)

    # Reject missing CRS when georeferencing required
    with pytest.raises(ModelCompatibilityError, match="Georeferenced GeoTIFF"):
        verify_model_compatibility(np.zeros((64, 64, 3), dtype=np.uint8), require_georeferenced=True)


def test_api_predict_rejects_incompatible_tiny_image():
    buf = io.BytesIO()
    Image.fromarray(np.zeros((16, 16, 3), dtype=np.uint8)).save(buf, format="PNG")
    buf.seek(0)
    res = client.post("/api/predict", files={"file": ("tiny.png", buf, "image/png")})
    assert res.status_code == 400
    assert "compatibility check failed" in res.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 3. Scientific Evaluation Metrics
# ---------------------------------------------------------------------------


def test_scientific_evaluation_metrics_calculation():
    gt = np.zeros((10, 10), dtype=np.uint8)
    gt[0:5, 0:5] = 1  # 25 positive, 75 negative

    prob = np.full((10, 10), 0.1, dtype=np.float32)
    prob[0:4, 0:5] = 0.9  # 20 TP, 5 FN
    prob[9, 0:5] = 0.8    # 5 FP, 70 TN

    report = evaluate_predictions_against_masks(
        probability_maps=[prob],
        ground_truth_masks=[gt],
        scene_ids=["S1A_TEST"],
        polarizations=["VV"],
        threshold=0.5,
        evaluation_type="synthetic_fixture",
        dataset_name="Unit Test Fixture",
    )

    assert report.precision == pytest.approx(20 / 25, rel=1e-4)
    assert report.recall == pytest.approx(20 / 25, rel=1e-4)
    assert report.specificity == pytest.approx(70 / 75, rel=1e-4)
    assert report.false_positive_rate == pytest.approx(5 / 75, rel=1e-4)
    assert report.false_negative_rate == pytest.approx(5 / 25, rel=1e-4)
    assert report.global_dice == pytest.approx(2 * 20 / (40 + 5 + 5), rel=1e-4)
    assert report.global_iou == pytest.approx(20 / 30, rel=1e-4)
    assert report.roc_auc is not None and report.roc_auc > 0.8


# ---------------------------------------------------------------------------
# 4. AIS Provider Abstraction & Migration
# ---------------------------------------------------------------------------


def test_ais_provider_migration_to_commercial_adapter(monkeypatch):
    monkeypatch.setenv("OCEANTRACE_DATA_MODE", "live")
    monkeypatch.setenv("OCEANTRACE_AIS_PROVIDER", "commercial")
    monkeypatch.setenv("COMMERCIAL_AIS_PROVIDER_NAME", "spire")
    monkeypatch.setenv("COMMERCIAL_AIS_API_URL", "https://api.example-ais.test")
    monkeypatch.setenv("COMMERCIAL_AIS_API_KEY", "dummy-key")
    ProviderManager.reset_instance()

    pm = ProviderManager.get_instance()
    provider = pm.get_ais_provider()
    assert isinstance(provider, AISProviderBase)
    assert isinstance(provider, CommercialAISAdapter)
    assert provider.provider_name == "spire"

    # Inject a vessel via mocked commercial search and verify correlation engine works unchanged
    sample_vessel = VesselAISData(
        mmsi="123456789",
        vessel_name="M/V SPIRE TEST",
        vessel_type="Cargo",
        latitude=24.81,
        longitude=57.24,
        speed_knots=10.0,
        heading_deg=120.0,
        timestamp_utc="2026-11-25T05:30:00Z",
        ais_status="Live Broadcast",
        data_source="spire",
    )
    mock_resp = MagicMock()
    mock_resp.json.return_value = [sample_vessel.model_dump()]
    mock_resp.raise_for_status = MagicMock()

    mock_http = MagicMock()
    mock_http.__enter__ = MagicMock(return_value=mock_http)
    mock_http.__exit__ = MagicMock(return_value=False)
    mock_http.get.return_value = mock_resp

    with patch("httpx.Client", return_value=mock_http):
        vessels = provider.search_vessels_in_bbox(24.0, 56.0, 26.0, 58.0)
    assert len(vessels) == 1

    engine = VesselCorrelationEngine(ais_provider=provider)
    candidates = engine.correlate_spill(24.812, 57.240, "2026-11-25T05:42:11Z")
    assert len(candidates) == 1
    assert candidates[0].vessel_name == "M/V SPIRE TEST"
    assert candidates[0].data_source == "spire"
    ProviderManager.reset_instance()
