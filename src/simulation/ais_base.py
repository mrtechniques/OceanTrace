"""
Provider-Independent AIS Interface & Commercial AIS Adapter Template.
Decouples OceanTrace's correlation engine and API routers from any single
AIS vendor (allowing seamless migration away from AISStream before Dec 31, 2026).
"""

from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

import httpx

from src.simulation.models import VesselAISData
from src.simulation.satellite import ProviderConfigurationError

logger = logging.getLogger(__name__)


class AISProviderBase(ABC):
    """Abstract base class for all AIS data providers (Simulator, AISStream, Commercial)."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Canonical provider identifier."""

    @property
    @abstractmethod
    def is_configured(self) -> bool:
        """True if required credentials/configuration are present."""

    @abstractmethod
    def get_all_vessels(self) -> List[VesselAISData]:
        """Return all currently tracked vessels."""

    @abstractmethod
    def get_vessel_by_mmsi(self, mmsi: str) -> Optional[VesselAISData]:
        """Lookup a single vessel by 9-digit MMSI."""

    @abstractmethod
    def search_vessels_in_bbox(
        self,
        min_lat: float,
        min_lon: float,
        max_lat: float,
        max_lon: float,
    ) -> List[VesselAISData]:
        """Filter vessels inside a WGS84 bounding box."""

    @abstractmethod
    def get_status(self) -> Dict[str, Any]:
        """Return health, authentication, and last-retrieval status without exposing secrets."""


class CommercialAISAdapter(AISProviderBase):
    """
    Replaceable commercial AIS REST adapter (e.g., Spire Maritime, MarineTraffic, or custom gateway).
    Configured via environment variables:
      - COMMERCIAL_AIS_PROVIDER_NAME (e.g. 'spire' | 'marinetraffic')
      - COMMERCIAL_AIS_API_URL
      - COMMERCIAL_AIS_API_KEY
    Never invents endpoints or fabricates responses when unconfigured.
    """

    def __init__(self) -> None:
        self._name = os.getenv("COMMERCIAL_AIS_PROVIDER_NAME", "commercial_ais").strip()
        self.api_url = os.getenv("COMMERCIAL_AIS_API_URL", "").strip().rstrip("/")
        self.api_key = os.getenv("COMMERCIAL_AIS_API_KEY", "").strip()
        self.last_error: Optional[str] = None
        self.last_retrieval_utc: Optional[str] = None
        self.authenticated: bool = False
        self._cache: Dict[str, VesselAISData] = {}

    @property
    def provider_name(self) -> str:
        return self._name

    @property
    def is_configured(self) -> bool:
        return bool(self.api_url and self.api_key)

    def _require_credentials(self) -> None:
        if not self.is_configured:
            msg = (
                f"Commercial AIS provider '{self._name}' is not configured. "
                "Set COMMERCIAL_AIS_API_URL and COMMERCIAL_AIS_API_KEY."
            )
            self.last_error = msg
            raise ProviderConfigurationError(msg)

    def get_all_vessels(self) -> List[VesselAISData]:
        self._require_credentials()
        return list(self._cache.values())

    def get_vessel_by_mmsi(self, mmsi: str) -> Optional[VesselAISData]:
        self._require_credentials()
        return self._cache.get(mmsi)

    def search_vessels_in_bbox(
        self,
        min_lat: float,
        min_lon: float,
        max_lat: float,
        max_lon: float,
    ) -> List[VesselAISData]:
        self._require_credentials()
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(
                    f"{self.api_url}/vessels",
                    params={
                        "min_lat": min_lat,
                        "min_lon": min_lon,
                        "max_lat": max_lat,
                        "max_lon": max_lon,
                    },
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
                resp.raise_for_status()
                self.authenticated = True
                self.last_error = None
                items = resp.json()
                results = [VesselAISData(**item) for item in items]
                for v in results:
                    self._cache[v.mmsi] = v
                return results
        except httpx.HTTPError as exc:
            self.authenticated = False
            self.last_error = f"Commercial AIS request failed: {exc}"
            raise

    def get_status(self) -> Dict[str, Any]:
        return {
            "provider": self._name,
            "configured": self.is_configured,
            "connected": self.authenticated,
            "authenticated": self.authenticated,
            "vessel_count": len(self._cache),
            "last_message_utc": self.last_retrieval_utc,
            "last_error": self.last_error,
            "reconnect_attempts": 0,
            "required_env_vars": ["COMMERCIAL_AIS_API_URL", "COMMERCIAL_AIS_API_KEY"],
        }
