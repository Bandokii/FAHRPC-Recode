"""Command-line entry point."""

from __future__ import annotations

import argparse
import asyncio
import logging
import logging.handlers
import os
import platform
import signal
import sys

from fahrpc.runner import AppRunner
from fahrpc.settings import Settings, default_config_path, load_settings


def configure_logging(*, debug: bool, log_file: str | None = None) -> None:
    """Set up root logger.

    Uses a compact format when running under systemd (JOURNAL_STREAM is set)
    because the journal adds timestamps and levels itself.  Adds a rotating
    file handler when log_file is given.
    """
    level = logging.DEBUG if debug else logging.INFO
    stderr_level = logging.DEBUG if debug else logging.WARNING
    under_systemd = "JOURNAL_STREAM" in os.environ
    fmt = (
        "%(levelname)s %(name)s: %(message)s"
        if under_systemd
        else "%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    root = logging.getLogger()
    root.setLevel(level)

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setLevel(stderr_level)
    stderr_handler.setFormatter(logging.Formatter(fmt))
    root.addHandler(stderr_handler)

    if log_file:
        file_handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        root.addHandler(file_handler)


def _version_string() -> str:
    try:
        from importlib.metadata import version

        return version("fahrpc")
    except Exception:
        return "0.1.0"


def _request_shutdown(loop: asyncio.AbstractEventLoop) -> None:
    for task in asyncio.all_tasks(loop):
        task.cancel()


async def _run_with_signals(runner: AppRunner) -> None:
    loop = asyncio.get_running_loop()
    if hasattr(signal, "SIGTERM"):
        try:
            loop.add_signal_handler(signal.SIGTERM, _request_shutdown, loop)
        except (OSError, NotImplementedError):
            pass
    await runner.run_forever()


def _console_writer(message: str) -> None:
    print(message, flush=True)


def _run_monitor(settings: Settings, *, status_writer=_console_writer) -> None:
    """Start the monitor loop, with a system tray icon when configured."""
    from fahrpc import tray

    tray_enabled = settings.tray.enabled and tray.is_available()
    show_windows_tray_hint = tray_enabled and platform.system() == "Windows"

    # Banner always prints so the console has content even in --quiet mode.
    # --quiet only suppresses the per-tick status lines passed to AppRunner.
    from fahrpc.console_output import enable_ansi_on_windows, format_startup_banner

    enable_ansi_on_windows()
    _console_writer(
        format_startup_banner(
            config_path=default_config_path(),
            update_interval_seconds=settings.folding.update_interval_seconds,
            show_tray_hint=show_windows_tray_hint,
            accent_color=settings.console.accent_color,
        )
    )

    runner = AppRunner(settings, status_writer=status_writer)
    if tray_enabled:
        tray.run_with_tray(runner)
    else:
        if settings.tray.enabled and status_writer is not None:
            from fahrpc.console_output import format_console_event

            status_writer(
                format_console_event("warn", f"Tray disabled: {tray.unavailable_reason()}")
            )
        try:
            asyncio.run(_run_with_signals(runner))
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass


def main() -> None:
    parser = argparse.ArgumentParser(prog="fahrpc")
    parser.add_argument("--version", action="version", version=f"fahrpc {_version_string()}")
    parser.add_argument("--once", action="store_true", help="print one frame and exit")
    parser.add_argument("--debug", action="store_true", help="enable debug logging")
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="suppress recurring status output while running the monitor",
    )
    parser.add_argument(
        "--log-file", metavar="PATH", help="write logs to this file (rotated at 5 MB)"
    )
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("run", help="run the Discord Rich Presence monitor")
    subparsers.add_parser("status", help="print local FAHRPC/FAH status")
    subparsers.add_parser("doctor", help="run diagnostics and exit non-zero on failures")

    config_parser = subparsers.add_parser("config", help="config helpers")
    config_subparsers = config_parser.add_subparsers(dest="config_command")
    config_subparsers.add_parser("path", help="print the config file path")

    args = parser.parse_args()

    # Auto-enable log file for the long-running monitor outside of systemd.
    # Skipped for one-shot commands (status, doctor, config) that don't need a log trail.
    log_file = args.log_file
    is_monitor = args.command in (None, "run") and not args.once
    if log_file is None and is_monitor and "JOURNAL_STREAM" not in os.environ:
        from fahrpc.settings import default_config_path

        log_file = str(default_config_path().parent / "fahrpc.log")

    configure_logging(debug=args.debug, log_file=log_file)

    settings = load_settings()
    status_writer = None if args.quiet else _console_writer
    if args.once or args.command is None:
        if args.command is None and not args.once:
            _run_monitor(settings, status_writer=status_writer)
            return
        runner = AppRunner(settings)
        print(asyncio.run(runner.preview_once()), flush=True)
    elif args.command == "run":
        _run_monitor(settings, status_writer=status_writer)
    elif args.command == "status":
        runner = AppRunner(settings)
        print(asyncio.run(runner.status()), flush=True)
    elif args.command == "doctor":
        runner = AppRunner(settings)
        output, failed = asyncio.run(runner.doctor())
        print(output, flush=True)
        if failed:
            raise SystemExit(1)
    elif args.command == "config" and args.config_command == "path":
        print(default_config_path(), flush=True)
    else:
        parser.error("unknown command")


if __name__ == "__main__":
    main()
