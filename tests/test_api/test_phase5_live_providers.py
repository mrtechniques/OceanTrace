"""
Automated tests for OceanTrace Phase 5: Live Satellite (Copernicus CDSE) &
Live AIS (AISStream) Providers, SAR Product Validation, and Provider Management.
All external HTTP/WebSocket calls are mocked; no real API credentials required.
"""

from __future__ import annotations

import asyncio
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from PIL import Image
from rasterio.transform import from_origin

from src.api.main import app
from src.detection.preprocessing.sar_validator import validate_sar_product
from src.simulation.ais import LiveAISProvider
from src.simulation.providers import ProviderManager
from src.simulation.satellite import (
    CopernicusAPIError,
    CopernicusCDSEProvider,
    ProviderConfigurationError,
)

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_provider_manager(monkeypatch):
    monkeypatch.setenv("OCEANTRACE_DATA_MODE", "simulation")
    ProviderManager.reset_instance()
    yield
    ProviderManager.reset_instance()


# ---------------------------------------------------------------------------
# 1. Copernicus CDSE Authentication, Search, & Streaming Download
# ---------------------------------------------------------------------------


def test_cdse_authentication_success_and_caching(monkeypatch):
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_ID", "cdse-id")
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_SECRET", "super-secret-value")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"access_token": "jwt-token-xyz", "expires_in": 600}
    mock_resp.raise_for_status = MagicMock()

    mock_http = MagicMock()
    mock_http.__enter__ = MagicMock(return_value=mock_http)
    mock_http.__exit__ = MagicMock(return_value=False)
    mock_http.post.return_value = mock_resp

    with patch("httpx.Client", return_value=mock_http):
        provider = CopernicusCDSEProvider()
        t1 = provider.authenticate()
        t2 = provider.authenticate()

    assert t1 == "jwt-token-xyz"
    assert t2 == "jwt-token-xyz"
    assert mock_http.post.call_count == 1  # Cached
    status = provider.get_status()
    assert status["authenticated"] is True
    assert "super-secret-value" not in json.dumps(status)
    assert "jwt-token-xyz" not in json.dumps(status)


def test_cdse_authentication_rejected_raises_api_error(monkeypatch):
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_ID", "bad-id")
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_SECRET", "bad-secret")

    mock_resp = MagicMock()
    mock_resp.status_code = 401

    mock_http = MagicMock()
    mock_http.__enter__ = MagicMock(return_value=mock_http)
    mock_http.__exit__ = MagicMock(return_value=False)
    mock_http.post.return_value = mock_resp

    with patch("httpx.Client", return_value=mock_http):
        provider = CopernicusCDSEProvider()
        with pytest.raises(CopernicusAPIError) as exc_info:
            provider.authenticate()
        assert exc_info.value.status_code == 401
        assert provider.authenticated is False


def test_cdse_catalogue_search_extracts_metadata_and_footprint(monkeypatch):
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_ID", "id")
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_SECRET", "secret")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "value": [
            {
                "Id": "prod-uuid-001",
                "Name": "S1A_IW_GRDH_1SDV_20261125T054211.SAFE",
                "ContentDate": {"Start": "2026-11-25T05:42:11.000Z"},
                "GeoFootprint": {
                    "type": "Polygon",
                    "coordinates": [[[56.5, 24.2], [58.0, 24.2], [58.0, 25.4], [56.5, 25.4], [56.5, 24.2]]],
                },
                "Attributes": [
                    {"Name": "platformShortName", "Value": "SENTINEL-1"},
                    {"Name": "platformSerialIdentifier", "Value": "A"},
                    {"Name": "instrumentShortName", "Value": "C-SAR"},
                    {"Name": "productType", "Value": "GRD"},
                    {"Name": "polarisationChannels", "Value": "VV&VH"},
                    {"Name": "orbitDirection", "Value": "DESCENDING"},
                    {"Name": "relativeOrbitNumber", "Value": 142},
                ],
            }
        ]
    }
    mock_resp.raise_for_status = MagicMock()

    mock_http = MagicMock()
    mock_http.__enter__ = MagicMock(return_value=mock_http)
    mock_http.__exit__ = MagicMock(return_value=False)
    mock_http.get.return_value = mock_resp

    with patch("httpx.Client", return_value=mock_http):
        provider = CopernicusCDSEProvider()
        scenes = provider.search_scenes(24.0, 56.0, 25.6, 58.2, start_date="2026-11-20", end_date="2026-11-26")

    assert len(scenes) == 1
    s = scenes[0]
    assert s.scene_id == "prod-uuid-001"
    assert s.data_source == "copernicus_cdse"
    assert s.bounds == [[24.2, 56.5], [25.4, 58.0]]
    assert s.is_compatible_unet is True
    assert "142" in s.orbit


def test_cdse_streaming_product_download_with_401_refresh(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_ID", "id")
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_SECRET", "secret")

    provider = CopernicusCDSEProvider(download_dir=tmp_path)
    provider._access_token = "expired-token"
    provider._token_expires_at = 9e12

    # First stream call returns 401; second succeeds with 2 chunks
    resp_401 = MagicMock()
    resp_401.status_code = 401
    stream_cm_401 = MagicMock()
    stream_cm_401.__enter__ = MagicMock(return_value=resp_401)
    stream_cm_401.__exit__ = MagicMock(return_value=False)

    resp_200 = MagicMock()
    resp_200.status_code = 200
    resp_200.headers = {"Content-Length": "10"}
    resp_200.iter_bytes.return_value = [b"chunk1", b"chk2"]
    resp_200.raise_for_status = MagicMock()
    stream_cm_200 = MagicMock()
    stream_cm_200.__enter__ = MagicMock(return_value=resp_200)
    stream_cm_200.__exit__ = MagicMock(return_value=False)

    token_resp = MagicMock()
    token_resp.status_code = 200
    token_resp.json.return_value = {"access_token": "fresh-token", "expires_in": 600}
    token_resp.raise_for_status = MagicMock()

    mock_http = MagicMock()
    mock_http.__enter__ = MagicMock(return_value=mock_http)
    mock_http.__exit__ = MagicMock(return_value=False)
    mock_http.post.return_value = token_resp
    mock_http.stream.side_effect = [stream_cm_401, stream_cm_200]

    progress_updates = []
    with patch("httpx.Client", return_value=mock_http):
        out_path = provider.download_product(
            "prod-uuid-001",
            output_dir=tmp_path,
            progress_callback=lambda d, t: progress_updates.append((d, t)),
        )

    assert out_path.exists()
    assert out_path.read_bytes() == b"chunk1chk2"
    assert (tmp_path / "prod-uuid-001.metadata.json").exists()
    assert progress_updates[-1] == (10, 10)


# ---------------------------------------------------------------------------
# 2. Sentinel-1 SAR Product Validation
# ---------------------------------------------------------------------------


def test_validate_sar_safe_zip_identifies_missing_preprocessing(tmp_path: Path):
    zip_path = tmp_path / "S1A_IW_GRDH.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("S1A_IW_GRDH.SAFE/manifest.safe", "<xml/>")
        zf.writestr("S1A_IW_GRDH.SAFE/measurement/s1a-iw-grd-vv-001.tiff", b"fake")
        zf.writestr("S1A_IW_GRDH.SAFE/measurement/s1a-iw-grd-vh-002.tiff", b"fake")

    res = validate_sar_product(zip_path)
    assert res.product_format == "sentinel1_safe_zip"
    assert "VV" in res.bands and "VH" in res.bands
    assert res.is_calibrated_sar is False
    assert len(res.missing_preprocessing_stages) >= 3


def test_validate_sar_geotiff_and_reject_png_as_sar(tmp_path: Path):
    tif_path = tmp_path / "calibrated_sar.tif"
    arr = np.full((1, 64, 64), 100, dtype=np.uint8)
    with rasterio.open(
        tif_path, "w", driver="GTiff", height=64, width=64, count=1, dtype="uint8",
        crs="EPSG:4326", transform=from_origin(57.0, 25.0, 0.0001, 0.0001),
    ) as dst:
        dst.write(arr)

    tif_res = validate_sar_product(tif_path)
    assert tif_res.is_valid_sar_input is True
    assert tif_res.is_georeferenced is True
    assert tif_res.crs == "EPSG:4326"
    assert tif_res.dimensions == (64, 64)

    png_path = tmp_path / "optical.png"
    Image.fromarray(np.zeros((64, 64, 3), dtype=np.uint8)).save(png_path)
    png_res = validate_sar_product(png_path)
    assert png_res.is_valid_sar_input is False
    assert png_res.is_georeferenced is False


# ---------------------------------------------------------------------------
# 3. AISStream Live Vessel Integration
# ---------------------------------------------------------------------------


def test_aisstream_subscription_parsing_dedup_staleness_and_bbox(monkeypatch):
    monkeypatch.setenv("AISSTREAM_API_KEY", "test-ais-key")
    ais = LiveAISProvider(stale_after_minutes=30)

    sub = ais.build_subscription_payload(bounding_boxes=[[[26.0, 56.0], [24.0, 58.0]]])
    assert sub["APIKey"] == "test-ais-key"
    assert "PositionReport" in sub["FilterMessageTypes"]

    now_iso = datetime.now(timezone.utc).isoformat()
    old_iso = (datetime.now(timezone.utc) - timedelta(minutes=45)).isoformat()

    # Valid PositionReport 1
    msg1 = json.dumps({
        "MessageType": "PositionReport",
        "MetaData": {"MMSI": 352981000, "ShipName": "M/T LIVE TANKER", "Latitude": 24.80, "Longitude": 57.20, "time_utc": now_iso},
        "Message": {"PositionReport": {"Sog": 12.5, "TrueHeading": 135}},
    })
    v1 = ais.parse_aisstream_message(msg1)
    assert v1 is not None
    assert v1.mmsi == "352981000"
    assert v1.data_source == "live_aisstream"

    # Update same MMSI (deduplication + trajectory growth)
    later_iso = (datetime.now(timezone.utc) + timedelta(seconds=10)).isoformat()
    msg2 = json.dumps({
        "MessageType": "PositionReport",
        "MetaData": {"MMSI": 352981000, "ShipName": "M/T LIVE TANKER", "Latitude": 24.81, "Longitude": 57.21, "time_utc": later_iso},
        "Message": {"PositionReport": {"Sog": 11.0, "TrueHeading": 140}},
    })
    v2 = ais.parse_aisstream_message(msg2)
    assert len(ais.get_all_vessels()) == 1
    assert len(v2.trajectory) == 2

    # Stale vessel
    msg_stale = json.dumps({
        "MessageType": "PositionReport",
        "MetaData": {"MMSI": 111222333, "ShipName": "OLD VESSEL", "Latitude": 10.0, "Longitude": 10.0, "time_utc": old_iso},
        "Message": {"PositionReport": {"Sog": 5.0, "TrueHeading": 90}},
    })
    ais.parse_aisstream_message(msg_stale)

    # Malformed messages should be safely ignored
    assert ais.parse_aisstream_message("{bad json") is None
    assert ais.parse_aisstream_message(json.dumps({"MetaData": {}})) is None

    # Bbox filtering & staleness check
    in_box = ais.search_vessels_in_bbox(24.0, 56.0, 26.0, 58.0)
    assert len(in_box) == 1
    assert in_box[0].is_stale is False

    stale_v = ais.get_vessel_by_mmsi("111222333")
    assert stale_v is not None and stale_v.is_stale is True
    assert "Stale" in stale_v.ais_status


def test_aisstream_websocket_reconnection(monkeypatch):
    monkeypatch.setenv("AISSTREAM_API_KEY", "test-ais-key")
    ais = LiveAISProvider()

    now_iso = datetime.now(timezone.utc).isoformat()
    valid_frame = json.dumps({
        "MessageType": "PositionReport",
        "MetaData": {"MMSI": 999888777, "ShipName": "WS RECONNECT", "Latitude": 24.5, "Longitude": 57.1, "time_utc": now_iso},
        "Message": {"PositionReport": {"Sog": 10.0, "TrueHeading": 180}},
    })

    class FakeWS:
        def __init__(self):
            self.sent = []
            self._frames = [valid_frame]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def send(self, msg):
            self.sent.append(msg)

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self._frames:
                return self._frames.pop(0)
            ais._stop_event.set()
            raise StopAsyncIteration

    call_count = 0

    def fake_connect(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise ConnectionError("Simulated transient drop")
        return FakeWS()

    async def run_test():
        with patch("websockets.connect", side_effect=fake_connect):
            await ais.connect_and_stream(max_reconnects=3)

    asyncio.run(run_test())
    assert call_count == 2
    assert ais.reconnect_attempts == 1
    assert ais.get_vessel_by_mmsi("999888777") is not None


# ---------------------------------------------------------------------------
# 4. Provider Management & Live/Simulation Separation
# ---------------------------------------------------------------------------


def test_live_mode_without_credentials_returns_503_never_mixes_sim(monkeypatch):
    monkeypatch.setenv("OCEANTRACE_DATA_MODE", "live")
    monkeypatch.delenv("COPERNICUS_CDSE_CLIENT_ID", raising=False)
    monkeypatch.delenv("COPERNICUS_CDSE_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("AISSTREAM_API_KEY", raising=False)
    ProviderManager.reset_instance()

    ais_res = client.get("/api/ais/vessels")
    assert ais_res.status_code == 503

    sat_res = client.get("/api/satellite/scenes")
    assert sat_res.status_code == 503

    corr_res = client.post(
        "/api/correlation/correlate",
        json={"spill_latitude": 24.8, "spill_longitude": 57.2, "spill_timestamp_utc": "2026-11-25T05:42:11Z"},
    )
    assert corr_res.status_code == 503


def test_provider_status_does_not_report_connected_just_from_env_vars(monkeypatch):
    monkeypatch.setenv("OCEANTRACE_DATA_MODE", "live")
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_ID", "id-set")
    monkeypatch.setenv("COPERNICUS_CDSE_CLIENT_SECRET", "secret-set")
    monkeypatch.setenv("AISSTREAM_API_KEY", "ais-set")
    ProviderManager.reset_instance()

    res = client.get("/api/providers/status")
    assert res.status_code == 200
    data = res.json()

    assert data["data_mode"] == "live"
    assert data["satellite_provider"]["cdse_configured"] is True
    assert data["satellite_provider"]["connected"] is False
    assert data["satellite_provider"]["authenticated"] is False
    assert data["ais_provider"]["ais_configured"] is True
    assert data["ais_provider"]["connected"] is False
