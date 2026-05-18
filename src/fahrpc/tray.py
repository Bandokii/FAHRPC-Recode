"""System tray icon for the FAHRPC monitor.

Requires the ``tray`` optional dependency group:
    pip install fahrpc[tray]   # pystray + Pillow

If pystray or Pillow are not installed, ``is_available()`` returns False and
``run_with_tray`` falls back to a plain ``runner.run_forever()`` call.
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import subprocess
import sys
import threading
from importlib.resources import files
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pystray
    from PIL import Image as PILImage

    from fahrpc.runner import AppRunner

log = logging.getLogger(__name__)
APP_DISPLAY_NAME = "FAHRPC-Recode"
APP_SHORT_NAME = "FAHRPC"
_console_handler_ref = None

_pystray = None
_PILImage = None
try:
    import pystray as _pystray
    from PIL import Image as _PILImage

    _DEPS_AVAILABLE = True
except ImportError:
    _DEPS_AVAILABLE = False


def is_available() -> bool:
    """Return True when the tray backend can show the configured menu."""
    return _DEPS_AVAILABLE and _has_menu_support()


def unavailable_reason() -> str:
    """Return a concise reason why the tray cannot be started."""
    if not _DEPS_AVAILABLE:
        return "deps missing"
    if not _has_menu_support():
        return "no menu support"
    return ""


def _make_icon() -> PILImage.Image:
    """Create a minimal 64x64 icon when no asset file is available."""
    img = _PILImage.new("RGB", (64, 64), color=(35, 112, 196))  # FAH blue
    try:
        from PIL import ImageDraw

        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 16, 24, 48], fill="white")
        draw.rectangle([20, 16, 44, 22], fill="white")
        draw.rectangle([20, 30, 40, 36], fill="white")
    except Exception:
        pass
    return img


def _load_icon() -> PILImage.Image:
    """Load the packaged tray icon, falling back to a generated icon."""
    try:
        icon = files("fahrpc").joinpath("assets/icons/fahrpc-icon-64.png")
        with icon.open("rb") as handle:
            return _PILImage.open(handle).convert("RGBA")
    except Exception:
        log.debug("Packaged tray icon unavailable; using generated fallback", exc_info=True)
        return _make_icon()


def _has_menu_support() -> bool:
    icon_class = getattr(globals().get("_pystray"), "Icon", None)
    if icon_class is None:
        return False
    return bool(getattr(icon_class, "HAS_MENU", True))


def _hwnd() -> int:
    """Return the Windows console HWND (0 if absent or non-Windows)."""
    try:
        import ctypes

        return ctypes.windll.kernel32.GetConsoleWindow()  # type: ignore[attr-defined]
    except Exception:
        return 0


def _show_console(visible: bool) -> None:
    """Show or hide the Windows console window. No-op on other platforms."""
    hwnd = _hwnd()
    if not hwnd:
        return
    try:
        import ctypes

        SW_HIDE, SW_SHOW = 0, 5
        ctypes.windll.user32.ShowWindow(hwnd, SW_SHOW if visible else SW_HIDE)  # type: ignore[attr-defined]
    except Exception:
        pass


def _install_console_close_handler() -> None:
    """On Windows, prevent accidental tray-app shutdown from the console X."""
    if platform.system() != "Windows":
        return
    _hide_console_from_taskbar()
    _disable_console_close_button()
    try:
        import ctypes

        CTRL_CLOSE_EVENT = 2

        def handler(ctrl_type: int) -> bool:
            if ctrl_type == CTRL_CLOSE_EVENT:
                _show_console(False)
                return True
            return False

        global _console_handler_ref
        _console_handler_ref = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)(handler)
        ctypes.windll.kernel32.SetConsoleCtrlHandler(_console_handler_ref, True)  # type: ignore[attr-defined]
    except Exception:
        log.debug("Console close handler unavailable", exc_info=True)


def _disable_console_close_button() -> None:
    hwnd = _hwnd()
    if not hwnd:
        return
    try:
        import ctypes

        SC_CLOSE = 0xF060
        MF_BYCOMMAND = 0x00000000
        MF_DISABLED = 0x00000002
        MF_GRAYED = 0x00000001
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        menu = user32.GetSystemMenu(hwnd, False)
        if menu:
            user32.EnableMenuItem(menu, SC_CLOSE, MF_BYCOMMAND | MF_DISABLED | MF_GRAYED)
            user32.DrawMenuBar(hwnd)
    except Exception:
        log.debug("Console close button could not be disabled", exc_info=True)


def _hide_console_from_taskbar() -> None:
    hwnd = _hwnd()
    if not hwnd:
        return
    try:
        import ctypes

        GWL_EXSTYLE = -20
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_APPWINDOW = 0x00040000
        SW_HIDE = 0
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        get_window_long = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
        set_window_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        ex_style = get_window_long(hwnd, GWL_EXSTYLE)
        ex_style = (ex_style & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW
        set_window_long(hwnd, GWL_EXSTYLE, ex_style)
        # Hide and re-show to flush the style change; leave hidden so the
        # caller (_install_console_close_handler) can control final visibility.
        user32.ShowWindow(hwnd, SW_HIDE)
    except Exception:
        log.debug("Console taskbar button could not be hidden", exc_info=True)


class TrayIcon:
    """Wraps a pystray.Icon and bridges tray events to the asyncio loop."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        *,
        on_exit: asyncio.Future[None],
        on_restart: asyncio.Future[None],
    ) -> None:
        self._loop = loop
        self._on_exit = on_exit
        self._on_restart = on_restart
        self._icon: pystray.Icon | None = None

    # ── menu callbacks (called from the pystray thread) ──────────────────────

    def _cb_show_console(self, icon: pystray.Icon, item: object) -> None:
        _show_console(True)

    def _cb_hide_console(self, icon: pystray.Icon, item: object) -> None:
        _show_console(False)

    def _cb_restart(self, icon: pystray.Icon, item: object) -> None:
        icon.stop()
        self._loop.call_soon_threadsafe(self._on_restart.set_result, None)

    def _cb_exit(self, icon: pystray.Icon, item: object) -> None:
        icon.stop()
        self._loop.call_soon_threadsafe(self._on_exit.set_result, None)

    # ── lifecycle ─────────────────────────────────────────────────────────────

    def _build_menu(self) -> pystray.Menu:
        items: list[object] = []
        if platform.system() == "Windows":
            items += [
                _pystray.MenuItem("Show Console", self._cb_show_console),
                _pystray.MenuItem("Hide Console", self._cb_hide_console),
                _pystray.Menu.SEPARATOR,
            ]
        items += [
            _pystray.MenuItem(f"Restart {APP_SHORT_NAME}", self._cb_restart),
            _pystray.MenuItem("Exit", self._cb_exit),
        ]
        return _pystray.Menu(*items)

    def start(self) -> None:
        """Start the tray icon in a daemon thread (non-blocking)."""
        try:
            self._icon = _pystray.Icon(
                "fahrpc",
                _load_icon(),
                APP_DISPLAY_NAME,
                menu=self._build_menu(),
            )
            thread = threading.Thread(target=self._icon.run, daemon=True, name="fahrpc-tray")
            thread.start()
            log.debug("Tray icon started")
        except Exception:
            log.debug("Tray icon failed to start", exc_info=True)

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None


async def _run_guarded(
    runner: AppRunner,
    exit_fut: asyncio.Future[None],
    restart_fut: asyncio.Future[None],
) -> bool:
    """Run the monitor loop until it finishes or the tray requests a stop.

    Returns True when a restart was requested, False otherwise.
    """
    run_task = asyncio.create_task(runner.run_forever(), name="fahrpc-runner")
    signal_task = asyncio.create_task(
        asyncio.wait([exit_fut, restart_fut], return_when=asyncio.FIRST_COMPLETED),
        name="fahrpc-tray-signal",
    )

    await asyncio.wait([run_task, signal_task], return_when=asyncio.FIRST_COMPLETED)

    for task in (run_task, signal_task):
        if not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    return restart_fut.done()


def run_with_tray(runner: AppRunner) -> None:
    """Run the monitor with a system tray icon.

    Falls back to a plain run if pystray is unavailable or fails to start.
    """
    if not _DEPS_AVAILABLE:
        log.debug("pystray/Pillow not installed; running without tray")
        try:
            asyncio.run(runner.run_forever())
        except KeyboardInterrupt:
            pass
        return

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    exit_fut: asyncio.Future[None] = loop.create_future()
    restart_fut: asyncio.Future[None] = loop.create_future()

    icon = TrayIcon(loop, on_exit=exit_fut, on_restart=restart_fut)
    _install_console_close_handler()
    _show_console(False)  # hidden by default; user reveals via Show Console in tray
    icon.start()

    restart_requested = False
    try:
        restart_requested = loop.run_until_complete(_run_guarded(runner, exit_fut, restart_fut))
    except KeyboardInterrupt:
        pass
    finally:
        icon.stop()
        loop.close()

    if restart_requested:
        _exec_restart()


def _exec_restart() -> None:
    """Replace the current process with a fresh copy."""
    log.info("Restarting %s...", APP_DISPLAY_NAME)
    try:
        if platform.system() == "Windows":
            subprocess.Popen(_restart_args(), close_fds=True)
            raise SystemExit(0)
        os.execv(sys.executable, _restart_args())
    except Exception:
        log.exception("Restart failed")


def _restart_args() -> list[str]:
    """Return argv for relaunching the current entry point."""
    if getattr(sys, "frozen", False):
        return [sys.executable, *sys.argv[1:]]
    return [sys.executable, *sys.argv]
