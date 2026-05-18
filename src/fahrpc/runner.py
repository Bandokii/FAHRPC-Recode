"""Application orchestration."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlparse

from fahrpc.console_output import (
    format_console_event,
    format_hardware_startup,
    format_runtime_frame,
)
from fahrpc.diagnostics import (
    build_doctor_checks,
    format_doctor,
    format_status,
    format_system_status,
    has_failures,
)
from fahrpc.discord_presence import DiscordPresence
from fahrpc.domain import ClientState, FoldingSnapshot, HardwareTelemetry, PresenceFrame
from fahrpc.fah_api import FoldingClient
from fahrpc.rich_presence import PresenceFormatter
from fahrpc.settings import Settings, default_config_path
from fahrpc.stats_api import StatsClient
from fahrpc.telemetry import LocalTelemetryProvider

log = logging.getLogger(__name__)


class DiscordTransport(Protocol):
    async def connect(self) -> bool: ...

    async def update(self, frame) -> bool: ...

    async def clear(self) -> None: ...

    async def close(self) -> None: ...


_FAH_BACKOFF_CAP_SECONDS = 600.0


@dataclass
class RetryGate:
    interval_seconds: float
    backoff_max_seconds: float = 0.0  # 0 = fixed interval; >0 = exponential cap
    _next_attempt_at: float = 0.0
    _current_interval: float = field(default=0.0, init=False, repr=False)

    def __post_init__(self) -> None:
        self._current_interval = self.interval_seconds

    def ready(self, now: float) -> bool:
        return now >= self._next_attempt_at

    def mark_failure(self, now: float) -> None:
        self._next_attempt_at = now + self._current_interval
        if self.backoff_max_seconds > 0:
            self._current_interval = min(self._current_interval * 2, self.backoff_max_seconds)

    def mark_success(self) -> None:
        self._next_attempt_at = 0.0
        self._current_interval = self.interval_seconds


@dataclass
class SystemRuntime:
    name: str
    address: str
    client: FoldingClient
    retry_gate: RetryGate
    formatter: PresenceFormatter
    last_snapshot: FoldingSnapshot | None = None


class AppRunner:
    def __init__(
        self,
        settings: Settings,
        *,
        folding: FoldingClient | None = None,
        stats: StatsClient | None = None,
        telemetry: LocalTelemetryProvider | None = None,
        discord: DiscordTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        status_writer: Callable[[str], None] | None = None,
    ) -> None:
        self.settings = settings
        if folding is not None:
            self.folding: FoldingClient | None = folding
        elif settings.folding.systems:
            self.folding = None
        else:
            self.folding = FoldingClient(settings.folding.address)
        self.stats = stats or StatsClient(settings.stats)
        self.telemetry = telemetry or LocalTelemetryProvider(settings.telemetry)
        self.discord = discord or DiscordPresence(settings.discord)
        self.formatter = PresenceFormatter()
        self._sleep = sleep
        self._monotonic = monotonic
        self._status_writer = status_writer
        self._discord_retry = RetryGate(settings.discord.retry_seconds)
        self._fah_retry = RetryGate(
            settings.folding.offline_retry_seconds,
            backoff_max_seconds=_FAH_BACKOFF_CAP_SECONDS,
        )
        self._last_fah_snapshot: FoldingSnapshot | None = None
        self._systems = self._build_systems(settings, folding)
        self._system_index = 0
        self._discord_warning_reported = False
        self._fah_warning_reported = False
        self._hardware_startup_reported = False

    async def preview_once(self) -> str:
        if self._multi_system_enabled:
            snapshots = await self._snapshots()
            frame = self._next_system_frame(snapshots)
            if frame is None:
                return "Folding@Home offline :: No systems reachable"
            return f"{frame.details} :: {frame.state}"
        snapshot = await self._snapshot()
        frame = self.formatter.next_frame(snapshot)
        return f"{frame.details} :: {frame.state}"

    async def status(self) -> str:
        if self._multi_system_enabled:
            return format_system_status(await self._snapshots())
        return format_status(await self._snapshot())

    async def doctor(self) -> tuple[str, bool]:
        if self._multi_system_enabled:
            snapshots = await self._snapshots()
            config_path = default_config_path()
            sections = ["FAHRPC Doctor"]
            failed = False
            for name, snapshot in snapshots:
                checks = build_doctor_checks(self.settings, snapshot, config_path)
                failed = failed or has_failures(checks)
                sections.append("")
                sections.append(f"SYSTEM: {name}")
                sections.extend(f"  {line}" for line in format_doctor(checks).splitlines()[1:])
            return "\n".join(sections), failed

        snapshot = await self._snapshot()
        checks = build_doctor_checks(self.settings, snapshot, default_config_path())
        return format_doctor(checks), has_failures(checks)

    async def run_forever(self) -> None:
        try:
            while True:
                await self._tick()
                await self._sleep(self.settings.folding.update_interval_seconds)
        finally:
            await self.discord.close()

    async def _tick(self) -> None:
        if self._multi_system_enabled:
            await self._tick_systems()
            return

        snapshot = await self._poll_fah()
        self._write_hardware_startup(snapshot)
        frame = self.formatter.next_frame(snapshot)

        if snapshot.state != ClientState.ACTIVE:
            await self.discord.clear()
            self._write_fah_paused(snapshot.state)
            return

        self._write_fah_resumed()

        now = self._monotonic()

        if not self._discord_retry.ready(now):
            log.debug("Discord retry gate active; skipping this tick")
            return

        if not await self.discord.connect():
            log.debug("Discord unavailable; retrying later")
            self._write_discord_warning("Discord not found")
            self._discord_retry.mark_failure(now)
            return
        if not await self.discord.update(frame):
            log.debug("Discord update failed; retrying later")
            self._write_discord_warning("Discord update failed")
            self._discord_retry.mark_failure(now)
            return

        self._discord_retry.mark_success()
        self._write_discord_recovered()
        self._write_status(frame)

    def _write_status(self, frame: PresenceFrame) -> None:
        if self._status_writer is None:
            return
        self._status_writer(
            format_runtime_frame(
                frame,
                accent_color=self.settings.console.accent_color,
                temp_warn_celsius=self.settings.console.temp_warn_celsius,
                temp_critical_celsius=self.settings.console.temp_critical_celsius,
            )
        )

    def _write_hardware_startup(self, snapshot: FoldingSnapshot) -> None:
        if self._status_writer is None or self._hardware_startup_reported:
            return
        self._status_writer(format_hardware_startup(snapshot))
        self._hardware_startup_reported = True

    def _write_system_status(self, frame: PresenceFrame | None) -> None:
        if self._status_writer is None:
            return
        if frame is None:
            frame = PresenceFrame("Folding@Home offline", "No systems reachable")
        self._status_writer(
            format_runtime_frame(
                frame,
                accent_color=self.settings.console.accent_color,
                temp_warn_celsius=self.settings.console.temp_warn_celsius,
                temp_critical_celsius=self.settings.console.temp_critical_celsius,
            )
        )

    def _write_fah_paused(self, state: ClientState) -> None:
        if self._status_writer is None or self._fah_warning_reported:
            return
        state_label = {
            ClientState.PAUSED: "paused",
            ClientState.WAITING: "idle — no work unit assigned",
            ClientState.OFFLINE: "offline",
        }.get(state, str(state))
        self._status_writer(
            format_console_event("warn", f"FAH {state_label} — no active work unit.")
        )
        self._fah_warning_reported = True

    def _write_fah_resumed(self) -> None:
        if self._status_writer is None or not self._fah_warning_reported:
            return
        self._status_writer(format_console_event("ok", "FAH active — folding resumed."))
        self._fah_warning_reported = False

    def _write_discord_warning(self, message: str) -> None:
        if self._status_writer is None or self._discord_warning_reported:
            return
        self._status_writer(
            format_console_event(
                "warn",
                f"{message}.",
                followup=f"Retrying every {self.settings.discord.retry_seconds} seconds...",
            )
        )
        self._discord_warning_reported = True

    def _write_discord_recovered(self) -> None:
        if self._status_writer is None or not self._discord_warning_reported:
            return
        self._status_writer(format_console_event("ok", "Discord connection stable"))
        self._discord_warning_reported = False

    async def _tick_systems(self) -> None:
        snapshots = await self._poll_systems()
        frame = self._next_system_frame(snapshots)
        if frame is None:
            await self.discord.clear()
            return

        now = self._monotonic()
        if not self._discord_retry.ready(now):
            log.debug("Discord retry gate active; skipping this tick")
            return

        if not await self.discord.connect():
            log.debug("Discord unavailable; retrying later")
            self._write_discord_warning("Discord not found")
            self._discord_retry.mark_failure(now)
            return
        if not await self.discord.update(frame):
            log.debug("Discord update failed; retrying later")
            self._write_discord_warning("Discord update failed")
            self._discord_retry.mark_failure(now)
            return

        self._discord_retry.mark_success()
        self._write_discord_recovered()
        self._write_system_status(frame)

    async def _poll_fah(self) -> FoldingSnapshot:
        """Poll FAH with backoff when offline; returns last snapshot during gate."""
        now = self._monotonic()
        if not self._fah_retry.ready(now):
            log.debug("FAH retry gate active; using last known snapshot")
            return self._last_fah_snapshot or FoldingSnapshot(state=ClientState.OFFLINE)

        snapshot = await self._snapshot()
        if snapshot.state == ClientState.OFFLINE:
            log.info("FAH client offline; backing off FAH polling")
            self._fah_retry.mark_failure(now)
        else:
            self._fah_retry.mark_success()
        self._last_fah_snapshot = snapshot
        return snapshot

    async def _poll_systems(self) -> tuple[tuple[str, FoldingSnapshot], ...]:
        return tuple(await asyncio.gather(*(self._poll_system(system) for system in self._systems)))

    async def _snapshots(self) -> tuple[tuple[str, FoldingSnapshot], ...]:
        return tuple(
            await asyncio.gather(
                *(self._snapshot_entry(system) for system in self._systems),
            )
        )

    async def _snapshot_entry(self, system: SystemRuntime) -> tuple[str, FoldingSnapshot]:
        return system.name, await self._snapshot_for(system)

    async def _poll_system(self, system: SystemRuntime) -> tuple[str, FoldingSnapshot]:
        now = self._monotonic()
        if not system.retry_gate.ready(now):
            log.debug("FAH retry gate active for %s; using last known snapshot", system.name)
            return system.name, system.last_snapshot or FoldingSnapshot(state=ClientState.OFFLINE)

        snapshot = await self._snapshot_for(system)
        if snapshot.state == ClientState.OFFLINE:
            log.info("FAH client offline for %s; backing off FAH polling", system.name)
            system.retry_gate.mark_failure(now)
        else:
            system.retry_gate.mark_success()
        system.last_snapshot = snapshot
        return system.name, snapshot

    async def _snapshot(self) -> FoldingSnapshot:
        if self.folding is None:
            raise ValueError("multi-system runner does not have a single FoldingClient")
        snapshot = await self.folding.read_snapshot()
        snapshot = snapshot.with_stats(await self.stats.read_user_stats(snapshot.donor_name))
        return snapshot.with_hardware(await self.telemetry.read())

    async def _snapshot_for(self, system: SystemRuntime) -> FoldingSnapshot:
        snapshot = await system.client.read_snapshot()
        snapshot = snapshot.with_stats(await self.stats.read_user_stats(snapshot.donor_name))
        if _is_local_address(system.address):
            return snapshot.with_hardware(await self.telemetry.read())
        return snapshot.with_hardware(HardwareTelemetry())

    def _next_system_frame(
        self,
        snapshots: tuple[tuple[str, FoldingSnapshot], ...],
    ) -> PresenceFrame | None:
        candidates = [
            (name, snapshot)
            for name, snapshot in snapshots
            if snapshot.state != ClientState.OFFLINE
        ]
        if not candidates:
            return None

        name, snapshot = candidates[self._system_index % len(candidates)]
        self._system_index += 1
        formatter = self._formatter_for(name)
        frame = formatter.next_frame(snapshot)
        return PresenceFrame(f"SYSTEM: {name}", _system_frame_state(frame)).sanitized()

    def _formatter_for(self, name: str) -> PresenceFormatter:
        for system in self._systems:
            if system.name == name:
                return system.formatter
        return self.formatter

    def _build_systems(
        self,
        settings: Settings,
        folding: FoldingClient | None,
    ) -> tuple[SystemRuntime, ...]:
        if folding is not None:
            return (
                _system_runtime(
                    name="Local",
                    address=settings.folding.address,
                    client=folding,
                    retry_seconds=settings.folding.offline_retry_seconds,
                ),
            )
        if not settings.folding.systems:
            if self.folding is None:
                raise ValueError("single-system runner requires a FoldingClient")
            return (
                _system_runtime(
                    name="Local",
                    address=settings.folding.address,
                    client=self.folding,
                    retry_seconds=settings.folding.offline_retry_seconds,
                ),
            )
        return tuple(
            _system_runtime(
                name=system.name,
                address=system.address,
                client=FoldingClient(system.address),
                retry_seconds=settings.folding.offline_retry_seconds,
            )
            for system in settings.folding.systems
        )

    @property
    def _multi_system_enabled(self) -> bool:
        return bool(self.settings.folding.systems)


def _system_runtime(
    *,
    name: str,
    address: str,
    client: FoldingClient,
    retry_seconds: int,
) -> SystemRuntime:
    return SystemRuntime(
        name=name,
        address=address,
        client=client,
        retry_gate=RetryGate(retry_seconds, backoff_max_seconds=_FAH_BACKOFF_CAP_SECONDS),
        formatter=PresenceFormatter(),
    )


def _is_local_address(address: str) -> bool:
    raw = address.strip() or "localhost:7396"
    if raw == ".":
        return True
    if "://" not in raw:
        raw = f"ws://{raw}"
    parsed = urlparse(raw)
    host = (parsed.hostname or "localhost").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


def _system_frame_state(frame: PresenceFrame) -> str:
    if frame.details.startswith(("GPU |", "CPU |")):
        return frame.details
    return f"{frame.details} | {frame.state}"
