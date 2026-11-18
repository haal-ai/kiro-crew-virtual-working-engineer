"""Lifecycle hooks: one app-owned job manager, with no scheduled polling."""
from __future__ import annotations

import asyncio
from typing import Any

from .service import APP_ROOT, Jobs
from .runtime import schedule_runtime, shutdown_runtime

_MANAGER: Jobs | None = None
_INIT_LOCK = asyncio.Lock()


async def manager(ctx: Any) -> Jobs:
    global _MANAGER
    async with _INIT_LOCK:
        if _MANAGER is None:
            _MANAGER = Jobs(ctx)
        await _MANAGER.initialize()
        return _MANAGER


async def on_startup(ctx: Any) -> None:
    await manager(ctx)
    schedule_runtime(APP_ROOT)


async def on_shutdown(ctx: Any) -> None:
    global _MANAGER
    if _MANAGER is not None:
        await _MANAGER.shutdown()
        _MANAGER = None
    await shutdown_runtime(APP_ROOT)
