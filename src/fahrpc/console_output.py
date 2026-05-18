"""Console presentation helpers for the long-running monitor."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from time import strftime

from fahrpc.domain import FoldingSnapshot, GpuTelemetry, PresenceFrame

_ANSI_RE = re.compile(r"\033\[[0-9;]*m")

RESET = "\033[0m"
WHITE = "\033[97m"
GRAY = "\033[90m"
MAGENTA = "\033[95m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
ORANGE = "\033[38;5;208m"
LIGHT_BLUE = "\033[94m"
CYAN = "\033[96m"

_ACCENT_CODES: dict[str, str] = {
    "blue": LIGHT_BLUE,
    "cyan": CYAN,
    "magenta": MAGENTA,
    "green": GREEN,
    "yellow": YELLOW,
    "red": RED,
    "white": WHITE,
}

_BRAND_SPLIT = 27
_BRAND_WIDTH = 52
_BRAND_LEFT_EDGE = 5
_BRAND_RIGHT_EDGE = 48
_DIVIDER_CENTER_WIDTH = 2
_FOLLOWUP_PADDING = " " * 13


def strip_ansi(text: str) -> str:
    """Return text without ANSI escape codes."""
    return _ANSI_RE.sub("", text)


def enable_ansi_on_windows() -> None:
    """Enable ANSI colors on Windows consoles when possible."""
    if sys.platform != "win32":
        return
    try:
        os.system("color")
    except Exception:
        return


def format_startup_banner(
    *,
    config_path: Path,
    update_interval_seconds: int,
    show_tray_hint: bool = False,
    use_color: bool = True,
    accent_color: str = "blue",
) -> str:
    """Return the one-time startup banner for `fahrpc run`."""
    color = _palette(use_color, accent_color)
    banner_lines = (
        "     ______  ___   _   _   ______ ______  _____     ",
        "     |  ___|/ _ \\ | | | |  | ___ \\| ___ \\/  __ \\    ",
        "     | |_  / /_\\ \\| |_| |  | |_/ /| |_/ /| /  \\/    ",
        "     |  _| |  _  ||  _  |  |    / |  __/ | |        ",
        "     | |   | | | || | | |  | |\\ \\ | |    | \\__/\\   ",
        "     \\_|   \\_| |_/\\_| |_/  \\_| \\_|\\_|     \\____/    ",
    )
    lines = [
        "",
        *(_brand_line(line, color) for line in banner_lines),
        f"{color.gray}{_recode_padding()}Recode{color.reset}",
        _divider(color),
        "",
    ]
    if show_tray_hint:
        lines.append(
            format_console_event(
                "hint",
                "Hide this window: tray icon -> Hide Console.",
                use_color=use_color,
            )
        )
    lines += [
        format_console_event(
            "info",
            "Starting FAHRPC monitor...",
            use_color=use_color,
        ),
        format_console_event(
            "ok",
            f"Config: {_short_path(config_path)}",
            use_color=use_color,
        ),
        format_console_event(
            "info",
            f"Discord cycle interval: {update_interval_seconds}s",
            use_color=use_color,
        ),
    ]
    return "\n".join(lines)


def format_runtime_frame(
    frame: PresenceFrame,
    *,
    use_color: bool = True,
    accent_color: str = "blue",
    temp_warn_celsius: int = 50,
    temp_critical_celsius: int = 70,
) -> str:
    """Return one compact runtime line for a Discord Rich Presence frame."""
    color = _palette(use_color, accent_color)
    body = _runtime_body(
        frame, color, temp_warn=temp_warn_celsius, temp_critical=temp_critical_celsius
    )
    return f" {_timestamp(color)} {_brand(color)} - {body}"


def format_hardware_startup(snapshot: FoldingSnapshot, *, use_color: bool = True) -> str:
    """Return original-style hardware discovery lines for monitor startup."""
    color = _palette(use_color)
    nvidia = tuple(gpu for gpu in snapshot.hardware.gpus if _gpu_vendor(gpu) == "nvidia")
    amd = tuple(gpu for gpu in snapshot.hardware.gpus if _gpu_vendor(gpu) == "amd")

    lines = [
        format_console_event(
            "info",
            "Initializing Hardware Monitor...",
            use_color=use_color,
        ),
        _gpu_found_line("Nvidia", nvidia, color),
        *_gpu_child_lines(nvidia, color),
        _gpu_found_line("AMD", amd, color),
        *_gpu_child_lines(amd, color),
    ]
    return "\n".join(lines)


def _runtime_body(
    frame: PresenceFrame,
    color: _Palette,
    *,
    temp_warn: int = 50,
    temp_critical: int = 70,
) -> str:
    if match := re.fullmatch(r"Project (.+) - ([0-9.]+%)", frame.details):
        project, progress = match.groups()
        status = "" if frame.state == "Running" else f" {_separator()} {frame.state}"
        return (
            f"{color.white}Project{color.reset} {_separator()} "
            f"{project} - {color.white}{progress}{color.reset}{status}"
        )

    if frame.details.startswith("GPU |"):
        metrics = frame.details.removeprefix("GPU |").strip()
        nc = _vendor_color(frame.state, color)
        return _hardware_body(
            _short_gpu_name(frame.state),
            metrics,
            color,
            name_color=nc,
            temp_warn=temp_warn,
            temp_critical=temp_critical,
        )

    if frame.details.startswith("CPU |"):
        metrics = frame.details.removeprefix("CPU |").strip()
        nc = _vendor_color(frame.state, color)
        return _hardware_body(
            _short_cpu_name(frame.state),
            metrics,
            color,
            name_color=nc,
            temp_warn=temp_warn,
            temp_critical=temp_critical,
        )

    if frame.details.startswith("pTotal:"):
        points = frame.details.removeprefix("pTotal:").strip()
        work_units = frame.state.removeprefix("WUs Completed:").strip()
        return f"{color.white}pTotal{color.reset} {_separator()} {points} pts - {work_units} WUs"

    if frame.details.startswith("SYSTEM:"):
        return f"{frame.details} {_separator()} {frame.state}"

    return f"{frame.details} {_separator()} {frame.state}"


def _hardware_body(
    name: str,
    metrics: str,
    color: _Palette,
    *,
    name_color: str,
    temp_warn: int = 50,
    temp_critical: int = 70,
) -> str:
    return (
        f"{name_color}{name}{color.reset} {_separator()} "
        f"{_color_metrics(metrics, color, temp_warn=temp_warn, temp_critical=temp_critical)}"
    )


def _vendor_color(name: str, color: _Palette) -> str:
    n = name.lower()
    if any(t in n for t in ("nvidia", "geforce", "rtx", "gtx")):
        return color.green
    if any(t in n for t in ("amd", "radeon", "rx ", "ryzen", "threadripper", "epyc")):
        return color.orange
    if any(t in n for t in ("intel", "core i", "xeon", "arc ")):
        return color.light_blue
    return color.white


def _color_metrics(
    metrics: str,
    color: _Palette,
    *,
    temp_warn: int = 50,
    temp_critical: int = 70,
) -> str:
    match = re.fullmatch(r"(.+?) - (.+)", metrics)
    if not match:
        return metrics
    util, temp = match.groups()
    tc = _temperature_color(temp, color, warn=temp_warn, critical=temp_critical)
    return f"{util} - {tc}{temp}{color.reset}"


def _temperature_color(temp: str, color: _Palette, *, warn: int = 50, critical: int = 70) -> str:
    match = re.search(r"-?\d+", temp)
    if not match:
        return color.white
    value = int(match.group(0))
    if value < warn:
        return color.green
    if value < critical:
        return color.yellow
    return color.red


def _brand(color: _Palette) -> str:
    return f"{color.accent}FAH{color.white}RPC{color.reset}"


def format_console_event(
    level: str,
    message: str,
    *,
    followup: str | None = None,
    use_color: bool = True,
) -> str:
    """Return a timestamped one-line console event."""
    color = _palette(use_color)
    tag, tag_color = {
        "ok": ("[OK]", color.green),
        "hint": ("[!]", color.green),
        "warn": ("[!]", color.yellow),
        "error": ("[!]", color.red),
        "info": ("[*]", color.white),
    }.get(level, ("[*]", color.white))
    line = f" {_timestamp(color)} {tag_color}{tag} {message}{color.reset}"
    if followup is None:
        return line
    return f"{line}\n{_FOLLOWUP_PADDING}{tag_color}└─ {followup}{color.reset}"


def _timestamp(color: _Palette) -> str:
    return f"{color.white}[{strftime('%H:%M:%S')}]{color.reset}"


def _divider(color: _Palette) -> str:
    line = "═"
    try:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        line.encode(encoding)
    except UnicodeEncodeError:
        line = "-"
    total_side = _BRAND_RIGHT_EDGE - _BRAND_LEFT_EDGE - _DIVIDER_CENTER_WIDTH
    accent_width = total_side // 2
    white_width = total_side - accent_width
    return (
        f"{' ' * _BRAND_LEFT_EDGE}"
        f"{color.accent}{line * accent_width}"
        f"{color.gray}{line * _DIVIDER_CENTER_WIDTH}"
        f"{color.white}{line * white_width}"
        f"{color.reset}"
    )


def _brand_line(line: str, color: _Palette) -> str:
    padded = line.ljust(_BRAND_WIDTH)
    return f"{color.accent}{padded[:_BRAND_SPLIT]}{color.white}{padded[_BRAND_SPLIT:]}{color.reset}"


def _short_path(path: Path) -> str:
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _recode_padding() -> str:
    return " " * (_BRAND_RIGHT_EDGE - len("Recode"))


def _separator() -> str:
    sep = "│"
    try:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        sep.encode(encoding)
    except UnicodeEncodeError:
        return "|"
    return sep


def _gpu_found_line(label: str, gpus: tuple[GpuTelemetry, ...], color: _Palette) -> str:
    marker = "[+]" if gpus else "[-]"
    marker_color = color.green if gpus else color.yellow
    return (
        f" {_timestamp(color)} {marker_color}{marker} Found {label} GPU: {len(gpus)}{color.reset}"
    )


def _gpu_child_lines(gpus: tuple[GpuTelemetry, ...], color: _Palette) -> list[str]:
    return [
        f"{_FOLLOWUP_PADDING}{color.green}└─ {_short_gpu_name(gpu.name)}{color.reset}"
        for gpu in gpus
    ]


def _gpu_vendor(gpu: GpuTelemetry) -> str:
    name = gpu.name.lower()
    if any(token in name for token in ("nvidia", "geforce", "rtx", "gtx")):
        return "nvidia"
    if any(token in name for token in ("amd", "radeon", "rx ")):
        return "amd"
    return "unknown"


def _short_cpu_name(name: str) -> str:
    shortened = name
    replacements = (
        ("Ryzen 9", "R9"),
        ("Ryzen 7", "R7"),
        ("Ryzen 5", "R5"),
        ("Ryzen 3", "R3"),
        ("Core i9", "i9"),
        ("Core i7", "i7"),
        ("Core i5", "i5"),
        ("Core i3", "i3"),
        ("Intel ", ""),
    )
    for old, new in replacements:
        shortened = shortened.replace(old, new)
    return " ".join(shortened.split())


def _short_gpu_name(name: str) -> str:
    shortened = name
    replacements = (
        ("NVIDIA GeForce ", ""),
        ("Nvidia GeForce ", ""),
        ("nvidia geforce ", ""),
        ("NVIDIA ", ""),
        ("Nvidia ", ""),
        ("AMD Radeon ", "Radeon "),
        ("Advanced Micro Devices, Inc. [AMD/ATI] ", ""),
    )
    for old, new in replacements:
        shortened = shortened.replace(old, new)
    return " ".join(shortened.split())


class _Palette:
    def __init__(self, enabled: bool) -> None:
        self.reset = RESET if enabled else ""
        self.white = WHITE if enabled else ""
        self.gray = GRAY if enabled else ""
        self.magenta = MAGENTA if enabled else ""
        self.green = GREEN if enabled else ""
        self.yellow = YELLOW if enabled else ""
        self.red = RED if enabled else ""
        self.orange = ORANGE if enabled else ""
        self.light_blue = LIGHT_BLUE if enabled else ""
        self.accent = LIGHT_BLUE if enabled else ""


def _palette(use_color: bool, accent_color: str = "blue") -> _Palette:
    palette = _Palette(use_color and "NO_COLOR" not in os.environ)
    palette.accent = _ACCENT_CODES.get(accent_color, LIGHT_BLUE) if palette.accent else ""
    return palette
