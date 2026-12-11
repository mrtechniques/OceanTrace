"""
Copernicus Data Space Ecosystem (CDSE) Live Sentinel-1 Provider.
Implements official OAuth2 client_credentials authentication, OData v1 catalogue search,
and authenticated streaming product downloads.
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

from src.simulation.models import Sentinel1Scene

logger = logging.getLogger(__name__)


class ProviderConfigurationError(RuntimeError):
    """Raised when a live external provider is invoked without required credentials."""


class CopernicusAPIError(RuntimeError):
    """Raised when Copernicus CDSE authentication, search, or download fails."""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CopernicusCDSEProvider:
    """
    Live adapter for Copernicus Data Space Ecosystem (CDSE) OData/OAuth2 APIs.
    Requires COPERNICUS_CDSE_CLIENT_ID and COPERNICUS_CDSE_CLIENT_SECRET environment variables.
    """

    TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
    ODATA_URL = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"

    def __init__(self, download_dir: Optional[Path] = None) -> None:
        self.client_id = os.getenv("COPERNICUS_CDSE_CLIENT_ID", "").strip()
        self.client_secret = os.getenv("COPERNICUS_CDSE_CLIENT_SECRET", "").strip()
        self.download_dir = download_dir or Path("data/raw/sar/cdse")
        self._access_token: Optional[str] = None
        self._token_expires_at: float = 0.0
        self.last_auth_utc: Optional[str] = None
        self.last_retrieval_utc: Optional[str] = None
        self.last_error: Optional[str] = None
        self.authenticated: bool = False

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def _require_credentials(self) -> None:
        if not self.is_configured:
            msg = (
                "Copernicus CDSE credentials are not configured. "
                "Set COPERNICUS_CDSE_CLIENT_ID and COPERNICUS_CDSE_CLIENT_SECRET."
            )
            self.last_error = msg
            raise ProviderConfigurationError(msg)

    def authenticate(self, force_refresh: bool = False, timeout_s: float = 20.0) -> str:
        """
        Obtain a JWT access token using OAuth2 client_credentials grant.
        Caches token until 60s before expiry. Never logs secrets or tokens.
        """
        self._require_credentials()

        if (
            not force_refresh
            and self._access_token
            and time.monotonic() < (self._token_expires_at - 60.0)
        ):
            return self._access_token

        try:
            with httpx.Client(timeout=timeout_s) as client:
                resp = client.post(
                    self.TOKEN_URL,
                    data={
                        "grant_type": "client_credentials",
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
            if resp.status_code in (401, 403):
                self.authenticated = False
                self._access_token = None
                msg = f"Copernicus CDSE authentication rejected (HTTP {resp.status_code}). Verify client credentials."
                self.last_error = msg
                raise CopernicusAPIError(msg, status_code=resp.status_code)
            if resp.status_code == 429:
                msg = "Copernicus CDSE token endpoint rate limit exceeded (HTTP 429)."
                self.last_error = msg
                raise CopernicusAPIError(msg, status_code=429)
            resp.raise_for_status()

            payload = resp.json()
            token = payload.get("access_token")
            if not token:
                raise CopernicusAPIError("CDSE token response did not include access_token.")

            expires_in = float(payload.get("expires_in", 600))
            self._access_token = token
            self._token_expires_at = time.monotonic() + expires_in
            self.authenticated = True
            self.last_auth_utc = datetime.now(timezone.utc).isoformat()
            self.last_error = None
            logger.info("Copernicus CDSE OAuth2 authentication succeeded.")
            return token
        except CopernicusAPIError:
            raise
        except httpx.TimeoutException as exc:
            self.authenticated = False
            msg = f"Copernicus CDSE authentication timed out: {exc}"
            self.last_error = msg
            raise CopernicusAPIError(msg) from exc
        except httpx.HTTPError as exc:
            self.authenticated = False
            msg = f"Copernicus CDSE authentication HTTP error: {exc}"
            self.last_error = msg
            raise CopernicusAPIError(msg) from exc

    @staticmethod
    def _extract_attributes(item: Dict[str, Any]) -> Dict[str, Any]:
        attrs: Dict[str, Any] = {}
        for att in item.get("Attributes", []) or []:
            name = att.get("Name")
            if name:
                attrs[name] = att.get("Value")
        return attrs

    @staticmethod
    def _extract_bounds(
        item: Dict[str, Any],
        fallback_bounds: Optional[List[List[float]]] = None,
    ) -> List[List[float]]:
        geo = item.get("GeoFootprint") or {}
        coords = geo.get("coordinates")
        if coords and isinstance(coords, list):
            # GeoJSON Polygon: [[[lon, lat], ...]]
            ring = coords[0] if isinstance(coords[0][0], list) else coords
            lons = [pt[0] for pt in ring if len(pt) >= 2]
            lats = [pt[1] for pt in ring if len(pt) >= 2]
            if lons and lats:
                return [[min(lats), min(lons)], [max(lats), max(lons)]]
        return fallback_bounds or [[0.0, 0.0], [0.0, 0.0]]

    def search_scenes(
        self,
        min_lat: float = 24.0,
        min_lon: float = 56.0,
        max_lat: float = 25.6,
        max_lon: float = 58.2,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        product_type: str = "GRD",
        top: int = 20,
        timeout_s: float = 25.0,
    ) -> List[Sentinel1Scene]:
        """
        Query CDSE OData v1 catalogue for Sentinel-1 products matching bbox and dates.
        """
        self._require_credentials()

        polygon_wkt = (
            f"POLYGON(({min_lon} {min_lat},{max_lon} {min_lat},"
            f"{max_lon} {max_lat},{min_lon} {max_lat},{min_lon} {min_lat}))"
        )
        filters = [
            "Collection/Name eq 'SENTINEL-1'",
            f"OData.CSC.Intersects(area=geography'SRID=4326;{polygon_wkt}')",
        ]
        if product_type:
            filters.append(
                f"Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'productType' and att/Value eq '{product_type}')"
            )
        if start_date:
            filters.append(f"ContentDate/Start gt {start_date}T00:00:00.000Z")
        if end_date:
            filters.append(f"ContentDate/Start lt {end_date}T23:59:59.999Z")

        params = {
            "$filter": " and ".join(filters),
            "$expand": "Attributes",
            "$orderby": "ContentDate/Start desc",
            "$top": str(top),
        }

        try:
            with httpx.Client(timeout=timeout_s) as client:
                resp = client.get(self.ODATA_URL, params=params)
            if resp.status_code == 429:
                msg = "Copernicus CDSE catalogue rate limit exceeded (HTTP 429)."
                self.last_error = msg
                raise CopernicusAPIError(msg, status_code=429)
            resp.raise_for_status()
            payload = resp.json()
        except CopernicusAPIError:
            raise
        except httpx.HTTPError as exc:
            msg = f"Copernicus CDSE catalogue search failed: {exc}"
            self.last_error = msg
            raise CopernicusAPIError(msg) from exc

        scenes: List[Sentinel1Scene] = []
        for item in payload.get("value", []):
            attrs = self._extract_attributes(item)
            bounds = self._extract_bounds(
                item, fallback_bounds=[[min_lat, min_lon], [max_lat, max_lon]]
            )
            center = [
                round((bounds[0][0] + bounds[1][0]) / 2.0, 6),
                round((bounds[0][1] + bounds[1][1]) / 2.0, 6),
            ]
            prod_id = item.get("Id", "")
            platform = attrs.get("platformShortName", "Sentinel-1")
            serial = attrs.get("platformSerialIdentifier", "")
            instrument = attrs.get("instrumentShortName", "C-SAR")
            ptype = attrs.get("productType", product_type)
            pol = attrs.get("polarisationChannels", "VV+VH")
            orbit_dir = str(attrs.get("orbitDirection", "Unknown"))
            rel_orbit = attrs.get("relativeOrbitNumber", "")
            orbit_str = f"{rel_orbit} ({orbit_dir})".strip() if rel_orbit else orbit_dir

            scenes.append(
                Sentinel1Scene(
                    scene_id=prod_id,
                    scene_name=item.get("Name", "Sentinel-1 Product"),
                    sensor=f"{platform}{serial} {instrument} {ptype}".strip(),
                    mode=str(attrs.get("operationalMode", "IW")),
                    polarization=str(pol),
                    resolution="10 m / pixel (GRD IW)",
                    orbit=orbit_str,
                    pass_direction=orbit_dir,
                    acquisition_utc=item.get("ContentDate", {}).get("Start", ""),
                    bounds=bounds,
                    center=center,
                    preview_url=None,
                    download_url=f"/api/satellite/scenes/{prod_id}/download",
                    cloud_coverage_pct=0.0,
                    is_compatible_unet=(ptype == "GRD"),
                    data_source="copernicus_cdse",
                )
            )

        self.last_retrieval_utc = datetime.now(timezone.utc).isoformat()
        self.last_error = None
        return scenes

    def download_product(
        self,
        product_id: str,
        output_dir: Optional[Path] = None,
        progress_callback: Optional[Callable[[int, Optional[int]], None]] = None,
        timeout_s: float = 300.0,
    ) -> Path:
        """
        Stream-download a Sentinel-1 product (.SAFE.zip) to disk using OAuth2 Bearer token.
        Handles 401 token expiry by refreshing once and retrying.
        """
        self._require_credentials()
        target_dir = output_dir or self.download_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        final_path = target_dir / f"{product_id}.zip"
        temp_path = target_dir / f"{product_id}.zip.part"

        download_url = f"{self.ODATA_URL}({product_id})/$value"

        for attempt in range(2):
            token = self.authenticate(force_refresh=(attempt == 1))
            headers = {"Authorization": f"Bearer {token}"}
            try:
                with httpx.Client(timeout=timeout_s, follow_redirects=True) as client:
                    with client.stream("GET", download_url, headers=headers) as resp:
                        if resp.status_code == 401 and attempt == 0:
                            logger.info("CDSE token expired during download; refreshing token.")
                            continue
                        if resp.status_code == 404:
                            raise CopernicusAPIError(
                                f"Product '{product_id}' not found on Copernicus CDSE.",
                                status_code=404,
                            )
                        if resp.status_code == 429:
                            raise CopernicusAPIError(
                                "Copernicus CDSE download rate limit exceeded (HTTP 429).",
                                status_code=429,
                            )
                        resp.raise_for_status()

                        total_bytes_hdr = resp.headers.get("Content-Length")
                        total_bytes = int(total_bytes_hdr) if total_bytes_hdr and total_bytes_hdr.isdigit() else None
                        downloaded = 0

                        with open(temp_path, "wb") as f:
                            for chunk in resp.iter_bytes(chunk_size=65536):
                                if chunk:
                                    f.write(chunk)
                                    downloaded += len(chunk)
                                    if progress_callback:
                                        progress_callback(downloaded, total_bytes)

                temp_path.replace(final_path)
                meta_path = target_dir / f"{product_id}.metadata.json"
                meta_path.write_text(
                    json.dumps(
                        {
                            "product_id": product_id,
                            "downloaded_utc": datetime.now(timezone.utc).isoformat(),
                            "file_size_bytes": final_path.stat().st_size,
                            "source": "copernicus_cdse",
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                self.last_retrieval_utc = datetime.now(timezone.utc).isoformat()
                self.last_error = None
                return final_path
            except CopernicusAPIError:
                if temp_path.exists():
                    temp_path.unlink(missing_ok=True)
                raise
            except httpx.HTTPError as exc:
                if temp_path.exists():
                    temp_path.unlink(missing_ok=True)
                msg = f"Copernicus CDSE product download failed: {exc}"
                self.last_error = msg
                raise CopernicusAPIError(msg) from exc

        raise CopernicusAPIError("Copernicus CDSE download failed after token refresh.")

    def get_status(self) -> Dict[str, Any]:
        return {
            "provider": "copernicus_cdse",
            "configured": self.is_configured,
            "authenticated": self.authenticated,
            "connected": self.authenticated,
            "last_auth_utc": self.last_auth_utc,
            "last_retrieval_utc": self.last_retrieval_utc,
            "last_error": self.last_error,
            "required_env_vars": [
                "COPERNICUS_CDSE_CLIENT_ID",
                "COPERNICUS_CDSE_CLIENT_SECRET",
            ],
        }
