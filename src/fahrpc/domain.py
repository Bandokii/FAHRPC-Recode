"""Core data structures for FAHRPC.

This module is deliberately dependency-free. Adapters translate external data
from Folding@Home, hardware tools, and Discord into these plain types before the
rest of the app touches it.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum

DISCORD_TEXT_MAX_CHARS = 128


class ClientState(StrEnum):
    OFFLINE = "offline"
    PAUSED = "paused"
    ACTIVE = "active"
    WAITING = "waiting"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class WorkUnit:
    project: str = "Active"
    progress_percent: float = 0.0
    status: str = ""
    ppd: int | None = None
    eta: str | None = None
    cpus: int | None = None
    gpus: int | None = None


@dataclass(frozen=True)
class FoldingStats:
    points: str | None = None
    work_units: str | None = None


@dataclass(frozen=True)
class CpuTelemetry:
    name: str | None = None
    logical_cores: int | None = None
    utilization_percent: float | None = None
    temperature_c: float | None = None
    fah_allocated_cpus: int | None = None


@dataclass(frozen=True)
class GpuTelemetry:
    name: str
    utilization_percent: int | None = None
    temperature_c: int | None = None


@dataclass(frozen=True)
class HardwareTelemetry:
    cpu: CpuTelemetry = field(default_factory=CpuTelemetry)
    gpus: tuple[GpuTelemetry, ...] = ()


@dataclass(frozen=True)
class FoldingSnapshot:
    state: ClientState = ClientState.UNKNOWN
    machine_name: str | None = None
    client_version: str | None = None
    donor_name: str | None = None
    team: int | None = None
    allocated_cpus: int | None = None
    units: tuple[WorkUnit, ...] = ()
    stats: FoldingStats = field(default_factory=FoldingStats)
    hardware: HardwareTelemetry = field(default_factory=HardwareTelemetry)

    def with_stats(self, stats: FoldingStats) -> FoldingSnapshot:
        return replace(self, stats=stats)

    def with_hardware(self, hardware: HardwareTelemetry) -> FoldingSnapshot:
        cpu = replace(hardware.cpu, fah_allocated_cpus=self.allocated_cpus)
        return replace(self, hardware=replace(hardware, cpu=cpu))


@dataclass(frozen=True)
class PresenceFrame:
    details: str
    state: str

    def sanitized(self) -> PresenceFrame:
        return PresenceFrame(
            details=_sanitize_discord_text(self.details),
            state=_sanitize_discord_text(self.state),
        )


def _sanitize_discord_text(value: str) -> str:
    text = " ".join(value.split()).strip()
    if len(text) <= DISCORD_TEXT_MAX_CHARS:
        return text
    return text[: DISCORD_TEXT_MAX_CHARS - 1].rstrip() + "…"
