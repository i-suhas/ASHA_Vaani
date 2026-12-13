"""Two separate sessions (ASHA and ANM) against a real uvicorn server: the ANM's open SSE stream receives the
ASHA's referral without polling. Nothing is shared in browser state — only through the API and the database."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest

from conftest import H


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start(extra_env=None):
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
                            cwd=Path(__file__).resolve().parents[1], env={**os.environ, **(extra_env or {})})
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            if httpx.get(base + "/api/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    return proc, base


@pytest.fixture(scope="module")
def server(world):
    proc, base = start()
    yield base
    proc.terminate()
    proc.wait(5)


def test_sse_delivers_referral_to_anm(server, world):
    _deliver_check(server, server, world)


def test_sse_across_two_api_processes_with_postgres_notify(world):
    """ANM connected to process A, ASHA's request handled by process B."""
    a, base_a = start({"EVENTS_BACKEND": "postgres"})
    b, base_b = start({"EVENTS_BACKEND": "postgres"})
    try:
        _deliver_check(base_a, base_b, world)
    finally:
        for p in (a, b):
            p.terminate()
            p.wait(5)


def _deliver_check(listen_on, post_to, world):
    server = listen_on
    ticket = httpx.post(server + "/api/events/ticket", headers=H(world.anm)).json()["ticket"]
    got: list = []
    ready = threading.Event()

    def listen():
        with httpx.stream("GET", server + "/api/events", params={"ticket": ticket}, timeout=15) as r:
            ev = None
            for line in r.iter_lines():
                if line.startswith("event:"):
                    ev = line[6:].strip()
                    if ev == "ready":
                        ready.set()
                elif line.startswith("data:") and ev not in (None, "ready"):
                    got.append((ev, json.loads(line[5:])))
                    return

    t = threading.Thread(target=listen, daemon=True)
    t.start()
    assert ready.wait(10)
    t0 = time.perf_counter()
    r = httpx.post(post_to + "/api/referrals", headers=H(world.asha), json={"client_uuid": str(uuid.uuid4()), "patient_id": world.patient["id"],
                                                                          "urgency": "emergency", "facility_name": "CHC (test)", "send_now": True})
    assert r.status_code in (200, 201), r.text
    t.join(10)
    assert got, "no event received"
    assert got[0][1]["kind"] == "referral_received"
    assert time.perf_counter() - t0 < 5


def test_ticket_is_single_use(server, world):
    ticket = httpx.post(server + "/api/events/ticket", headers=H(world.anm)).json()["ticket"]
    with httpx.stream("GET", server + "/api/events", params={"ticket": ticket}, timeout=5) as r:
        assert r.status_code == 200
    assert httpx.get(server + "/api/events", params={"ticket": ticket}, timeout=5).status_code == 401
