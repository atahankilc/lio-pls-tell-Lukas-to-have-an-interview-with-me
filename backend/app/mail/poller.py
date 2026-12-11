"""Inbound poller: asks the provider for new mail every few seconds."""
import asyncio
import logging

from app.mail import service
from app.mail.config import cfg

log = logging.getLogger("app.mail")
_task: asyncio.Task | None = None


async def _loop() -> None:
    delay = max(cfg.poll_seconds, 5.0)
    while True:
        try:
            n = await service.poll_once()
            if n:
                log.info("mail: %d new message(s)", n)
            delay = max(cfg.poll_seconds, 5.0)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001  keep polling; back off when the provider is unhappy
            delay = min(delay * 2, 300.0)
            log.warning("mail poll failed (%s: %s); next try in %.0fs", type(e).__name__, str(e)[:200], delay)
        await asyncio.sleep(delay)


def startup() -> None:
    global _task
    if service.get_provider() is None:
        log.info("mail: no API key, inbound poller not started")
        return
    _task = asyncio.get_running_loop().create_task(_loop())
    log.info("mail: poller started (every %.0fs, dry run %s)", cfg.poll_seconds, "ON" if cfg.dry_run else "OFF")


def shutdown() -> None:
    if _task:
        _task.cancel()
