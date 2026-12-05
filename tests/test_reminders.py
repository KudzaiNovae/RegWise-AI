"""Reminders and the notifications bell: per-account, dated, mailed."""
import datetime
import os
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("ANON_IP_DAILY", "1000")
os.environ.setdefault("SIGNUP_IP_DAILY", "1000")
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="regwise-test-"))
os.environ["PAYNOW_ID"] = ""
os.environ["PAYNOW_KEY"] = ""
os.environ["SMTP_HOST"] = ""

from fastapi.testclient import TestClient  # noqa: E402

try:
    import server  # noqa: E402
except Exception:                      # no index here: stub the retriever
    for m in [m for m in sys.modules if m == "server"]:
        del sys.modules[m]
    import index.retriever as _r

    class _NoIndex:
        def __init__(self, *a, **k):
            pass

        def catalog(self, *a, **k):
            return []

        def __getattr__(self, name):
            raise RuntimeError("no index in this test run")

    _real = _r.HybridRetriever
    _r.HybridRetriever = _NoIndex
    try:
        import server  # noqa: E402
    finally:
        _r.HybridRetriever = _real

client = TestClient(server.app, base_url="https://testserver")


def _signed_in():
    c = TestClient(server.app, base_url="https://testserver")
    r = c.post("/api/auth/signup",
               json={"email": f"rem-{uuid.uuid4().hex[:8]}@example.com",
                     "password": "pytest-password-1"})
    assert r.status_code == 200, r.text
    return c


def _day(offset: int) -> str:
    return (datetime.date.today() + datetime.timedelta(days=offset)).isoformat()


def test_reminders_need_an_account():
    assert client.get("/api/reminders").status_code == 401
    assert client.post("/api/reminders", json={"title": "x", "due": _day(1)}).status_code == 401


def test_reminder_lifecycle_and_statuses():
    c = _signed_in()
    assert c.post("/api/reminders", json={"title": "x", "due": "soon"}).status_code == 400
    assert c.post("/api/reminders", json={"title": "x", "due": "2026-02-30"}).status_code == 400
    soon = c.post("/api/reminders", json={
        "title": "File PAYE return", "due": _day(3),
        "citation": "Income Tax Act, 13th Schedule para 3",
        "note": "<b>monthly</b>"}).json()
    late = c.post("/api/reminders", json={"title": "NSSA P4", "due": _day(-2)}).json()
    far = c.post("/api/reminders", json={"title": "AGM", "due": _day(40)}).json()
    assert soon["status"] == "soon" and soon["days"] == 3
    assert late["status"] == "overdue" and far["status"] == "later"
    assert soon["citation"].startswith("Income Tax Act")

    items = c.get("/api/reminders").json()
    assert [i["title"] for i in items] == ["NSSA P4", "File PAYE return", "AGM"]

    done = c.post("/api/reminders/update", json={"id": late["id"], "done": True}).json()
    assert done["status"] == "done"
    assert c.get("/api/reminders").json()[-1]["id"] == late["id"]  # done sinks

    assert c.post("/api/reminders/remove", json={"id": far["id"]}).json()["ok"]
    assert len(c.get("/api/reminders").json()) == 2


def test_reminders_are_private_to_their_owner():
    a, b = _signed_in(), _signed_in()
    rid = a.post("/api/reminders", json={"title": "Mine", "due": _day(1)}).json()["id"]
    assert b.get("/api/reminders").json() == []
    assert b.post("/api/reminders/update", json={"id": rid, "done": True}).status_code == 404
    b.post("/api/reminders/remove", json={"id": rid})
    assert len(a.get("/api/reminders").json()) == 1


def test_notifications_count_unread_until_seen():
    c = _signed_in()
    c.post("/api/reminders", json={"title": "Due soon", "due": _day(2)})
    c.post("/api/reminders", json={"title": "Overdue", "due": _day(-1)})
    c.post("/api/reminders", json={"title": "Far off", "due": _day(60)})
    n = c.get("/api/notifications").json()
    assert n["unread"] == 2
    assert [i["status"] for i in n["items"]] == ["overdue", "soon"]
    assert c.post("/api/notifications/seen").json()["ok"]
    n = c.get("/api/notifications").json()
    assert n["unread"] == 0 and len(n["items"]) == 2   # still listed, read


def test_reminder_emails_once_per_stage(monkeypatch):
    c = _signed_in()
    c.post("/api/reminders", json={"title": "VAT return", "due": _day(5),
                                   "citation": "VAT Act s 28"})
    c.post("/api/reminders", json={"title": "Far", "due": _day(30)})
    sent = []
    monkeypatch.setattr(server, "SMTP_HOST", "smtp.example.test")
    monkeypatch.setattr(server, "_send_email",
                        lambda to, subj, body: sent.append((to, subj, body)))
    assert server._reminder_mail_pass() >= 1   # other tests' reminders too
    mine = [m for m in sent if "VAT return" in m[1]]
    assert len(mine) == 1 and "VAT Act s 28" in mine[0][2]
    assert not any("Far" == m[1].split(": ")[-1] for m in sent)
    assert server._reminder_mail_pass() == 0          # each stage mails once
    # nothing goes out when mail is not configured
    monkeypatch.setattr(server, "SMTP_HOST", "")
    assert server._reminder_mail_pass() == 0
