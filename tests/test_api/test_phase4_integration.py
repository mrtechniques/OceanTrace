"""
Automated tests for OceanTrace Phase 4: End-to-End Integration,
Forensic Drift Analysis, Provider Readiness, and UI Asset Serving.
"""

from __future__ import annotations

import io
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.simulation.providers import (
    CopernicusCDSEProvider,
    LiveAISProvider,
    ProviderConfigurationError,
)

client = TestClient(app)


def test_forensic_drift_georeferenced():
    """Verify POST /api/forensics/analyze returns simulated trajectory and explicit disclaimers."""
    payload = {
        "spill_latitude": 24.812,
        "spill_longitude": 57.240,
        "detection_timestamp_utc": "2026-11-25T05:42:11Z",
        "spill_area_m2": 250000.0,
        "georeferenced": True,
        "hindcast_hours": 14,
    }
    res = client.post("/api/forensics/analyze", json=payload)
    assert res.status_code == 200
    data = res.json()

    assert data["drift_available"] is True
    assert data["is_simulated"] is True
    assert data["environmental_data_available"] is False
    assert "Not a scientifically validated" in data["simulation_disclaimer"]
    assert len(data["timesteps"]) == 8  # T-0h .. T-14h every 2h
    assert data["estimated_origin_lat"] is not None
    assert data["estimated_origin_lon"] is not None


def test_forensic_drift_unreferenced_marks_unavailable():
    """Verify unreferenced inputs explicitly mark drift unavailable without fabricating data."""
    payload = {
        "spill_latitude": None,
        "spill_longitude": None,
        "georeferenced": False,
    }
    res = client.post("/api/forensics/analyze", json=payload)
    assert res.status_code == 200
    data = res.json()

    assert data["drift_available"] is False
    assert data["timesteps"] == []
    assert data["unavailable_reason"] is not None


def test_provider_status_endpoint_labels_simulation_mode():
    """Verify GET /api/providers/status clearly distinguishes simulation vs live mode."""
    res = client.get("/api/providers/status")
    assert res.status_code == 200
    data = res.json()

    assert data["data_mode"] in ("simulation", "live")
    assert "satellite_provider" in data
    assert "ais_provider" in data
    assert "environmental_provider" in data
    assert data["satellite_provider"]["is_simulated"] is True
    assert data["ais_provider"]["is_simulated"] is True


def test_live_providers_raise_clear_error_without_credentials(monkeypatch):
    """Verify missing credentials raise ProviderConfigurationError instead of fabricating data."""
    monkeypatch.delenv("COPERNICUS_CDSE_CLIENT_ID", raising=False)
    monkeypatch.delenv("COPERNICUS_CDSE_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("AISSTREAM_API_KEY", raising=False)
    monkeypatch.delenv("SPIRE_AIS_API_KEY", raising=False)

    cdse = CopernicusCDSEProvider()
    assert cdse.is_configured is False
    with pytest.raises(ProviderConfigurationError):
        cdse.search_scenes(24.0, 56.0, 25.0, 58.0)

    ais = LiveAISProvider()
    assert ais.is_configured is False
    with pytest.raises(ProviderConfigurationError):
        ais.get_vessels_in_bbox(24.0, 56.0, 25.0, 58.0)


def test_cdse_provider_search_with_mocked_http(monkeypatch):
    """Verify CopernicusCDSEProvider parses OData response when credentials are provided."""
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_ID", "test-client")
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_SECRET", "test-secret")

    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "value": [
            {
                "Id": "cdse-scene-123",
                "Name": "S1A_IW_GRDH_MOCK",
                "OrbitDirection": "DESCENDING",
                "ContentDate": {"Start": "2026-11-25T05:42:11.000Z"},
            }
        ]
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client = MagicMock()
    mock_client.__enter__ = MagicMock(return_value=mock_client)
    mock_client.__exit__ = MagicMock(return_value=False)
    mock_client.get.return_value = mock_resp

    with patch("httpx.Client", return_value=mock_client):
        cdse = CopernicusCDSEProvider()
        scenes = cdse.search_scenes(24.0, 56.0, 25.0, 58.0)

    assert len(scenes) == 1
    assert scenes[0].scene_id == "cdse-scene-123"
    assert scenes[0].scene_name == "S1A_IW_GRDH_MOCK"


def test_end_to_end_satellite_predict_correlate_forensics_workflow():
    """
    Verify full Phase 4 workflow:
    Sentinel-1 scene search -> download -> U-Net /api/predict -> /api/correlation/correlate -> /api/forensics/analyze.
    """
    scenes_res = client.get("/api/satellite/scenes")
    assert scenes_res.status_code == 200
    scene = scenes_res.json()[0]

    dl_res = client.get(scene["download_url"])
    assert dl_res.status_code == 200

    pred_res = client.post(
        "/api/predict",
        files={"file": (f"{scene['scene_id']}.png", io.BytesIO(dl_res.content), "image/png")},
        data={"threshold": 0.5, "norm_method": "percentile"},
    )
    assert pred_res.status_code == 200
    pred = pred_res.json()
    assert pred["status"] == "completed"

    # Use scene center for correlation & forensic checks (since PNG lacks GeoTIFF CRS)
    lat, lon = scene["center"]
    corr_res = client.post(
        "/api/correlation/correlate",
        json={
            "spill_latitude": lat,
            "spill_longitude": lon,
            "spill_timestamp_utc": scene["acquisition_utc"],
            "search_radius_km": 50.0,
        },
    )
    assert corr_res.status_code == 200
    candidates = corr_res.json()
    assert len(candidates) > 0
    assert "circumstantial correlation" in candidates[0]["evidence_summary"]

    forensics_res = client.post(
        "/api/forensics/analyze",
        json={
            "spill_latitude": lat,
            "spill_longitude": lon,
            "detection_timestamp_utc": scene["acquisition_utc"],
            "georeferenced": True,
        },
    )
    assert forensics_res.status_code == 200
    assert forensics_res.json()["drift_available"] is True


def test_ui_static_assets_served():
    """Verify all integrated frontend pages and JS modules are served cleanly."""
    paths = [
        "/ui/index.html",
        "/ui/js/api.js",
        "/ui/js/app.js",
        "/ui/js/components/monitor.js",
        "/ui/js/components/forensics.js",
        "/ui/js/components/attribution.js",
        "/ui/js/components/dossierModal.js",
    ]
    for p in paths:
        res = client.get(p)
        assert res.status_code == 200, f"Failed to load {p}"
