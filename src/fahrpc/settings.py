"""Application settings and on-disk config."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from platformdirs import user_config_dir

APP_NAME = "fahrpc"


@dataclass(frozen=True)
class DiscordSettings:
    client_id: str = "1457701520673079501"
    retry_seconds: int = 15
    buttons: tuple[dict[str, str], ...] = (
        {"label": "Start Folding", "url": "https://foldingathome.org/start-folding/"},
        {"label": "Github", "url": "https://github.com/Bandokii"},
    )


@dataclass(frozen=True)
class FoldingSystemSettings:
    name: str
    address: str


@dataclass(frozen=True)
class FoldingSettings:
    address: str = "localhost:7396"
    update_interval_seconds: int = 15
    offline_retry_seconds: int = 60
    systems: tuple[FoldingSystemSettings, ...] = ()


@dataclass(frozen=True)
class TelemetrySettings:
    enabled: bool = True
    cpu_enabled: bool = True
    gpu_enabled: bool = True


@dataclass(frozen=True)
class StatsSettings:
    enabled: bool = True
    api_base_url: str = "https://api.foldingathome.org"
    cache_ttl_seconds: int = 300
    include_anonymous: bool = False


@dataclass(frozen=True)
class TraySettings:
    enabled: bool = True


VALID_ACCENT_COLORS = ("blue", "cyan", "magenta", "green", "yellow", "red", "white")


@dataclass(frozen=True)
class ConsoleSettings:
    accent_color: str = "blue"
    temp_warn_celsius: int = 50
    temp_critical_celsius: int = 70


@dataclass(frozen=True)
class Settings:
    discord: DiscordSettings = field(default_factory=DiscordSettings)
    folding: FoldingSettings = field(default_factory=FoldingSettings)
    telemetry: TelemetrySettings = field(default_factory=TelemetrySettings)
    stats: StatsSettings = field(default_factory=StatsSettings)
    tray: TraySettings = field(default_factory=TraySettings)
    console: ConsoleSettings = field(default_factory=ConsoleSettings)


def default_config_path() -> Path:
    directory = Path(user_config_dir(APP_NAME))
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "config.json"


def load_settings(path: Path | None = None) -> Settings:
    path = path or default_config_path()
    if not path.exists():
        save_settings(Settings(), path)
        _write_example_config(path.parent / "config.example.json")
        return Settings()

    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Config file must contain a JSON object: {path}")
    return _decode_settings(raw)


def save_settings(settings: Settings, path: Path | None = None) -> None:
    path = path or default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")


def _decode_settings(raw: dict[str, Any]) -> Settings:
    discord = raw.get("discord", {})
    folding = raw.get("folding", {})
    telemetry = raw.get("telemetry", {})
    stats = raw.get("stats", {})
    tray = raw.get("tray", {})
    console = raw.get("console", {})

    if not isinstance(discord, dict):
        raise ValueError("discord config must be an object")
    if not isinstance(folding, dict):
        raise ValueError("folding config must be an object")
    if not isinstance(telemetry, dict):
        raise ValueError("telemetry config must be an object")
    if not isinstance(stats, dict):
        raise ValueError("stats config must be an object")
    if not isinstance(tray, dict):
        raise ValueError("tray config must be an object")
    if not isinstance(console, dict):
        raise ValueError("console config must be an object")

    buttons = discord.get("buttons", DiscordSettings().buttons)
    if not isinstance(buttons, list | tuple):
        raise ValueError("discord.buttons must be a list")
    systems = folding.get("systems", FoldingSettings().systems)
    if not isinstance(systems, list | tuple):
        raise ValueError("folding.systems must be a list")

    accent_color = str(console.get("accent_color", ConsoleSettings().accent_color))
    if accent_color not in VALID_ACCENT_COLORS:
        raise ValueError(f"console.accent_color must be one of: {', '.join(VALID_ACCENT_COLORS)}")
    temp_warn = _positive_int(
        console.get("temp_warn_celsius", ConsoleSettings().temp_warn_celsius),
        "console.temp_warn_celsius",
    )
    temp_critical = _positive_int(
        console.get("temp_critical_celsius", ConsoleSettings().temp_critical_celsius),
        "console.temp_critical_celsius",
    )
    if temp_warn >= temp_critical:
        raise ValueError(
            "console.temp_warn_celsius must be less than console.temp_critical_celsius"
        )

    return Settings(
        discord=DiscordSettings(
            client_id=str(discord.get("client_id", DiscordSettings().client_id)),
            retry_seconds=_positive_int(
                discord.get("retry_seconds", DiscordSettings().retry_seconds),
                "discord.retry_seconds",
            ),
            buttons=tuple(dict(button) for button in buttons),
        ),
        folding=FoldingSettings(
            address=str(folding.get("address", FoldingSettings().address)),
            update_interval_seconds=_positive_int(
                folding.get(
                    "update_interval_seconds",
                    FoldingSettings().update_interval_seconds,
                ),
                "folding.update_interval_seconds",
            ),
            offline_retry_seconds=_positive_int(
                folding.get(
                    "offline_retry_seconds",
                    FoldingSettings().offline_retry_seconds,
                ),
                "folding.offline_retry_seconds",
            ),
            systems=_decode_folding_systems(systems),
        ),
        telemetry=TelemetrySettings(
            enabled=bool(telemetry.get("enabled", TelemetrySettings().enabled)),
            cpu_enabled=bool(telemetry.get("cpu_enabled", TelemetrySettings().cpu_enabled)),
            gpu_enabled=bool(telemetry.get("gpu_enabled", TelemetrySettings().gpu_enabled)),
        ),
        stats=StatsSettings(
            enabled=bool(stats.get("enabled", StatsSettings().enabled)),
            api_base_url=str(stats.get("api_base_url", StatsSettings().api_base_url)).rstrip("/"),
            cache_ttl_seconds=_positive_int(
                stats.get("cache_ttl_seconds", StatsSettings().cache_ttl_seconds),
                "stats.cache_ttl_seconds",
            ),
            include_anonymous=bool(
                stats.get("include_anonymous", StatsSettings().include_anonymous)
            ),
        ),
        tray=TraySettings(
            enabled=bool(tray.get("enabled", TraySettings().enabled)),
        ),
        console=ConsoleSettings(
            accent_color=accent_color,
            temp_warn_celsius=temp_warn,
            temp_critical_celsius=temp_critical,
        ),
    )


def _decode_folding_systems(raw: list[Any] | tuple[Any, ...]) -> tuple[FoldingSystemSettings, ...]:
    systems: list[FoldingSystemSettings] = []
    names: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise ValueError("folding.systems entries must be objects")
        address = str(item.get("address", "")).strip()
        if not address:
            raise ValueError("folding.systems entries require address")
        name = str(item.get("name") or item.get("label") or f"System {index}").strip()
        if not name:
            name = f"System {index}"
        if name in names:
            raise ValueError("folding.systems names must be unique")
        names.add(name)
        systems.append(FoldingSystemSettings(name=name, address=address))
    return tuple(systems)


_EXAMPLE_CONFIG = """\
{
  "_comment": "FAHRPC config reference — copy only the keys you want to change into config.json",
  "discord": {
    "client_id": "1457701520673079501",
    "retry_seconds": 15,
    "buttons": [
      { "label": "Start Folding", "url": "https://foldingathome.org/start-folding/" },
      { "label": "Github", "url": "https://github.com/Bandokii" }
    ]
  },
  "folding": {
    "address": "localhost:7396",
    "update_interval_seconds": 15,
    "offline_retry_seconds": 60,
    "_comment_systems": "Optional: monitor multiple FAH machines. Each needs name and address.",
    "systems": []
  },
  "telemetry": {
    "enabled": true,
    "cpu_enabled": true,
    "gpu_enabled": true
  },
  "stats": {
    "enabled": true,
    "cache_ttl_seconds": 300,
    "_comment_include_anonymous": "Set true to show stats when donor name is Anonymous",
    "include_anonymous": false
  },
  "tray": {
    "enabled": true
  },
  "console": {
    "_comment_accent_color": "Options: blue, cyan, magenta, green, yellow, red, white",
    "accent_color": "blue",
    "_comment_temp": "GPU/CPU temperature coloring thresholds in degrees C",
    "temp_warn_celsius": 50,
    "temp_critical_celsius": 70
  }
}
"""


def _write_example_config(path: Path) -> None:
    if not path.exists():
        path.write_text(_EXAMPLE_CONFIG, encoding="utf-8")


def _positive_int(value: Any, name: str) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if parsed <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return parsed
