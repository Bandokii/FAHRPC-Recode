# FAHRPC Configuration Reference

FAHRPC stores its config as a JSON file. The location depends on your OS:

| OS | Default path |
|----|-------------|
| Linux | `~/.config/fahrpc/config.json` |
| Windows | `%LOCALAPPDATA%\fahrpc\config.json` |
| macOS | `~/Library/Application Support/fahrpc/config.json` |

Print the exact path on your machine:

```bash
fahrpc config path
```

The file is created automatically with defaults on first run. You only need to
add the keys you want to change.

---

## Full default config

```json
{
  "discord": {
    "client_id": "1457701520673079501",
    "retry_seconds": 15,
    "buttons": [
      { "label": "Start Folding", "url": "https://foldingathome.org/start-folding/" },
      { "label": "Github",        "url": "https://github.com/Bandokii" }
    ]
  },
  "folding": {
    "address": "localhost:7396",
    "update_interval_seconds": 15,
    "offline_retry_seconds": 60,
    "systems": []
  },
  "telemetry": {
    "enabled": true,
    "cpu_enabled": true,
    "gpu_enabled": true
  },
  "stats": {
    "enabled": true,
    "api_base_url": "https://api.foldingathome.org",
    "cache_ttl_seconds": 300,
    "include_anonymous": false
  },
  "tray": {
    "enabled": true
  }
}
```

---

## `discord` section

Controls the Discord Rich Presence connection and appearance.

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `client_id` | string | `"1457701520673079501"` | Discord application ID. Change only if you registered your own app. |
| `retry_seconds` | integer > 0 | `15` | How long to wait after a failed Discord connect or update before retrying. |
| `buttons` | array of objects | see below | Up to 2 buttons shown on your Rich Presence card to other users. Each object needs `"label"` (≤ 32 chars) and `"url"`. |

### Button example

```json
"buttons": [
  { "label": "Start Folding", "url": "https://foldingathome.org/start-folding/" },
  { "label": "My GitHub",     "url": "https://github.com/yourname" }
]
```

Buttons are not visible on your own profile — only to other users viewing your
activity card. Discord allows a maximum of 2 buttons.

---

## `folding` section

Controls how FAHRPC connects to one or more Folding@Home v8 clients.

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `address` | string | `"localhost:7396"` | Host and port of the FAH v8 client websocket. Use `"hostname:7396"` to monitor a remote machine. |
| `update_interval_seconds` | integer > 0 | `15` | How often FAHRPC polls FAH and updates Discord presence. Lower values give faster updates but increase CPU usage. |
| `offline_retry_seconds` | integer > 0 | `60` | How long to wait before retrying the FAH websocket after a connection failure. Prevents hammering a stopped client. |
| `systems` | array of objects | `[]` | Optional multi-system list. When non-empty, FAHRPC polls each listed FAH client and cycles Discord frames with `SYSTEM: <name>`. Each object needs `name` and `address`. |

Live work-unit and state context come from configured FAH websocket endpoints.
Donor stats are fetched separately from the public FAH stats API and may reflect
all machines folding under the same donor name, but they are aggregate totals,
not per-machine runtime status.

When `systems` is set, `address` remains as the single-system fallback but the
listed systems are used for `run`, `status`, and `--once`. Hardware telemetry is
only attached to local system addresses such as `localhost`; remote systems use
FAH websocket state/work-unit data plus aggregate donor stats.

### Remote FAH example

```json
"folding": {
  "address": "192.168.1.10:7396",
  "update_interval_seconds": 30,
  "offline_retry_seconds": 120
}
```

### Multi-system example

```json
"folding": {
  "update_interval_seconds": 15,
  "offline_retry_seconds": 60,
  "systems": [
    { "name": "foldbox", "address": "192.168.1.10:7396" },
    { "name": "gaming-pc", "address": "192.168.1.11:7396" }
  ]
}
```

Discord frames cycle by configured system name, for example `SYSTEM: foldbox`
then `SYSTEM: gaming-pc`, with each system's own FAH state/work frame. Hardware
frames use compact generic labels such as `GPU | 90% - 62°C` and
`CPU | 12% - 55°C` so multi-system cycling stays readable instead of filling
Discord with CPU/GPU model names.

---

## `telemetry` section

Controls local hardware probes. Telemetry is always best-effort — missing tools
or unsupported hardware degrade silently, they do not stop the monitor.

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `enabled` | boolean | `true` | Master switch. Set to `false` to disable all telemetry. |
| `cpu_enabled` | boolean | `true` | Collect CPU name, utilization, and temperature via `psutil` and `/proc/cpuinfo`. |
| `gpu_enabled` | boolean | `true` | Collect GPU utilization and temperature. Probes `nvidia-smi` (NVIDIA), `amd-smi` (AMD, ROCm 5.4+), or `rocm-smi` (AMD, older ROCm) if they are on `PATH`. `amd-smi` is preferred over `rocm-smi` when both are present. |

### Disable GPU telemetry example

```json
"telemetry": {
  "enabled": true,
  "cpu_enabled": true,
  "gpu_enabled": false
}
```

---

## `stats` section

Controls fetching your personal Folding@Home donor stats from the public API.

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `enabled` | boolean | `true` | Enable or disable stats fetching entirely. |
| `api_base_url` | string | `"https://api.foldingathome.org"` | Base URL for the FAH stats API. Change only if you are running a local mirror. |
| `cache_ttl_seconds` | integer > 0 | `300` | How long to cache stats before fetching a fresh value. Stats update slowly on the FAH side so 5 minutes is a reasonable default. |
| `include_anonymous` | boolean | `false` | Fetch global anonymous totals instead of personal stats. Not useful for most users. |

---

## `tray` section

Controls whether `fahrpc run` should use the system tray integration when the
optional tray dependencies are installed.

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `enabled` | boolean | `true` | Start FAHRPC with a tray icon when `pystray`, Pillow, and a menu-capable tray backend are available. If those requirements are missing, FAHRPC falls back to the normal console monitor. |

Install the tray dependency group when running from source:

```bash
uv sync --extra dev --extra tray
```

Or from a packaged install:

```bash
pip install "fahrpc[tray]"
```

Linux desktop note: the plain Xorg `pystray` backend does not support tray
menus, which makes it useless for FAHRPC's Restart/Exit controls. On KDE
Plasma, use an AppIndicator/GI-capable tray backend for menu support; otherwise
FAHRPC will skip the tray and print a startup warning instead of showing a
menu-less icon.

### Disable tray example

```json
"tray": {
  "enabled": false
}
```

---

## CLI flags (not in config)

Some options are only available as command-line flags:

| Flag | Description |
|------|-------------|
| `--debug` | Enable DEBUG-level logging to stderr. Without this, the terminal keeps routine logs quiet so the live cycle output stays readable. |
| `--log-file PATH` | Also write INFO/DEBUG logs to a rotating file (rotates at 5 MB, keeps 3 backups). |
| `--once` | Print one presence frame and exit without starting the monitor. |
| `--quiet` | Suppress the startup banner and recurring cycle output during `fahrpc run`; useful for service/backend runs where logs are handled elsewhere. |

### Systemd service with log file

```ini
ExecStart=/home/youruser/.local/bin/fahrpc run --log-file /var/log/fahrpc/fahrpc.log
```

When running under systemd (`JOURNAL_STREAM` is set), FAHRPC omits timestamps
from the stderr format because the journal adds them automatically.

---

## Checking your config

```bash
fahrpc doctor
```

Doctor checks the config path, FAH connection, donor stats, Discord app ID,
and telemetry availability. It exits non-zero if any check fails, making it
useful in scripts and service pre-checks.
