"""
AISStream Live Vessel Tracking Provider.
Implements the official AISStream WebSocket protocol (wss://stream.aisstream.io/v0/stream)
with bounding-box subscriptions, message validation, deduplication, rolling track
history, stale-position detection, and exponential-backoff reconnection.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from src.simulation.ais_base import AISProviderBase
from src.simulation.models import AISTrajectoryPoint, VesselAISData
from src.simulation.satellite import ProviderConfigurationError

logger = logging.getLogger(__name__)


def _parse_utc(ts_str: Optional[str]) -> datetime:
    if not ts_str:
        return datetime.now(timezone.utc)
    try:
        clean = ts_str.strip().replace("Z", "+00:00")
        if " " in clean and "T" not in clean:
            clean = clean.replace(" ", "T")
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return datetime.now(timezone.utc)


class LiveAISProvider(AISProviderBase):
    """
    Live AIS data provider using AISStream WebSocket API.
    Requires AISSTREAM_API_KEY environment variable.
    Never fabricates vessel positions when disconnected or unconfigured.
    """

    WS_URL = "wss://stream.aisstream.io/v0/stream"

    @property
    def provider_name(self) -> str:
        return "aisstream"

    def __init__(
        self,
        max_history_points: int = 50,
        stale_after_minutes: int = 30,
    ) -> None:
        self.api_key = os.getenv("AISSTREAM_API_KEY", "").strip()
        self.max_history_points = max_history_points
        self.stale_after_minutes = stale_after_minutes

        self._vessels: Dict[str, VesselAISData] = {}
        self.connected: bool = False
        self.authenticated: bool = False
        self.last_message_utc: Optional[str] = None
        self.last_error: Optional[str] = None
        self.reconnect_attempts: int = 0
        self._stop_event: Optional[asyncio.Event] = None
        self._task: Optional[asyncio.Task[None]] = None

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _require_credentials(self) -> None:
        if not self.is_configured:
            msg = "AISStream API key is not configured. Set AISSTREAM_API_KEY."
            self.last_error = msg
            raise ProviderConfigurationError(msg)

    def build_subscription_payload(
        self,
        bounding_boxes: Optional[List[List[List[float]]]] = None,
        mmsi_filter: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Build official AISStream JSON subscription message.
        BoundingBoxes format: [[[lat_max, lon_min], [lat_min, lon_max]]]
        """
        self._require_credentials()
        boxes = bounding_boxes or [[[26.5, 55.0], [23.5, 59.5]]]
        payload: Dict[str, Any] = {
            "APIKey": self.api_key,
            "BoundingBoxes": boxes,
            "FilterMessageTypes": ["PositionReport", "ShipStaticData"],
        }
        if mmsi_filter:
            payload["FiltersShipMMSI"] = mmsi_filter[:200]
        return payload

    def parse_aisstream_message(self, raw_message: str) -> Optional[VesselAISData]:
        """
        Parse and validate an incoming AISStream JSON frame, updating the
        deduplicated vessel cache and trajectory history.
        Returns None on malformed/incomplete messages.
        """
        try:
            data = json.loads(raw_message)
        except (TypeError, json.JSONDecodeError):
            logger.debug("Dropped malformed non-JSON AISStream frame.")
            return None

        if not isinstance(data, dict):
            return None

        if "error" in data:
            err_msg = str(data.get("error"))
            self.last_error = err_msg
            if "auth" in err_msg.lower() or "key" in err_msg.lower():
                self.authenticated = False
            logger.warning("AISStream reported error frame: %s", err_msg)
            return None

        msg_type = data.get("MessageType")
        meta = data.get("MetaData") or {}
        mmsi_raw = meta.get("MMSI")
        if mmsi_raw is None:
            return None
        mmsi = str(mmsi_raw).strip()
        if not mmsi:
            return None

        lat = meta.get("Latitude")
        lon = meta.get("Longitude")
        ts_utc = meta.get("time_utc") or datetime.now(timezone.utc).isoformat()
        ship_name = (meta.get("ShipName") or f"VESSEL-{mmsi}").strip()

        msg_body = data.get("Message") or {}
        sog = 0.0
        heading = 0.0
        vessel_type = "AIS Vessel"

        if msg_type == "PositionReport" and isinstance(msg_body.get("PositionReport"), dict):
            pr = msg_body["PositionReport"]
            lat = pr.get("Latitude", lat)
            lon = pr.get("Longitude", lon)
            sog = float(pr.get("Sog") or 0.0)
            raw_hdg = pr.get("TrueHeading")
            cog = pr.get("Cog")
            if raw_hdg is not None and 0 <= float(raw_hdg) <= 360:
                heading = float(raw_hdg)
            elif cog is not None:
                heading = float(cog) % 360.0
        elif msg_type == "ShipStaticData" and isinstance(msg_body.get("ShipStaticData"), dict):
            sd = msg_body["ShipStaticData"]
            if sd.get("Name"):
                ship_name = str(sd["Name"]).strip()
            vessel_type = f"AIS Type {sd.get('Type', 'Unknown')}"

        if lat is None or lon is None:
            return None
        try:
            lat_f = float(lat)
            lon_f = float(lon)
        except (TypeError, ValueError):
            return None
        if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0):
            return None

        self.authenticated = True
        self.last_message_utc = datetime.now(timezone.utc).isoformat()
        self.last_error = None

        existing = self._vessels.get(mmsi)
        new_point = AISTrajectoryPoint(
            timestamp_utc=ts_utc,
            latitude=lat_f,
            longitude=lon_f,
            speed_knots=round(sog, 2),
            heading_deg=round(heading, 1),
            ais_active=True,
        )

        trajectory: List[AISTrajectoryPoint] = []
        if existing:
            trajectory = list(existing.trajectory)
            if not trajectory or trajectory[-1].timestamp_utc != ts_utc:
                trajectory.append(new_point)
            if len(trajectory) > self.max_history_points:
                trajectory = trajectory[-self.max_history_points :]
            if vessel_type == "AIS Vessel":
                vessel_type = existing.vessel_type
            if ship_name == f"VESSEL-{mmsi}" and existing.vessel_name:
                ship_name = existing.vessel_name
        else:
            trajectory = [new_point]

        vessel = VesselAISData(
            mmsi=mmsi,
            vessel_name=ship_name,
            vessel_type=vessel_type,
            latitude=lat_f,
            longitude=lon_f,
            speed_knots=round(sog, 2),
            heading_deg=round(heading, 1),
            timestamp_utc=ts_utc,
            ais_status="Live Broadcast",
            data_source="live_aisstream",
            is_stale=False,
            trajectory=trajectory,
        )
        self._vessels[mmsi] = vessel
        return vessel

    def refresh_staleness(self, now_utc: Optional[datetime] = None) -> None:
        """Flag vessels whose last AIS update exceeds stale_after_minutes."""
        now = now_utc or datetime.now(timezone.utc)
        cutoff = now - timedelta(minutes=self.stale_after_minutes)
        for mmsi, v in self._vessels.items():
            dt = _parse_utc(v.timestamp_utc)
            if dt < cutoff:
                v.is_stale = True
                v.ais_status = f"Stale (>{self.stale_after_minutes}m)"
            else:
                v.is_stale = False
                v.ais_status = "Live Broadcast"

    def get_all_vessels(self) -> List[VesselAISData]:
        self.refresh_staleness()
        return list(self._vessels.values())

    def get_vessel_by_mmsi(self, mmsi: str) -> Optional[VesselAISData]:
        self.refresh_staleness()
        return self._vessels.get(mmsi)

    def search_vessels_in_bbox(
        self,
        min_lat: float,
        min_lon: float,
        max_lat: float,
        max_lon: float,
    ) -> List[VesselAISData]:
        self.refresh_staleness()
        return [
            v
            for v in self._vessels.values()
            if min_lat <= v.latitude <= max_lat and min_lon <= v.longitude <= max_lon
        ]

    def get_vessels_in_bbox(
        self,
        min_lat: float,
        min_lon: float,
        max_lat: float,
        max_lon: float,
    ) -> List[VesselAISData]:
        self._require_credentials()
        return self.search_vessels_in_bbox(min_lat, min_lon, max_lat, max_lon)

    async def connect_and_stream(
        self,
        bounding_boxes: Optional[List[List[List[float]]]] = None,
        max_reconnects: Optional[int] = None,
    ) -> None:
        """
        Maintain an async WebSocket connection to AISStream with automatic
        exponential-backoff reconnection. Never logs the API key.
        """
        self._require_credentials()
        import websockets

        if self._stop_event is None:
            self._stop_event = asyncio.Event()

        backoff = 1.0
        attempts = 0

        while not self._stop_event.is_set():
            try:
                async with websockets.connect(
                    self.WS_URL,
                    ping_interval=20,
                    ping_timeout=20,
                    open_timeout=15,
                ) as ws:
                    self.connected = True
                    self.reconnect_attempts = attempts
                    backoff = 1.0
                    sub = self.build_subscription_payload(bounding_boxes=bounding_boxes)
                    await ws.send(json.dumps(sub))
                    logger.info("Connected to AISStream WebSocket and sent subscription.")

                    async for raw_msg in ws:
                        if self._stop_event.is_set():
                            break
                        self.parse_aisstream_message(
                            raw_msg.decode("utf-8", errors="ignore")
                            if isinstance(raw_msg, bytes)
                            else raw_msg
                        )
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.connected = False
                self.last_error = f"AISStream connection error: {exc}"
                logger.warning("AISStream disconnected (%s). Reconnecting in %.1fs...", exc, backoff)
                attempts += 1
                self.reconnect_attempts = attempts
                if max_reconnects is not None and attempts >= max_reconnects:
                    break
                await asyncio.sleep(backoff)
                backoff = min(30.0, backoff * 2.0)
            finally:
                self.connected = False

    def start_background_stream(
        self,
        bounding_boxes: Optional[List[List[List[float]]]] = None,
    ) -> None:
        self._require_credentials()
        if self._task and not self._task.done():
            return
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self.connect_and_stream(bounding_boxes=bounding_boxes))

    async def stop_background_stream(self) -> None:
        if self._stop_event:
            self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self.connected = False

    def get_status(self) -> Dict[str, Any]:
        return {
            "provider": "aisstream",
            "configured": self.is_configured,
            "connected": self.connected,
            "authenticated": self.authenticated,
            "vessel_count": len(self._vessels),
            "last_message_utc": self.last_message_utc,
            "last_error": self.last_error,
            "reconnect_attempts": self.reconnect_attempts,
            "required_env_vars": ["AISSTREAM_API_KEY"],
        }
