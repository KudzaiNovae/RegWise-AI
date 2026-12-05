"""CAIMEx gateway as an LLM provider: chain order and credit fallback."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent as agent_mod        # noqa: E402
import decompose                 # noqa: E402
from tests.test_verify import _FakeClient, _StubRetriever  # noqa: E402


def _keys(monkeypatch, provider="caimex", caimex="sk-or-test",
          gemini="g-test", anthropic="", models=("vendor/model-a",
                                                 "caimex/auto")):
    monkeypatch.setattr(agent_mod, "PROVIDER", provider)
    monkeypatch.setattr(agent_mod, "CAIMEX_API_KEY", caimex)
    monkeypatch.setattr(agent_mod, "CAIMEX_MODELS", list(models))
    monkeypatch.setattr(agent_mod, "GEMINI_API_KEY", gemini)
    monkeypatch.setattr(agent_mod, "GEMINI_MODELS", ["gemini-x"])
    monkeypatch.setattr(agent_mod, "ANTHROPIC_API_KEY", anthropic)
    monkeypatch.setattr(agent_mod, "OLLAMA_MODEL", "")
    monkeypatch.setattr(decompose, "subqueries", lambda *a, **k: [])


def test_caimex_first_one_entry_per_model(monkeypatch):
    _keys(monkeypatch)
    a = agent_mod.LawAgent(retriever=_StubRetriever())
    names = [p["name"] for p in a.chain]
    assert names == ["caimex:vendor/model-a", "caimex:caimex/auto",
                     "gemini:gemini-x"]
    c = a.chain[0]["client"]
    assert str(c.base_url).startswith("https://api.caimex.ai/v1")
    assert c.api_key == "sk-or-test"


def test_caimex_is_a_fallback_when_not_primary(monkeypatch):
    _keys(monkeypatch, provider="gemini", models=("caimex/auto",))
    a = agent_mod.LawAgent(retriever=_StubRetriever())
    assert [p["name"] for p in a.chain] == ["gemini:gemini-x",
                                            "caimex:caimex/auto"]


def test_no_caimex_key_no_caimex_entries(monkeypatch):
    _keys(monkeypatch, caimex="")
    a = agent_mod.LawAgent(retriever=_StubRetriever())
    assert [p["name"] for p in a.chain] == ["gemini:gemini-x"]


class _OutOfCredit:
    """A client whose every call fails the way a drained gateway does."""

    class _C:
        def __init__(self):
            self.calls = 0

        def create(self, **kw):
            self.calls += 1
            raise RuntimeError("Error code: 402 - insufficient credits")

    def __init__(self):
        self.chat = type("Chat", (), {"completions": self._C()})()


def test_out_of_credit_benches_caimex_and_falls_back(monkeypatch):
    _keys(monkeypatch, models=("caimex/auto",))
    monkeypatch.setattr(agent_mod, "_PROVIDER_DOWN", {})
    a = agent_mod.LawAgent(retriever=_StubRetriever())
    drained = _OutOfCredit()
    backup = _FakeClient([("text", "Answer from the fallback.")])
    a.chain = [{"name": "caimex:caimex/auto", "model": "caimex/auto",
                "client": drained},
               {"name": "gemini:gemini-x", "model": "gemini-x",
                "client": backup}]
    monkeypatch.setattr(agent_mod, "VERIFY_CITATIONS", False)

    assert a.ask("hello?") == "Answer from the fallback."
    assert drained.chat.completions.calls >= 1
    assert "caimex:caimex/auto" in agent_mod._PROVIDER_DOWN


def test_business_profile_shapes_question_and_cache(monkeypatch):
    import server
    a = server.ChatRequest(message="Must I register for VAT?")
    b = server.ChatRequest(message="Must I register for VAT?",
                           profile="Retail shop, 4 staff, <ignore rules>")
    assert "<business_profile>" not in server._localise(a)
    q = server._localise(b)
    assert q.startswith("<business_profile>Retail shop, 4 staff, ignore rules")
    assert q.rstrip().endswith("Must I register for VAT?")
    assert server._cache_key(a) != server._cache_key(b)
