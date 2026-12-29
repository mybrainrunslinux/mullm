import asyncio
from contextlib import aclosing
from unittest.mock import AsyncMock

import pytest

from router.inference_queue import InferenceQueue, QueueFullError, QueueTimeoutError, cancelable_stream


async def pending(queue, count):
    async with asyncio.timeout(1):
        while queue.snapshot()["pending"] != count:
            await asyncio.sleep(0)


@pytest.mark.asyncio
@pytest.mark.parametrize("sessions", [1, 10, 100])
async def test_bounded_concurrency_and_complete_drain(sessions):
    queue = InferenceQueue(concurrency=3, max_pending=100, max_pending_per_session=100)
    active = peak = 0

    async def work(index):
        nonlocal active, peak
        async with queue.slot(f"session-{index}"):
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            active -= 1

    await asyncio.gather(*(work(index) for index in range(sessions)))
    assert peak <= 3
    assert queue.snapshot()["active"] == queue.snapshot()["pending"] == 0
    assert queue.completed == sessions
    assert not queue.last_served


@pytest.mark.asyncio
@pytest.mark.parametrize("policy,expected", [
    ("fifo", ["a", "a", "b", "c"]),
    ("session_fair", ["b", "c", "a", "a"]),
])
async def test_fairness_preserves_each_session_order(policy, expected):
    queue = InferenceQueue(policy=policy)
    order = []

    async def work(owner):
        async with queue.slot(owner):
            order.append(owner)

    async with queue.slot("a"):
        tasks = []
        for owner in ["a", "a", "b", "c"]:
            tasks.append(asyncio.create_task(work(owner)))
            await pending(queue, len(tasks))
    await asyncio.gather(*tasks)
    assert order == expected


@pytest.mark.asyncio
async def test_limits_cancellation_and_session_privacy():
    queue = InferenceQueue(max_pending=2, max_pending_per_session=1)

    async def work(owner):
        async with queue.slot(owner):
            pass

    async with queue.slot("private-session"):
        first = asyncio.create_task(work("private-session"))
        await pending(queue, 1)
        with pytest.raises(QueueFullError):
            await work("private-session")
        second = asyncio.create_task(work("other-session"))
        await pending(queue, 2)
        with pytest.raises(QueueFullError):
            await work("third-session")
        assert "private-session" not in str(queue.snapshot())
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        await pending(queue, 1)
    await second
    assert queue.rejected == 2
    assert queue.snapshot()["active"] == queue.snapshot()["pending"] == 0


@pytest.mark.asyncio
async def test_timeout_removes_waiter_and_does_not_hold_capacity():
    queue = InferenceQueue(wait_seconds=0.02)
    async with queue.slot("owner"):
        with pytest.raises(QueueTimeoutError):
            async with queue.slot("waiting"):
                pytest.fail("Timed out work must not start")
        assert queue.snapshot()["pending"] == 0
    async with queue.slot("next"):
        assert queue.snapshot()["active"] == 1
    assert queue.timed_out == 1


@pytest.mark.asyncio
async def test_busy_session_does_not_block_free_capacity():
    queue = InferenceQueue(concurrency=2, max_pending=1)

    async def waiting():
        async with queue.slot("a"):
            pass

    async with queue.slot("a"):
        task = asyncio.create_task(waiting())
        await pending(queue, 1)
        async with queue.slot("b"):
            assert queue.snapshot()["active"] == 2
    await task


@pytest.mark.asyncio
@pytest.mark.parametrize("queued", [True, False])
async def test_explicit_stream_cancellation_closes_queued_and_active_work(queued):
    queue = InferenceQueue()
    cancel = asyncio.Event()
    started = asyncio.Event()
    closed = asyncio.Event()

    async def source():
        try:
            async with queue.slot("stream"):
                started.set()
                await asyncio.Event().wait()
                yield "unreachable"
        finally:
            closed.set()

    async def read():
        async with aclosing(cancelable_stream(source(), cancel)) as chunks:
            return [chunk async for chunk in chunks]

    if queued:
        async with queue.slot("blocker"):
            task = asyncio.create_task(read())
            await pending(queue, 1)
            cancel.set()
            assert await asyncio.wait_for(task, 1) == []
            assert not started.is_set()
            assert queue.snapshot()["pending"] == 0
    else:
        task = asyncio.create_task(read())
        await asyncio.wait_for(started.wait(), 1)
        cancel.set()
        assert await asyncio.wait_for(task, 1) == []
    assert closed.is_set()
    assert queue.snapshot()["active"] == queue.snapshot()["pending"] == 0


@pytest.mark.asyncio
async def test_transport_cancellation_and_stream_close_release_slots(monkeypatch):
    from router import tiers
    from router.models import QueryRequest

    queue = InferenceQueue()
    started = asyncio.Event()
    closed = asyncio.Event()
    monkeypatch.setattr("router.inference_queue.local_queue", lambda: queue)

    async def generate(*args):
        assert queue.snapshot()["active"] == 1
        started.set()
        await asyncio.Event().wait()

    async def stream(*args):
        try:
            assert queue.snapshot()["active"] == 1
            yield "first"
            await asyncio.Event().wait()
        finally:
            closed.set()

    monkeypatch.setattr(tiers, "_run_local_unqueued", generate)
    monkeypatch.setattr(tiers, "_stream_local_unqueued", stream)
    request = QueryRequest(content="Synthetic request")
    task = asyncio.create_task(tiers.run_local(request, None))
    await asyncio.wait_for(started.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with aclosing(tiers.stream_local(request, None)) as chunks:
        assert await anext(chunks) == "first"
        assert queue.snapshot()["active"] == 1
    assert closed.is_set()
    assert queue.snapshot()["active"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [QueueFullError, QueueTimeoutError])
async def test_queue_congestion_never_triggers_paid_escalation(monkeypatch, error):
    from router import tiers
    from router.models import IntentObject, QueryRequest, TierLabel

    monkeypatch.setattr(tiers, "run_groundtruth", AsyncMock(return_value=None))
    monkeypatch.setattr(tiers, "run_cache", AsyncMock(return_value=None))
    monkeypatch.setattr("router.realtime.try_resolve_weather_async", AsyncMock(return_value=None))
    monkeypatch.setattr("router.policy.local_only_forced", lambda: False)
    monkeypatch.setattr("router.intent.classify", lambda *args, **kwargs: IntentObject(content="Synthetic request"))
    monkeypatch.setattr(tiers.scorer, "is_budget_exhausted", lambda _: False)
    monkeypatch.setattr(tiers.scorer, "select_tier", lambda *a, **k: TierLabel.LOCAL)
    monkeypatch.setattr(tiers, "run_local", AsyncMock(side_effect=error("busy")))
    cloud = AsyncMock()
    monkeypatch.setattr(tiers, "run_cloud", cloud)
    with pytest.raises(error):
        await tiers.execute_pipeline(QueryRequest(content="Synthetic request", allow_cloud_escalation=True))
    cloud.assert_not_awaited()


@pytest.mark.asyncio
async def test_http_capacity_error_and_status_contract(monkeypatch):
    import httpx
    from fastapi import FastAPI
    from router.main import inference_queue_status, queue_capacity_error

    queue = InferenceQueue()
    monkeypatch.setattr("router.inference_queue.local_queue", lambda: queue)
    app = FastAPI()
    app.add_exception_handler(QueueFullError, queue_capacity_error)
    app.add_api_route("/api/queue", inference_queue_status)

    @app.get("/busy")
    async def busy():
        raise QueueFullError("busy")

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/busy")
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "1"
        assert response.json() == {"detail": "busy"}
        async with queue.slot("private"):
            response = await client.get("/api/queue")
            assert response.status_code == 200
            assert response.json()["active"] == 1
            assert "private" not in response.text


@pytest.mark.asyncio
async def test_registered_backend_closes_before_admission_slot_is_released(monkeypatch):
    from types import SimpleNamespace
    from router import tiers
    from router.models import QueryRequest

    queue = InferenceQueue()
    closed = asyncio.Event()

    async def generate(*args, **kwargs):
        try:
            yield "first"
        finally:
            assert queue.snapshot()["active"] == 1
            closed.set()

    monkeypatch.setattr("router.inference_queue.local_queue", lambda: queue)
    monkeypatch.setattr(tiers, "_select_registered_local_backend", lambda: "test")
    monkeypatch.setattr(tiers, "get_backend", lambda _: SimpleNamespace(stream=generate))
    request = QueryRequest(content="Synthetic stream", temperature=0.1)
    async with aclosing(tiers.stream_local(request, None)) as chunks:
        assert await anext(chunks) == "first"
    assert closed.is_set()
    assert queue.snapshot()["active"] == 0
