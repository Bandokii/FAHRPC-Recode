"""Discord Rich Presence transport."""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fahrpc.domain import PresenceFrame
from fahrpc.settings import DiscordSettings

log = logging.getLogger(__name__)


@dataclass
class DiscordPresence:
    settings: DiscordSettings
    _rpc: Any | None = None
    _connected: bool = False

    @property
    def connected(self) -> bool:
        return self._connected

    async def connect(self) -> bool:
        if self._connected:
            return True
        try:
            from pypresence.presence import AioPresence

            self._rpc = AioPresence(self.settings.client_id)
            await self._rpc.connect()
        except Exception as exc:
            log.debug("Discord connect failed: %s: %s", type(exc).__name__, exc)
            self._rpc = None
            self._connected = False
            return False

        self._connected = True
        return True

    async def update(self, frame: PresenceFrame) -> bool:
        if not self._connected or self._rpc is None:
            return False

        try:
            frame = frame.sanitized()
            now = datetime.now()
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
            await self._rpc.update(
                details=frame.details,
                state=frame.state,
                large_image="folding-at-home-logo",
                start=int(midnight.timestamp()),
                buttons=list(self.settings.buttons),
            )
        except Exception as exc:
            log.debug("Discord update failed: %s: %s", type(exc).__name__, exc)
            self._rpc = None
            self._connected = False
            return False

        return True

    async def clear(self) -> None:
        if not self._connected or self._rpc is None:
            return
        try:
            await self._rpc.clear()
        except Exception as exc:
            log.debug("Discord clear failed: %s: %s", type(exc).__name__, exc)
            self._rpc = None
            self._connected = False

    async def close(self) -> None:
        if self._rpc is None:
            return
        try:
            await self._rpc.clear()
        except Exception as exc:
            log.debug("Discord clear on close failed: %s: %s", type(exc).__name__, exc)
        try:
            result = self._rpc.close()
            if hasattr(result, "__await__"):
                await result
        except RuntimeError as exc:
            # pypresence.close() calls self.loop.close() which raises RuntimeError
            # when called from inside asyncio.run(). The IPC socket is already
            # closed by clear(); finish Windows transport cleanup and suppress this.
            _cleanup_windows_pipe(self._rpc)
            log.debug("Discord close suppressed loop error: %s", exc)
        except Exception as exc:
            log.debug("Discord close error: %s: %s", type(exc).__name__, exc)
        finally:
            self._rpc = None
            self._connected = False


def _cleanup_windows_pipe(rpc: Any) -> None:
    if sys.platform != "win32":
        return
    writer = getattr(rpc, "sock_writer", None)
    close_lost = getattr(writer, "_call_connection_lost", None)
    if close_lost is None:
        return
    try:
        close_lost(None)
    except Exception:
        log.debug("Discord Windows pipe cleanup failed", exc_info=True)
