"""Real-time push over Server-Sent Events.

Notifications are always written to PostgreSQL first; this broker only pushes "something changed" to
connected browsers so they refetch. With one API process this is complete. With several processes, use
Postgres LISTEN/NOTIFY (EVENTS_BACKEND=postgres) — implemented below — so every process hears every event.
Clients also poll /api/notifications every 30 s, so a dropped connection never loses a message.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import uuid
from collections import defaultdict

log = logging.getLogger("asha.events")

_subs: dict[str, set[asyncio.Queue]] = defaultdict(set)
_loop: asyncio.AbstractEventLoop | None = None
_lock = threading.Lock()


def _pg() -> bool:
    from ..config import settings

    return settings().events_backend == "postgres"


def bind_loop(loop: asyncio.AbstractEventLoop):
    global _loop
    _loop = loop


def subscribe(user_id: uuid.UUID) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    with _lock:
        _subs[str(user_id)].add(q)
    return q


def unsubscribe(user_id: uuid.UUID, q: asyncio.Queue):
    with _lock:
        _subs[str(user_id)].discard(q)


def _deliver(user_id: str, event: dict):
    with _lock:
        qs = list(_subs.get(user_id, ()))
    for q in qs:
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            pass


def publish(user_id: uuid.UUID, event: dict):
    """Thread-safe; call after the DB transaction that created the notification has committed."""
    if _pg():
        _pg_notify(str(user_id), event)
        return
    if _loop is None:
        return
    _loop.call_soon_threadsafe(_deliver, str(user_id), event)


def connected(user_id: uuid.UUID) -> int:
    return len(_subs.get(str(user_id), ()))


# ── optional multi-process fan-out via Postgres LISTEN/NOTIFY ──


def _pg_notify(user_id: str, event: dict):
    from sqlalchemy import text

    from ..db import engine

    with engine().begin() as c:
        c.execute(text("SELECT pg_notify('asha_events', :p)"), {"p": json.dumps({"u": user_id, "e": event})[:7900]})


def start_pg_listener():
    if not _pg():
        return

    def run():
        import psycopg

        from ..config import settings

        url = settings().database_url.replace("postgresql+psycopg://", "postgresql://")
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("LISTEN asha_events")
            for n in conn.notifies():
                try:
                    p = json.loads(n.payload)
                    if _loop:
                        _loop.call_soon_threadsafe(_deliver, p["u"], p["e"])
                except Exception:  # pragma: no cover
                    log.exception("bad notify payload")

    threading.Thread(target=run, daemon=True, name="pg-listener").start()
