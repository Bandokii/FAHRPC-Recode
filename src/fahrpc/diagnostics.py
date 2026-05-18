"""Human-readable status and doctor output."""

from __future__ import annotations

from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from time import strftime

from fahrpc.domain import ClientState, FoldingSnapshot, GpuTelemetry, WorkUnit
from fahrpc.rich_presence import PresenceFormatter
from fahrpc.settings import Settings


@dataclass(frozen=True)
class Check:
    level: str
    name: str
    detail: str

    @property
    def failed(self) -> bool:
        return self.level == "FAIL"


def format_status(snapshot: FoldingSnapshot) -> str:
    """Return a concise multi-line status summary."""

    formatter = PresenceFormatter()
    frame = formatter.next_frame(snapshot)
    prefix = _timestamp()
    fah_level = (
        "[OK]" if snapshot.state not in {ClientState.OFFLINE, ClientState.UNKNOWN} else "[!]"
    )
    assignment_level = "[+]" if snapshot.state == ClientState.ACTIVE else "[*]"
    gpu_prefix = " " * len(f" {prefix} ")
    fah_detail = f"{_state_label(snapshot.state)}{_machine_suffix(snapshot)}"
    lines = [
        "FAHRPC Status",
        f" {prefix} {fah_level} FAH client: {fah_detail}",
        f" {prefix} [+] Donor: {_donor_line(snapshot)}",
        f" {prefix} [OK] Stats: {_stats_line(snapshot)}",
        f" {prefix} {assignment_level} Work: {_work_line(snapshot.units)}",
        f" {prefix} [*] CPU: {_cpu_line(snapshot)}",
        f"{gpu_prefix}└─ GPU: {_gpu_line(snapshot.hardware.gpus)}",
        f" {prefix} FAHRPC - {frame.details} :: {frame.state}",
    ]
    return "\n".join(lines)


def format_system_status(snapshots: tuple[tuple[str, FoldingSnapshot], ...]) -> str:
    """Return status summaries for multiple monitored FAH systems."""
    lines = ["FAHRPC Systems"]
    for name, snapshot in snapshots:
        lines.append("")
        lines.append(f"SYSTEM: {name}")
        lines.extend(f"  {line}" for line in format_status(snapshot).splitlines())
    return "\n".join(lines)


def build_doctor_checks(
    settings: Settings,
    snapshot: FoldingSnapshot,
    config_path: Path,
) -> list[Check]:
    checks = [
        _config_check(config_path),
        _fah_check(snapshot),
        _donor_check(snapshot),
        _stats_check(settings, snapshot),
        _discord_client_id_check(settings),
        _pypresence_check(),
        _cpu_telemetry_check(settings, snapshot),
        _gpu_telemetry_check(settings, snapshot),
        _assignment_check(snapshot),
    ]
    return checks


def format_doctor(checks: list[Check]) -> str:
    width = max((len(check.name) for check in checks), default=0)
    lines = ["FAHRPC Doctor"]
    for check in checks:
        lines.append(f"[{check.level}] {check.name.ljust(width)}  {check.detail}")
    return "\n".join(lines)


def has_failures(checks: list[Check]) -> bool:
    return any(check.failed for check in checks)


def _config_check(config_path: Path) -> Check:
    if config_path.exists():
        return Check("PASS", "Config file", str(config_path))
    return Check("WARN", "Config file", f"will be created at {config_path}")


def _fah_check(snapshot: FoldingSnapshot) -> Check:
    if snapshot.state == ClientState.OFFLINE:
        return Check("FAIL", "FAH client", "not reachable on configured address")
    if snapshot.state == ClientState.UNKNOWN:
        return Check("WARN", "FAH client", "reachable but state could not be determined")
    version = f" v{snapshot.client_version}" if snapshot.client_version else ""
    return Check("PASS", "FAH client", f"{snapshot.state.value}{version}")


def _donor_check(snapshot: FoldingSnapshot) -> Check:
    if not snapshot.donor_name:
        return Check("WARN", "Donor", "not reported by FAH client")
    if snapshot.donor_name == "Anonymous":
        return Check("WARN", "Donor", "Anonymous; personal stats are skipped by default")
    team = f" team {snapshot.team}" if snapshot.team is not None else ""
    return Check("PASS", "Donor", f"{snapshot.donor_name}{team}")


def _stats_check(settings: Settings, snapshot: FoldingSnapshot) -> Check:
    if not settings.stats.enabled:
        return Check("WARN", "Stats API", "disabled in config")
    if snapshot.donor_name == "Anonymous" and not settings.stats.include_anonymous:
        return Check("WARN", "Stats API", "skipped for Anonymous donor")
    if snapshot.stats.points or snapshot.stats.work_units:
        return Check("PASS", "Stats API", _stats_line(snapshot))
    if not snapshot.donor_name:
        return Check("WARN", "Stats API", "no donor name available")
    return Check("WARN", "Stats API", "no stats available yet")


def _discord_client_id_check(settings: Settings) -> Check:
    if settings.discord.client_id.strip():
        return Check("PASS", "Discord app", "client ID configured")
    return Check("FAIL", "Discord app", "client ID is empty")


def _pypresence_check() -> Check:
    if find_spec("pypresence") is not None:
        return Check("PASS", "Discord library", "pypresence import available")
    return Check("FAIL", "Discord library", "pypresence is not installed")


def _cpu_telemetry_check(settings: Settings, snapshot: FoldingSnapshot) -> Check:
    if not settings.telemetry.enabled or not settings.telemetry.cpu_enabled:
        return Check("WARN", "CPU telemetry", "disabled in config")
    cpu = snapshot.hardware.cpu
    if cpu.name or cpu.logical_cores:
        return Check("PASS", "CPU telemetry", _cpu_line(snapshot))
    return Check("WARN", "CPU telemetry", "no CPU telemetry available")


def _gpu_telemetry_check(settings: Settings, snapshot: FoldingSnapshot) -> Check:
    if not settings.telemetry.enabled or not settings.telemetry.gpu_enabled:
        return Check("WARN", "GPU telemetry", "disabled in config")
    if snapshot.hardware.gpus:
        return Check("PASS", "GPU telemetry", _gpu_line(snapshot.hardware.gpus))
    return Check("WARN", "GPU telemetry", "no GPU telemetry available")


def _assignment_check(snapshot: FoldingSnapshot) -> Check:
    if snapshot.state == ClientState.ACTIVE:
        return Check("PASS", "Assignment", _work_line(snapshot.units))
    if snapshot.state == ClientState.WAITING:
        return Check("WARN", "Assignment", _work_line(snapshot.units))
    if snapshot.state == ClientState.PAUSED:
        return Check("WARN", "Assignment", "client is paused")
    return Check("WARN", "Assignment", "no work assignment information")


def _state_label(state: ClientState) -> str:
    return state.value


def _timestamp() -> str:
    return f"[{strftime('%H:%M:%S')}]"


def _machine_suffix(snapshot: FoldingSnapshot) -> str:
    parts = []
    if snapshot.machine_name:
        parts.append(snapshot.machine_name)
    if snapshot.client_version:
        parts.append(f"v{snapshot.client_version}")
    return f" ({', '.join(parts)})" if parts else ""


def _donor_line(snapshot: FoldingSnapshot) -> str:
    donor = snapshot.donor_name or "Unknown"
    team = f" / team {snapshot.team}" if snapshot.team is not None else ""
    return f"{donor}{team}"


def _stats_line(snapshot: FoldingSnapshot) -> str:
    points = snapshot.stats.points or "N/A"
    work_units = snapshot.stats.work_units or "N/A"
    return f"{points} points / {work_units} WUs"


def _work_line(units: tuple[WorkUnit, ...]) -> str:
    if not units:
        return "no units"
    first = units[0]
    project = first.project
    cpus = f", {first.cpus} CPUs" if first.cpus is not None else ""
    gpus = f", {first.gpus} GPUs" if first.gpus is not None else ""
    return (
        f"{first.status or 'UNKNOWN'} project {project} ({first.progress_percent:.1f}%{cpus}{gpus})"
    )


def _cpu_line(snapshot: FoldingSnapshot) -> str:
    cpu = snapshot.hardware.cpu
    name = cpu.name or "Unknown CPU"
    cores = f", {cpu.logical_cores} logical cores" if cpu.logical_cores else ""
    util = _percent(cpu.utilization_percent)
    temp = _temperature(cpu.temperature_c)
    allocated = cpu.fah_allocated_cpus or snapshot.allocated_cpus
    fah = f", FAH CPUs {allocated}" if allocated is not None else ""
    return f"{name}{cores}, {util}, {temp}{fah}"


def _gpu_line(gpus: tuple[GpuTelemetry, ...]) -> str:
    if not gpus:
        return "no GPUs"
    return "; ".join(
        f"{gpu.name}, {_percent(gpu.utilization_percent)}, {_temperature(gpu.temperature_c)}"
        for gpu in gpus
    )


def _percent(value: float | int | None) -> str:
    if value is None:
        return "N/A"
    return f"{int(value)}%"


def _temperature(value: float | int | None) -> str:
    if value is None:
        return "N/A"
    return f"{int(value)}c"
