"""Contract / document review: upload extraction and the review stream.

No model calls: LawAgent is replaced by a scripted fake. Without a built
index (a fresh checkout or CI) the retriever is stubbed so `server` can
be imported; where the index exists the real one is used untouched.
"""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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

        def __getattr__(self, name):
            raise RuntimeError("no index in this test run")

    _real = _r.HybridRetriever
    _r.HybridRetriever = _NoIndex
    try:
        import server  # noqa: E402
    finally:
        _r.HybridRetriever = _real

client = TestClient(server.app, base_url="https://testserver")

CONTRACT = (
    "EMPLOYMENT CONTRACT\n\n1. The Employer employs the Employee as a sales "
    "assistant from 1 January.\n2. The Employer may terminate this contract "
    "at any time without notice.\n3. Salary is payable monthly in United "
    "States dollars.\n4. The Employee shall not work for a competitor "
    "anywhere in Zimbabwe for ten years after leaving.\n") * 2


def _extract(name, data):
    return client.post("/api/review/extract", content=data,
                       headers={"X-Filename": name,
                                "Content-Type": "application/octet-stream"})


def test_extract_txt():
    r = _extract("contract.txt", CONTRACT.encode())
    assert r.status_code == 200, r.text
    body = r.json()
    assert "terminate this contract" in body["text"]
    assert body["name"] == "contract.txt" and not body["truncated"]


def test_extract_docx():
    import docx
    d = docx.Document()
    for line in CONTRACT.splitlines():
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    r = _extract("contract.docx", buf.getvalue())
    assert r.status_code == 200, r.text
    assert "ten years" in r.json()["text"]


@pytest.mark.parametrize("name, data, code", [
    ("contract.exe", b"MZ....", 400),            # unsupported type
    ("contract.pdf", b"not a pdf at all", 400),  # extension lies
    ("contract.docx", b"plain text", 400),       # extension lies
    ("contract.txt", b"", 400),                  # empty
    ("contract.txt", b"too short", 422),         # nothing to review
])
def test_extract_rejects(name, data, code):
    assert _extract(name, data).status_code == code


def test_extract_path_in_name_is_ignored():
    r = _extract("../../etc/passwd.txt", CONTRACT.encode())
    assert r.status_code == 200
    assert r.json()["name"] == "passwd.txt"


def test_review_rejects_short_text():
    r = client.post("/api/review/stream", json={"text": "too short"})
    assert r.status_code == 400


REPORT = ("**Overall risk: High** because termination ignores notice.\n\n"
          "**Issues**\n1. **[High] No notice on termination**\n"
          "   - Clause: \"terminate this contract at any time without notice\"\n"
          ) + "x" * 3000


class _FakeAgent:
    """Scripted stand-in for LawAgent: one search, streamed text."""
    last = None

    def __init__(self, retriever=None, system=None, max_tokens=None):
        self.system, self.searches, self.sources = system, [], []
        self.on_event = self.on_delta = None
        _FakeAgent.last = self

    def ask(self, question):
        self.question = question
        self.searches.append("Labour Act notice")
        self.on_event("Labour Act notice", "search")
        for i in range(0, len(REPORT), 500):
            self.on_delta(REPORT[i:i + 500])
        return REPORT


def _events(resp):
    return [json.loads(line[5:]) for line in resp.text.split("\n\n")
            if line.startswith("data:")]


def test_review_stream_free_preview(monkeypatch):
    monkeypatch.setattr(server, "LawAgent", _FakeAgent)
    r = client.post("/api/review/stream",
                    json={"text": CONTRACT, "side": "the employee",
                          "focus": "the restraint clause"})
    assert r.status_code == 200
    ev = _events(r)
    assert ev[0] == {"type": "search", "query": "Labour Act notice",
                     "step": "search"}
    streamed = "".join(e["text"] for e in ev if e["type"] == "delta")
    assert len(streamed) <= server.REVIEW_PREVIEW_CHARS   # free: capped
    done = ev[-1]
    assert done["type"] == "done" and done["truncated"] is True
    # the review prompt was used and the document went in as data
    a = _FakeAgent.last
    assert a.system == server.REVIEW_PROMPT
    assert "<document>" in a.question and "the employee" in a.question
    assert "the restraint clause" in a.question
