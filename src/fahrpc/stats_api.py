"""Folding@Home donor statistics client."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from fahrpc.domain import FoldingStats
from fahrpc.settings import StatsSettings


@dataclass
class StatsClient:
    settings: StatsSettings
    _cache: dict[str, tuple[float, FoldingStats]]

    def __init__(self, settings: StatsSettings) -> None:
        self.settings = settings
        self._cache = {}

    async def read_user_stats(self, donor_name: str | None) -> FoldingStats:
        if not self.settings.enabled or not donor_name:
            return FoldingStats()
        if donor_name == "Anonymous" and not self.settings.include_anonymous:
            return FoldingStats()

        cached = self._cache.get(donor_name)
        now = time.monotonic()
        if cached is not None:
            timestamp, stats = cached
            if now - timestamp < self.settings.cache_ttl_seconds:
                return stats

        try:
            payload = await asyncio.to_thread(self._fetch_user_payload, donor_name)
        except StatsError:
            return cached[1] if cached is not None else FoldingStats()

        stats = parse_user_stats(payload)
        self._cache[donor_name] = (now, stats)
        return stats

    def _fetch_user_payload(self, donor_name: str) -> dict[str, Any]:
        safe_name = quote(donor_name, safe="")
        url = f"{self.settings.api_base_url}/user/{safe_name}"
        request = Request(
            url,
            headers={"Accept": "application/json", "User-Agent": "FAHRPC/0.1"},
        )
        try:
            with urlopen(request, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise StatsError(str(exc)) from exc

        if not isinstance(payload, dict):
            raise StatsError("Stats API did not return a JSON object")
        return payload


class StatsError(RuntimeError):
    pass


def parse_user_stats(payload: dict[str, Any]) -> FoldingStats:
    return FoldingStats(
        points=_format_int(payload.get("score")),
        work_units=_format_int(payload.get("wus")),
    )


def _format_int(value: Any) -> str | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return f"{parsed:,}"
