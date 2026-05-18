"""Build Discord Rich Presence frames from FAHRPC snapshots."""

from __future__ import annotations

import re
from itertools import cycle

from fahrpc.domain import ClientState, FoldingSnapshot, GpuTelemetry, PresenceFrame, WorkUnit


class PresenceFormatter:
    def __init__(self) -> None:
        self._rotation = cycle(("stats", "work", "gpu", "cpu"))

    def next_frame(self, snapshot: FoldingSnapshot) -> PresenceFrame:
        if snapshot.state == ClientState.OFFLINE:
            return PresenceFrame("Folding@Home offline", "Waiting for fah-client")
        if snapshot.state == ClientState.PAUSED:
            return PresenceFrame("Folding@Home", "Paused")
        if snapshot.state == ClientState.WAITING and not snapshot.units:
            return PresenceFrame("Folding@Home ready", "Waiting for assignment")

        for _ in range(4):
            kind = next(self._rotation)
            if kind == "stats":
                return self._stats_frame(snapshot)
            if kind == "work" and snapshot.units:
                return self._work_frame(snapshot.units)
            if kind == "gpu" and snapshot.hardware.gpus and _has_gpu_units(snapshot):
                return self._gpu_frame(snapshot.hardware.gpus)
            if kind == "cpu" and snapshot.hardware.cpu.name:
                return self._cpu_frame(snapshot)

        return PresenceFrame("Folding@Home", "Synchronizing...")

    def _stats_frame(self, snapshot: FoldingSnapshot) -> PresenceFrame:
        points = snapshot.stats.points or "Synchronizing"
        work_units = snapshot.stats.work_units or "Synchronizing"
        return PresenceFrame(f"pTotal: {points}", f"WUs Completed: {work_units}")

    def _work_frame(self, units: tuple[WorkUnit, ...]) -> PresenceFrame:
        first = units[0]
        details = f"Project {first.project} - {first.progress_percent:.1f}%"
        if len(units) > 1:
            second = units[1]
            return PresenceFrame(
                details,
                f"Project {second.project} - {second.progress_percent:.1f}%",
            )
        status = _friendly_unit_status(first.status)
        return PresenceFrame(details, status)

    def _gpu_frame(self, gpus: tuple[GpuTelemetry, ...]) -> PresenceFrame:
        if len(gpus) == 1:
            gpu = gpus[0]
            util = _percent(gpu.utilization_percent)
            temp = _temperature(gpu.temperature_c)
            return PresenceFrame(f"GPU | {util} - {temp}", gpu.name)

        utils = [gpu.utilization_percent for gpu in gpus if gpu.utilization_percent is not None]
        temps = [gpu.temperature_c for gpu in gpus if gpu.temperature_c is not None]
        util = _percent(sum(utils) // len(utils) if utils else None)
        temp = _temperature(sum(temps) // len(temps) if temps else None)
        names = ", ".join(gpu.name for gpu in gpus)
        return PresenceFrame(f"GPU | avg {util} - {temp}", names)

    def _cpu_frame(self, snapshot: FoldingSnapshot) -> PresenceFrame:
        cpu = snapshot.hardware.cpu
        util = _percent(cpu.utilization_percent)
        temp = _temperature(cpu.temperature_c)
        name = _short_cpu_name(cpu.name or "CPU")
        return PresenceFrame(f"CPU | {util} - {temp}", name)


def _has_gpu_units(snapshot: FoldingSnapshot) -> bool:
    return any(unit.gpus and unit.gpus > 0 for unit in snapshot.units)


def _friendly_unit_status(status: str) -> str:
    labels = {
        "ASSIGN": "Assigning",
        "RUN": "Running",
        "READY": "Ready",
        "DOWNLOAD": "Downloading",
        "UPLOAD": "Uploading",
        "DONE": "Complete",
        "CORE": "Preparing",
        "WAIT": "Waiting",
        "PAUSE": "Paused",
        "DUMP": "Cleaning",
    }
    return labels.get(status, status or "Folding")


def _short_cpu_name(name: str) -> str:
    replacements = (
        ("AMD ", ""),
        ("Intel(R) ", "Intel "),
        (" Core(TM)", ""),
        (" Processor", ""),
        (" CPU", ""),
    )
    short = name
    for old, new in replacements:
        short = short.replace(old, new)
    short = re.sub(r"\s+\d+-Core", "", short)
    return " ".join(short.split())


def _percent(value: float | int | None) -> str:
    if value is None:
        return "N/A"
    return f"{int(value)}%"


def _temperature(value: float | int | None) -> str:
    if value is None:
        return "N/A"
    return f"{int(value)}°C"
