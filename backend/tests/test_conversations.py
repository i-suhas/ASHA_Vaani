"""Ask Vaani saved conversations: per-user, encrypted at rest, save twice = one conversation, pause/resume state kept."""
import uuid

from sqlalchemy import text

from conftest import H


def test_save_resume_and_privacy(client, world):
    w = world
    cid = str(uuid.uuid4())
    turns = [{"q": "danger signs in pregnancy", "a": "Severe headache, bleeding …", "tool": "health_question"}]
    r = client.post("/api/assistant/conversations", headers=H(w.asha), json={"id": cid, "turns": turns, "status": "paused"})
    assert r.status_code == 200 and r.json()["status"] == "paused" and r.json()["turn_count"] == 1
    turns.append({"q": "nearest PHC", "a": "PHC Alpha 2.1 km"})
    r = client.post("/api/assistant/conversations", headers=H(w.asha), json={"id": cid, "turns": turns, "status": "saved"})
    assert r.json()["turn_count"] == 2
    items = client.get("/api/assistant/conversations", headers=H(w.asha)).json()["items"]
    assert [i["id"] for i in items].count(cid) == 1  # saving again updated, did not duplicate
    full = client.get(f"/api/assistant/conversations/{cid}", headers=H(w.asha)).json()
    assert [t["q"] for t in full["turns"]] == ["danger signs in pregnancy", "nearest PHC"]
    # another user can neither read, overwrite nor delete it
    assert client.get(f"/api/assistant/conversations/{cid}", headers=H(w.anm)).status_code == 404
    assert client.post("/api/assistant/conversations", headers=H(w.anm), json={"id": cid, "turns": turns}).status_code == 404
    assert client.delete(f"/api/assistant/conversations/{cid}", headers=H(w.anm)).status_code == 404
    assert cid not in [i["id"] for i in client.get("/api/assistant/conversations", headers=H(w.anm)).json()["items"]]
    # encrypted at rest
    import os

    from sqlalchemy import create_engine

    with create_engine(os.environ["DATABASE_URL"]).connect() as cx:
        raw = cx.execute(text("select turns from assistant_conversations where id = :i"), {"i": cid}).scalar()
    assert "danger signs" not in raw
    assert client.delete(f"/api/assistant/conversations/{cid}", headers=H(w.asha)).status_code == 204
