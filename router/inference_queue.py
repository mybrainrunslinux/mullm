"""Bounded admission for local text inference in one server process.

Session identifiers provide scheduling fairness, not authenticated tenant quotas.
Keep cluster coordination behind a future scheduler adapter; this queue neither
claims distributed ownership nor persists in-flight model requests.
"""
from __future__ import annotations

import asyncio
from collections import Counter, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
import time
from weakref import WeakKeyDictionary


class QueueFullError(RuntimeError):
    pass


class QueueTimeoutError(RuntimeError):
    pass


@dataclass(eq=False)
class _Ticket:
    owner: str
    ready: asyncio.Future
    created: float
    granted: bool = False


class InferenceQueue:
    def __init__(self, *, concurrency=1, max_pending=32, per_session=1,
                 max_pending_per_session=4, wait_seconds=10.0, policy="session_fair"):
        if min(concurrency, per_session, max_pending_per_session) < 1 or max_pending < 0:
            raise ValueError("Queue capacities must be positive (pending may be zero)")
        if wait_seconds <= 0 or policy not in {"fifo", "session_fair"}:
            raise ValueError("Invalid queue wait or policy")
        self.concurrency = concurrency
        self.max_pending = max_pending
        self.per_session = per_session
        self.max_pending_per_session = max_pending_per_session
        self.wait_seconds = wait_seconds
        self.policy = policy
        self.pending = deque()
        self.active = Counter()
        self.last_served = {}
        self.sequence = 0
        self.completed = self.rejected = self.timed_out = 0

    def _drain(self):
        while sum(self.active.values()) < self.concurrency:
            eligible = [t for t in self.pending if self.active[t.owner] < self.per_session]
            if not eligible:
                return
            ticket = eligible[0]
            if self.policy == "session_fair":
                ticket = min(eligible, key=lambda t: self.last_served.get(t.owner, -1))
            self.pending.remove(ticket)
            self.active[ticket.owner] += 1
            self.sequence += 1
            self.last_served[ticket.owner] = self.sequence
            ticket.granted = True
            ticket.ready.set_result(None)

    @asynccontextmanager
    async def slot(self, owner):
        # All queue mutations run without intervening awaits on this event loop.
        ticket = _Ticket(str(owner or "anonymous"), asyncio.get_running_loop().create_future(), time.monotonic())
        can_start = (sum(self.active.values()) < self.concurrency
                     and self.active[ticket.owner] < self.per_session)
        if not can_start and (len(self.pending) >= self.max_pending or
                              sum(t.owner == ticket.owner for t in self.pending) >= self.max_pending_per_session):
            self.rejected += 1
            raise QueueFullError("Local inference queue is full; retry later")
        self.pending.append(ticket)
        self._drain()
        try:
            try:
                await asyncio.wait_for(asyncio.shield(ticket.ready), self.wait_seconds)
            except TimeoutError as exc:
                self.timed_out += 1
                raise QueueTimeoutError("Local inference queue wait expired; retry later") from exc
            yield
            self.completed += 1
        finally:
            if ticket.granted:
                self.active[ticket.owner] -= 1
                if not self.active[ticket.owner]:
                    del self.active[ticket.owner]
            else:
                self.pending.remove(ticket)
                ticket.ready.cancel()
            if not self.active[ticket.owner] and not any(t.owner == ticket.owner for t in self.pending):
                self.last_served.pop(ticket.owner, None)
            self._drain()

    def snapshot(self):
        now = time.monotonic()
        return {
            "scope": "server_process", "resource": "local_text", "policy": self.policy,
            "concurrency": self.concurrency, "active": sum(self.active.values()),
            "pending": len(self.pending), "max_pending": self.max_pending,
            "per_session": self.per_session, "max_pending_per_session": self.max_pending_per_session,
            "wait_seconds": self.wait_seconds,
            "oldest_wait_seconds": round(max((now-t.created for t in self.pending), default=0), 3),
            "completed": self.completed, "rejected": self.rejected, "timed_out": self.timed_out,
        }


_queues = WeakKeyDictionary()


def local_queue():
    from router.config import settings
    loop = asyncio.get_running_loop()
    if loop not in _queues:
        _queues[loop] = InferenceQueue(
            concurrency=settings.local_queue_concurrency,
            max_pending=settings.local_queue_max_pending,
            per_session=settings.local_queue_per_session,
            max_pending_per_session=settings.local_queue_max_pending_per_session,
            wait_seconds=settings.local_queue_wait_seconds,
            policy=settings.local_queue_policy,
        )
    return _queues[loop]


async def cancelable_stream(source, cancel_event):
    """Close a queued or active upstream iterator promptly on explicit cancel."""
    iterator = source.__aiter__()
    cancelled = asyncio.create_task(cancel_event.wait())
    next_chunk = None
    try:
        while not cancel_event.is_set():
            next_chunk = asyncio.create_task(anext(iterator))
            done, _ = await asyncio.wait({next_chunk, cancelled}, return_when=asyncio.FIRST_COMPLETED)
            if cancelled in done:
                return
            try:
                yield next_chunk.result()
            except StopAsyncIteration:
                return
    finally:
        cancelled.cancel()
        tasks = [cancelled]
        if next_chunk is not None:
            next_chunk.cancel()
            tasks.append(next_chunk)
        await asyncio.gather(*tasks, return_exceptions=True)
        close = getattr(iterator, "aclose", None)
        if close is not None:
            await close()
