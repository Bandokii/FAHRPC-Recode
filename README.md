# FAHRPC-Recode

Folding@Home status in Discord Rich Presence. Reads the FAH v8 client websocket
directly and pushes work-unit progress, hardware telemetry, and donor stats to
your Discord activity card.

Supports Linux, Windows, and macOS.

Complete recode. The original used a headless Chromium browser to scrape
Folding@Home's web interface and ran on Windows only; this version connects
to the FAH v8 WebSocket directly and runs on Linux, Windows, and macOS.

## Install

### Windows

Download `FAHRPC-Recode-Setup-<version>.exe` from
[Releases](https://github.com/Bandokii/FAHRPC-Recode/releases). The installer
is built from this repository.

Installs per-user to `%LOCALAPPDATA%\Programs\FAHRPC-Recode` — no admin
prompt. Setup offers an optional "Start at login" checkbox that launches
FAHRPC quietly in the system tray.

### Linux / macOS

Requires [uv](https://github.com/astral-sh/uv) and Python 3.12+.

```bash
git clone https://github.com/Bandokii/FAHRPC-Recode.git
cd FAHRPC-Recode
uv sync --extra tray
uv run fahrpc run
```

Discord and the FAH v8 client must be installed separately and running in
the same desktop session.

## Usage

```bash
uv run fahrpc run        # monitor loop, updates Discord every 15s
uv run fahrpc --once     # print one presence frame and exit
uv run fahrpc status     # full diagnostic snapshot
uv run fahrpc doctor     # check FAH, Discord, telemetry, config
uv run fahrpc --quiet run    # suppress per-tick output (service/autostart)
```

## Configuration

The config file is created with defaults on first run:

| OS      | Path                                          |
|---------|-----------------------------------------------|
| Linux   | `~/.config/fahrpc/config.json`                |
| Windows | `%LOCALAPPDATA%\fahrpc\config.json`           |
| macOS   | `~/Library/Application Support/fahrpc/config.json` |

Print the exact path with `fahrpc config path`.

Minimum useful config:

```json
{
  "folding": { "address": "localhost:7396" },
  "telemetry": { "enabled": true },
  "tray": { "enabled": true }
}
```

For Discord buttons, multi-system polling, retry intervals, log files, and
every other option, see [CONFIG.md](CONFIG.md).

## GPU Telemetry

| Platform | NVIDIA                | AMD                          | Apple / Intel       |
|----------|-----------------------|------------------------------|---------------------|
| Linux    | name, util, temp      | name, util, temp             | n/a                 |
| Windows  | name, util, temp      | name only (WMI limitation)   | n/a                 |
| macOS    | n/a (dropped 10.14)   | name only                    | name only           |

CPU temperature shows `N/A` on Windows and Apple Silicon — neither OS exposes
CPU package temperature through a stable API. GPU utilization/temperature on
Linux NVIDIA requires `nvidia-smi`; on Linux AMD requires `amd-smi` (ROCm
5.4+) or `rocm-smi`. Missing tools degrade silently.

## Autostart

### Windows

Use the installer's autostart checkbox.

### Linux (systemd user service)

Create `~/.config/systemd/user/fahrpc.service`:

```ini
[Unit]
Description=FAHRPC Discord Rich Presence monitor
After=network.target graphical-session.target

[Service]
Type=simple
ExecStart=%h/.local/bin/fahrpc run
Restart=on-failure
RestartSec=15

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now fahrpc.service
journalctl --user -u fahrpc.service -f
```

For headless machines without an active graphical login, enable lingering:
`loginctl enable-linger "$USER"`.

### macOS (launchd user agent)

Create `~/Library/LaunchAgents/com.fahrpc.agent.plist` with `ProgramArguments`
pointing at your `fahrpc` binary (`which fahrpc`), then
`launchctl load ~/Library/LaunchAgents/com.fahrpc.agent.plist`.

## Tray on Linux

The default Xorg `pystray` backend does not support tray menus. On KDE Plasma
or similar AppIndicator-capable desktops, install the system bridge packages
and build the venv against system Python:

```bash
sudo pacman -S libappindicator-gtk3 python-gobject   # Arch/CachyOS
uv venv --python /usr/bin/python3 --system-site-packages
uv sync --extra tray
```

Without those, FAHRPC falls back to console mode automatically.

## Issues

Bug reports and feature requests are welcome on the
[GitHub issue tracker](https://github.com/Bandokii/FAHRPC-Recode/issues).
macOS reports are especially valuable — the project has no Apple hardware
for local testing.

## License

[MIT](LICENSE)
