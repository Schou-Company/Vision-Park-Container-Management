"""In-process change broadcaster for Server-Sent Events.

Run the app with a single uvicorn worker (the default in the Dockerfile): one process serves all
devices, so an in-memory broadcaster is enough. Clients just re-fetch /api/state when notified.
"""
import asyncio
import itertools
import json
import threading

_loop: asyncio.AbstractEventLoop | None = None
_subscribers: set[asyncio.Queue] = set()
_lock = threading.Lock()
_seq = itertools.count(1)


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _loop
    _loop = loop


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    with _lock:
        _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    with _lock:
        _subscribers.discard(q)


def _deliver(msg: str) -> None:
    with _lock:
        subs = list(_subscribers)
    for q in subs:
        try:
            q.put_nowait(msg)
        except asyncio.QueueFull:
            pass  # slow client; it will catch up on the next event


def publish(kind: str, **data) -> None:
    """Thread-safe: may be called from sync request handlers or the scheduler thread."""
    msg = json.dumps({"seq": next(_seq), "kind": kind, **data})
    if _loop is None or _loop.is_closed():
        return
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is _loop:
        _deliver(msg)
    else:
        _loop.call_soon_threadsafe(_deliver, msg)
