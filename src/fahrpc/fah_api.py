"""Folding@Home v8 websocket client and snapshot parser."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import websockets

from fahrpc.domain import ClientState, FoldingSnapshot, WorkUnit

FAH_WEBSOCKET_PATH = "/api/websocket"


@dataclass(frozen=True)
class FoldingClient:
    address: str = "localhost:7396"
    timeout_seconds: float = 4.0

    async def read_snapshot(self) -> FoldingSnapshot:
        try:
            payload = await self.read_raw_snapshot()
        except FahConnectionError:
            return FoldingSnapshot(state=ClientState.OFFLINE)
        except FahProtocolError:
            return FoldingSnapshot(state=ClientState.UNKNOWN)
        return parse_snapshot(payload)

    async def read_raw_snapshot(self) -> dict[str, Any]:
        uri = websocket_uri(self.address)
        try:
            async with asyncio.timeout(self.timeout_seconds):
                async with websockets.connect(
                    uri,
                    ping_interval=None,
                    max_size=16_777_216,
                ) as websocket:
                    message = await websocket.recv()
        except Exception as exc:
            raise FahConnectionError(uri) from exc

        try:
            payload = json.loads(message)
        except json.JSONDecodeError as exc:
            raise FahProtocolError("FAH websocket did not return JSON") from exc

        if not isinstance(payload, dict):
            raise FahProtocolError("FAH websocket snapshot must be a JSON object")
        return payload


class FahConnectionError(RuntimeError):
    pass


class FahProtocolError(RuntimeError):
    pass


def websocket_uri(address: str) -> str:
    raw = address.strip() or "localhost:7396"
    if raw == ".":
        raw = "localhost"
    if "://" not in raw:
        raw = f"ws://{raw}"

    parsed = urlparse(raw)
    host = parsed.hostname or "localhost"
    port = parsed.port or 7396
    return f"ws://{host}:{port}{FAH_WEBSOCKET_PATH}"


def parse_snapshot(payload: dict[str, Any]) -> FoldingSnapshot:
    info = _dict(payload.get("info"))
    config = _dict(payload.get("config"))
    groups = _dict(payload.get("groups"))
    units = tuple(parse_unit(unit) for unit in _list(payload.get("units")))

    allocated_cpus = _allocated_cpus(groups)
    return FoldingSnapshot(
        state=_client_state(groups, units),
        machine_name=_str_or_none(info.get("mach_name") or info.get("hostname")),
        client_version=_str_or_none(info.get("version")),
        donor_name=_str_or_none(config.get("user")),
        team=_int_or_none(config.get("team")),
        allocated_cpus=allocated_cpus,
        units=units,
    )


def parse_unit(raw: Any) -> WorkUnit:
    unit = _dict(raw)
    assignment = _dict(unit.get("assignment"))
    project = assignment.get("project", "Active")
    eta = unit.get("eta")

    return WorkUnit(
        project=str(project),
        progress_percent=_progress_percent(unit.get("wu_progress", unit.get("progress", 0.0))),
        status=str(unit.get("state", "")),
        ppd=_int_or_none(unit.get("ppd")),
        eta=str(eta) if eta not in (None, "") else None,
        cpus=_int_or_none(unit.get("cpus")),
        gpus=len(unit["gpus"]) if isinstance(unit.get("gpus"), list) else None,
    )


# All states where FAH has an in-progress unit worth showing in Discord.
# WAITING (no units) and PAUSED are still their own ClientState values.
_WORKING_STATES = frozenset({"RUN", "DOWNLOAD", "UPLOAD", "ASSIGN", "CORE", "READY", "WAIT"})


def _client_state(groups: dict[str, Any], units: tuple[WorkUnit, ...]) -> ClientState:
    # Check group pause state first — FAH keeps units in their last working state
    # (e.g. "RUN") even when paused, so the unit-state check must not win here.
    if _all_groups_paused(groups):
        return ClientState.PAUSED
    if _has_working_unit(units):
        return ClientState.ACTIVE
    if _has_unpaused_group(groups):
        return ClientState.WAITING
    return ClientState.UNKNOWN


def _allocated_cpus(groups: dict[str, Any]) -> int | None:
    total = 0
    found = False
    for group in groups.values():
        config = _dict(_dict(group).get("config"))
        cpus = _int_or_none(config.get("cpus"))
        if cpus is None:
            continue
        total += cpus
        found = True
    return total if found else None


def _all_groups_paused(groups: dict[str, Any]) -> bool:
    if not groups:
        return False
    for group in groups.values():
        config = _dict(_dict(group).get("config"))
        if not config.get("paused", False):
            return False
    return True


def _has_unpaused_group(groups: dict[str, Any]) -> bool:
    for group in groups.values():
        config = _dict(_dict(group).get("config"))
        if not config.get("paused", False):
            return True
    return False


def _has_working_unit(units: tuple[WorkUnit, ...]) -> bool:
    return any(unit.status in _WORKING_STATES for unit in units)


def _progress_percent(value: Any) -> float:
    if not isinstance(value, int | float):
        return 0.0
    progress = float(value)
    if progress <= 1:
        progress *= 100
    return max(0.0, min(progress, 100.0))


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _str_or_none(value: Any) -> str | None:
    if value in (None, ""):
        return None
    return str(value)


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
