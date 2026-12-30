"""Rate-limit-safe async OpenF1 v1 client with pacing lock, 429 backoff, and TTL cache."""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Any
from urllib.parse import quote

import httpx

OPENF1_BASE_URL = "https://api.openf1.org/v1"


class OpenF1RestrictedError(httpx.HTTPStatusError):
    """OpenF1 refused free access, which it does while a session is live. Retrying is pointless."""


class OpenF1Client:
    """Async HTTP client wrapping OpenF1 v1 with shared rate limiting, retries, and TTL cache."""

    def __init__(
        self,
        base_url: str = OPENF1_BASE_URL,
        timeout: float = 20.0,
        min_interval_sec: float = 0.45,
        max_retries: int = 7,  # backoff totals ~48 s, enough for the per-minute limit to reset
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.min_interval_sec = min_interval_sec
        self.max_retries = max_retries
        self._transport = transport
        self._lock = asyncio.Lock()
        self._last_request_ts = 0.0
        self._cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    def _build_url(self, path: str, params: list[tuple[str, str]] | None = None) -> str:
        base = f"{self.base_url}/{path.lstrip('/')}"
        if not params:
            return base
        encoded_parts: list[str] = []
        for k, v in params:
            # Preserve OpenF1 comparison operators (>=, <=, >, <) in keys
            if k.endswith((">=", "<=", ">", "<")):
                encoded_parts.append(f"{k}{quote(v, safe=':+-.T')}")
            else:
                encoded_parts.append(f"{quote(k, safe='')}={quote(v, safe=':+-.T')}")
        return f"{base}?{'&'.join(encoded_parts)}"

    async def _get(
        self,
        path: str,
        params: dict[str, Any] | list[tuple[str, str]] | None = None,
        ttl_sec: float = 15.0,
    ) -> list[dict[str, Any]]:
        if isinstance(params, dict):
            param_list = [
                (str(k), str(v)) for k, v in sorted(params.items()) if v is not None
            ]
        elif isinstance(params, list):
            param_list = [(str(k), str(v)) for k, v in params if v is not None]
        else:
            param_list = []

        url = self._build_url(path, param_list)
        now = time.monotonic()
        cached = self._cache.get(url)
        if cached is not None and now < cached[0]:
            return cached[1]

        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            # Only the request itself holds the lock; other requests may run during a backoff.
            async with self._lock:
                now = time.monotonic()
                cached = self._cache.get(url)
                if cached is not None and now < cached[0]:
                    return cached[1]
                wait = self.min_interval_sec - (now - self._last_request_ts)
                if wait > 0:
                    await asyncio.sleep(wait)
                resp: httpx.Response | None = None
                try:
                    async with httpx.AsyncClient(
                        timeout=self.timeout, transport=self._transport
                    ) as client:
                        self._last_request_ts = time.monotonic()
                        resp = await client.get(url)
                except httpx.HTTPError as exc:
                    last_err = exc

                if resp is not None and resp.status_code not in (429, 502, 503, 504):
                    if resp.status_code == 404:
                        return []
                    if resp.status_code in (401, 403):
                        raise OpenF1RestrictedError(
                            f"OpenF1 returned HTTP {resp.status_code}: free access is closed",
                            request=resp.request,
                            response=resp,
                        )
                    resp.raise_for_status()
                    payload = resp.json()
                    rows = payload if isinstance(payload, list) else []
                    if ttl_sec > 0:
                        self._cache[url] = (time.monotonic() + ttl_sec, rows)
                    return rows

            if resp is None:
                await asyncio.sleep(1.0 * (2**attempt))
                continue
            last_err = httpx.HTTPStatusError(
                f"OpenF1 returned HTTP {resp.status_code} for {url}",
                request=resp.request,
                response=resp,
            )
            backoff = 1.2 * (2**attempt)
            retry_after = resp.headers.get("Retry-After")
            if retry_after:
                with contextlib.suppress(ValueError):
                    backoff = max(0.5, float(retry_after))
            await asyncio.sleep(min(backoff, 10.0))

        if last_err is not None:
            raise last_err
        return []

    async def get_sessions(
        self,
        year: int | None = None,
        country_name: str | None = None,
        session_type: str | None = None,
        session_key: int | str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if year is not None:
            params["year"] = year
        if country_name is not None:
            params["country_name"] = country_name
        if session_type is not None:
            params["session_type"] = session_type
        if session_key is not None:
            params["session_key"] = session_key
        ttl = 30.0 if session_key == "latest" else 600.0
        return await self._get("sessions", params, ttl_sec=ttl)

    async def get_latest_session(self) -> dict[str, Any] | None:
        rows = await self.get_sessions(session_key="latest")
        return rows[0] if rows else None

    async def get_drivers(self, session_key: int) -> list[dict[str, Any]]:
        return await self._get("drivers", {"session_key": session_key}, ttl_sec=600.0)

    async def get_laps(
        self,
        session_key: int,
        driver_number: int | None = None,
        ttl_sec: float = 10.0,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"session_key": session_key}
        if driver_number is not None:
            params["driver_number"] = driver_number
        return await self._get("laps", params, ttl_sec=ttl_sec)

    async def get_stints(self, session_key: int, ttl_sec: float = 15.0) -> list[dict[str, Any]]:
        return await self._get("stints", {"session_key": session_key}, ttl_sec=ttl_sec)

    async def get_pit(self, session_key: int, ttl_sec: float = 15.0) -> list[dict[str, Any]]:
        return await self._get("pit", {"session_key": session_key}, ttl_sec=ttl_sec)

    async def get_position(
        self, session_key: int, ttl_sec: float = 10.0
    ) -> list[dict[str, Any]]:
        return await self._get("position", {"session_key": session_key}, ttl_sec=ttl_sec)

    async def get_intervals(
        self, session_key: int, ttl_sec: float = 8.0
    ) -> list[dict[str, Any]]:
        return await self._get("intervals", {"session_key": session_key}, ttl_sec=ttl_sec)

    async def get_weather(
        self, session_key: int, ttl_sec: float = 30.0
    ) -> list[dict[str, Any]]:
        return await self._get("weather", {"session_key": session_key}, ttl_sec=ttl_sec)

    async def get_race_control(
        self, session_key: int, ttl_sec: float = 15.0
    ) -> list[dict[str, Any]]:
        return await self._get("race_control", {"session_key": session_key}, ttl_sec=ttl_sec)

    async def get_team_radio(
        self,
        session_key: int,
        driver_number: int | None = None,
        ttl_sec: float = 20.0,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"session_key": session_key}
        if driver_number is not None:
            params["driver_number"] = driver_number
        return await self._get("team_radio", params, ttl_sec=ttl_sec)

    async def get_location(
        self,
        session_key: int,
        driver_number: int | None = None,
        date_gte: str | None = None,
        date_lte: str | None = None,
        ttl_sec: float = 30.0,
    ) -> list[dict[str, Any]]:
        params: list[tuple[str, str]] = [("session_key", str(session_key))]
        if driver_number is not None:
            params.append(("driver_number", str(driver_number)))
        if date_gte is not None:
            params.append(("date>=", date_gte))
        if date_lte is not None:
            params.append(("date<=", date_lte))
        return await self._get("location", params, ttl_sec=ttl_sec)

    async def get_car_data(
        self,
        session_key: int,
        driver_number: int | None = None,
        date_gte: str | None = None,
        date_lte: str | None = None,
        ttl_sec: float = 30.0,
    ) -> list[dict[str, Any]]:
        params: list[tuple[str, str]] = [("session_key", str(session_key))]
        if driver_number is not None:
            params.append(("driver_number", str(driver_number)))
        if date_gte is not None:
            params.append(("date>=", date_gte))
        if date_lte is not None:
            params.append(("date<=", date_lte))
        return await self._get("car_data", params, ttl_sec=ttl_sec)
