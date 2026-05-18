"""Cross-platform hardware telemetry providers."""

from __future__ import annotations

import asyncio
import json
import platform
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from fahrpc.domain import CpuTelemetry, GpuTelemetry, HardwareTelemetry
from fahrpc.settings import TelemetrySettings


class TelemetryProvider(Protocol):
    async def read(self) -> HardwareTelemetry: ...


@dataclass(frozen=True)
class LocalTelemetryProvider:
    settings: TelemetrySettings

    async def read(self) -> HardwareTelemetry:
        if not self.settings.enabled:
            return HardwareTelemetry()

        cpu = await read_cpu() if self.settings.cpu_enabled else CpuTelemetry()
        gpus = await read_gpus() if self.settings.gpu_enabled else ()
        return HardwareTelemetry(cpu=cpu, gpus=gpus)


async def read_cpu() -> CpuTelemetry:
    return await asyncio.to_thread(_read_cpu_sync)


async def read_gpus() -> tuple[GpuTelemetry, ...]:
    nvidia = await asyncio.to_thread(_read_nvidia_smi) if shutil.which("nvidia-smi") else ()
    # Prefer amd-smi (ROCm 5.4+) over the older rocm-smi when both are present.
    # On Windows with neither tool present, fall back to WMI (name-only).
    # On macOS, system_profiler reports all GPU models (name-only, no util/temp).
    if shutil.which("amd-smi"):
        amd = await asyncio.to_thread(_read_amd_smi)
    elif shutil.which("rocm-smi"):
        amd = await asyncio.to_thread(_read_rocm_smi)
    elif platform.system() == "Windows":
        amd = await asyncio.to_thread(_read_windows_amd_gpus)
    elif platform.system() == "Darwin":
        amd = await asyncio.to_thread(_read_macos_gpus)
    else:
        amd = ()
    return nvidia + amd


def _read_cpu_sync() -> CpuTelemetry:
    return CpuTelemetry(
        name=_cpu_name(),
        logical_cores=_logical_cores(),
        utilization_percent=_cpu_percent(),
        temperature_c=_cpu_temperature(),
    )


def _cpu_name() -> str | None:
    system = platform.system()
    if system == "Linux":
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.exists():
            for line in cpuinfo.read_text(errors="ignore").splitlines():
                key, _, value = line.partition(":")
                if key.strip() == "model name" and value.strip():
                    return value.strip()
    elif system == "Windows":
        name = _cpu_name_windows()
        if name:
            return name
    elif system == "Darwin":
        name = _cpu_name_macos()
        if name:
            return name
    return platform.processor() or None


def _cpu_name_windows() -> str | None:
    # HKLM\HARDWARE\DESCRIPTION\System\CentralProcessor\0\ProcessorNameString
    # is the canonical registry location for the CPU brand string on Windows.
    try:
        import winreg  # type: ignore[import-not-found]  # noqa: PLC0415

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
        return str(name).strip() or None
    except Exception:
        return None


def _cpu_name_macos() -> str | None:
    # machdep.cpu.brand_string is the standard sysctl key for CPU brand on macOS.
    try:
        result = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.brand_string"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
        if result.returncode == 0:
            return result.stdout.strip() or None
    except Exception:
        pass
    return None


def _logical_cores() -> int | None:
    try:
        import os

        return os.cpu_count()
    except Exception:
        return None


def _cpu_percent() -> float | None:
    try:
        import psutil

        return float(psutil.cpu_percent(interval=None))
    except Exception:
        return None


def _cpu_temperature() -> float | None:
    try:
        import psutil

        sensors = psutil.sensors_temperatures(fahrenheit=False)
    except Exception:
        return None

    preferred = ("k10temp", "coretemp", "cpu_thermal", "acpitz")
    for name in preferred:
        for sample in sensors.get(name, []):
            if sample.current is not None:
                return float(sample.current)
    for entries in sensors.values():
        for sample in entries:
            if sample.current is not None:
                return float(sample.current)
    return None


def _read_nvidia_smi() -> tuple[GpuTelemetry, ...]:
    command = [
        "nvidia-smi",
        "--query-gpu=name,utilization.gpu,temperature.gpu",
        "--format=csv,noheader,nounits",
    ]
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
    except Exception:
        return ()
    if result.returncode != 0:
        return ()

    samples: list[GpuTelemetry] = []
    for line in result.stdout.splitlines():
        name, utilization, temperature = _split_nvidia_smi_line(line)
        if name is None:
            continue
        samples.append(
            GpuTelemetry(
                name=name.replace("NVIDIA GeForce ", "Nvidia ")
                .replace("NVIDIA ", "Nvidia ")
                .strip(),
                utilization_percent=_parse_int(utilization),
                temperature_c=_parse_int(temperature),
            )
        )
    return tuple(samples)


def _split_nvidia_smi_line(line: str) -> tuple[str | None, str, str]:
    parts = [part.strip() for part in line.split(",")]
    if len(parts) != 3:
        return None, "", ""
    return parts[0], parts[1], parts[2]


def _parse_int(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def _read_rocm_smi() -> tuple[GpuTelemetry, ...]:
    command = ["rocm-smi", "--showproductname", "--showuse", "--showtemp", "--json"]
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=5)
    except Exception:
        return ()
    if result.returncode != 0:
        return ()
    return _parse_rocm_smi_json(result.stdout)


def _parse_rocm_smi_json(text: str) -> tuple[GpuTelemetry, ...]:
    try:
        data = json.loads(text)
    except ValueError:
        return ()
    if not isinstance(data, dict):
        return ()

    gpus: list[GpuTelemetry] = []
    for key, card in data.items():
        if not key.startswith("card"):
            continue
        if not isinstance(card, dict):
            continue
        gpus.append(
            GpuTelemetry(
                name=_rocm_card_name(card, key),
                utilization_percent=_rocm_int(card, ("GPU use (%)",)),
                temperature_c=_rocm_int(
                    card,
                    (
                        "Temperature (Sensor junction) (C)",
                        "Temperature (Sensor edge) (C)",
                        "Temperature (Sensor mem) (C)",
                    ),
                ),
            )
        )
    return tuple(gpus)


def _rocm_card_name(card: dict, fallback: str) -> str:
    for key in ("Card series", "Card model"):
        name = card.get(key)
        if isinstance(name, str) and name.strip():
            return name.strip()
    return fallback


def _rocm_int(card: dict, keys: tuple[str, ...]) -> int | None:
    for key in keys:
        val = card.get(key)
        if val is None:
            continue
        try:
            return int(float(str(val)))
        except (ValueError, TypeError):
            continue
    return None


def _read_amd_smi() -> tuple[GpuTelemetry, ...]:
    """Probe AMD GPUs using amd-smi (ROCm 5.4+).

    amd-smi monitor --json emits one snapshot covering all GPUs and exits
    immediately (no --watch flag).  Output: {"gpu_info_list": [...], ...}
    """
    command = ["amd-smi", "monitor", "--json"]
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=5)
    except Exception:
        return ()
    if result.returncode != 0:
        return ()
    return _parse_amd_smi_json(result.stdout)


def _parse_amd_smi_json(text: str) -> tuple[GpuTelemetry, ...]:
    """Parse amd-smi monitor --json output.

    Expected structure (keys confirmed from amdsmi_commands.py source):
      {"gpu_info_list": [{"gpu_id": 0, "market_name": "Radeon RX 7900 XTX",
                          "gfx_util": 42, "temp": 48}, ...]}
    """
    try:
        data = json.loads(text)
    except ValueError:
        return ()
    if not isinstance(data, dict):
        return ()

    gpu_list = data.get("gpu_info_list")
    if not isinstance(gpu_list, list):
        return ()

    gpus: list[GpuTelemetry] = []
    for card in gpu_list:
        if not isinstance(card, dict):
            continue
        raw_name = card.get("market_name")
        if isinstance(raw_name, str) and raw_name.strip() and raw_name.strip() != "N/A":
            name = raw_name.strip()
        else:
            name = f"AMD GPU {card.get('gpu_id', '?')}"
        gpus.append(
            GpuTelemetry(
                name=name,
                utilization_percent=_amd_smi_int(card.get("gfx_util")),
                temperature_c=_amd_smi_int(card.get("temp")),
            )
        )
    return tuple(gpus)


def _amd_smi_int(value: object) -> int | None:
    if value is None or str(value) == "N/A":
        return None
    try:
        return int(float(str(value)))
    except (ValueError, TypeError):
        return None


def _read_windows_amd_gpus() -> tuple[GpuTelemetry, ...]:
    # Windows fallback when amd-smi and rocm-smi are absent.
    # Win32_VideoController exposes GPU names only — no utilization or temperature
    # fields exist in this WMI class. Use Get-CimInstance (works on all Windows
    # 10/11 versions; wmic was removed in Windows 11 24H2).
    try:
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "(Get-CimInstance Win32_VideoController).Name",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except Exception:
        return ()
    if result.returncode != 0:
        return ()
    return _parse_windows_gpu_names(result.stdout)


def _parse_windows_gpu_names(text: str) -> tuple[GpuTelemetry, ...]:
    gpus: list[GpuTelemetry] = []
    for line in text.splitlines():
        name = line.strip()
        if name and _is_amd_gpu_name(name):
            gpus.append(GpuTelemetry(name=name))
    return tuple(gpus)


def _is_amd_gpu_name(name: str) -> bool:
    lower = name.lower()
    return "radeon" in lower or ("amd" in lower and "gpu" in lower)


def _read_macos_gpus() -> tuple[GpuTelemetry, ...]:
    # system_profiler SPDisplaysDataType reports all GPU models on macOS —
    # Apple Silicon integrated, AMD discrete, Intel integrated — via the
    # "Chipset Model:" field. Utilization and temperature are not available
    # without elevated privileges, so this is name-only like Windows WMI.
    try:
        result = subprocess.run(
            ["system_profiler", "SPDisplaysDataType"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except Exception:
        return ()
    if result.returncode != 0:
        return ()
    return _parse_system_profiler_gpu_names(result.stdout)


def _parse_system_profiler_gpu_names(text: str) -> tuple[GpuTelemetry, ...]:
    gpus: list[GpuTelemetry] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Chipset Model:"):
            name = stripped.removeprefix("Chipset Model:").strip()
            if name:
                gpus.append(GpuTelemetry(name=name))
    return tuple(gpus)
