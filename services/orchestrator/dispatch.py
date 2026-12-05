"""In-process run dispatch with bounded concurrency.

Runs are executed as asyncio tasks on the gateway's event loop. A durable queue and worker
deployment replace this adapter later; the ``RunDispatcher`` port stays the same.
"""

import asyncio
import logging
from typing import Protocol

logger = logging.getLogger("ideaxis.gateway")


class RunDispatcher(Protocol):
    def submit(self, run_id: str) -> None: ...


class RunExecutor(Protocol):
    async def execute(self, run_id: str) -> None: ...


class AsyncioDispatcher:
    def __init__(self, workflow: RunExecutor, max_concurrent: int = 2) -> None:
        self._workflow = workflow
        self._max_concurrent = max_concurrent
        self._loop: asyncio.AbstractEventLoop | None = None
        self._slots: asyncio.Semaphore | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._inflight: set[str] = set()

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._slots = asyncio.Semaphore(self._max_concurrent)

    async def stop(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def submit(self, run_id: str) -> None:
        """Thread-safe: may be called from request handlers running in a worker thread."""
        if self._loop is None:
            raise RuntimeError("dispatcher is not running")
        self._loop.call_soon_threadsafe(self._spawn, run_id)

    def _spawn(self, run_id: str) -> None:
        if run_id in self._inflight:
            return
        self._inflight.add(run_id)
        task = asyncio.create_task(self._run(run_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, run_id: str) -> None:
        assert self._slots is not None
        try:
            async with self._slots:
                await self._workflow.execute(run_id)
        finally:
            self._inflight.discard(run_id)
