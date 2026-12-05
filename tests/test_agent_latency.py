"""Offline regressions for bounded research and prompt provider failover."""
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import openai
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent as agent_mod  # noqa: E402
import decompose  # noqa: E402


class _ToolCall:
    def __init__(self, index, query):
        self.index = index
        self.id = f"call_{index}"
        self.function = SimpleNamespace(
            name="search_legislation", arguments=json.dumps({"query": query}))

    def model_dump(self):
        return {"index": self.index, "id": self.id, "type": "function",
                "function": {},
                "extra_content": {"google": {"thought_signature": "test"}}}


class _Completions:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        assert self.script, "Unexpected extra provider request"
        turn = self.script.pop(0)
        if isinstance(turn, Exception):
            raise turn
        if not kwargs.get("stream"):
            message = SimpleNamespace(content=turn, tool_calls=[])
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])
        if isinstance(turn, list):
            delta = SimpleNamespace(content=None, tool_calls=[
                _ToolCall(i, query) for i, query in enumerate(turn)])
        else:
            delta = SimpleNamespace(content=turn, tool_calls=None)
        return iter([SimpleNamespace(choices=[SimpleNamespace(delta=delta)])])


class _Client:
    def __init__(self, script):
        self.chat = SimpleNamespace(completions=_Completions(script))


class _Retriever:
    def __init__(self):
        self.searches = []
        self.multi_searches = []

    def search(self, query, **kwargs):
        self.searches.append(query)
        return [{"doc_title": "Labour Act", "section": "18",
                 "doc_type": "act", "citation": "Labour Act, s 18",
                 "text": "Maternity leave lasts ninety days.",
                 "source_file": "labour.pdf"}]

    def multi_search(self, queries, **kwargs):
        self.multi_searches.append(queries)
        return self.search(queries[0], **kwargs)


def _agent(monkeypatch, script):
    client = _Client(script)
    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: client)
    monkeypatch.setattr(agent_mod, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(agent_mod, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(agent_mod, "GEMINI_MODELS", ["test-model"])
    monkeypatch.setattr(agent_mod, "OLLAMA_MODEL", "")
    monkeypatch.setattr(agent_mod, "_PROVIDER_DOWN", {})
    monkeypatch.setattr(agent_mod, "VERIFY_CITATIONS", True)
    retriever = _Retriever()
    agent = agent_mod.LawAgent(retriever=retriever)
    agent.chain = [{"name": "test-primary", "model": "test-model",
                    "client": client}]
    return agent, client, retriever


def test_regular_research_skips_extra_decomposition_request(monkeypatch):
    agent, _, retriever = _agent(monkeypatch, [])

    def unexpected_split(*args, **kwargs):
        pytest.fail("Regular research must not make a second planning request")

    monkeypatch.setattr(decompose, "subqueries", unexpected_split)
    query = "Can my landlord evict me and retain my rental deposit?"
    agent._run_tool("search_legislation", {"query": query})

    assert retriever.searches == [query]
    assert retriever.multi_searches == []


def test_deep_research_keeps_compound_query_decomposition(monkeypatch):
    agent, _, retriever = _agent(monkeypatch, [])
    agent.deep = True
    split_calls = []
    queries = ["grounds for tenant eviction", "refund of rental deposit"]

    def split(*args, **kwargs):
        split_calls.append(args)
        return queries

    monkeypatch.setattr(decompose, "subqueries", split)
    agent._run_tool("search_legislation", {
        "query": "Can my landlord evict me and retain my rental deposit?"})

    assert len(split_calls) == 1
    assert retriever.multi_searches == [queries]


@pytest.mark.parametrize("batches", [[1, 1, 1, 1, 1], [3, 4], [7]])
def test_research_budget_counts_batched_calls_and_finishes(monkeypatch, batches):
    script = [[f"maternity leave {round_number} {i}" for i in range(size)]
              for round_number, size in enumerate(batches)]
    agent, client, retriever = _agent(monkeypatch, script + ["Final answer."])

    assert agent.ask("Explain maternity leave.") == "Final answer."
    assert len(retriever.searches) == 5
    requests = client.chat.completions.calls
    assert len(requests) == len(batches) + 1
    assert requests[-1].get("tool_choice") == "none"
    assert requests[-1]["tools"] == requests[0]["tools"]
    assert all(request.get("tools") for request in requests[:-1])
    # A skipped call still needs a matching reply, otherwise Gemini and
    # Claude reject the conversation before they can write the answer.
    calls = [call for message in agent.messages
             for call in message.get("tool_calls", [])]
    replies = [message for message in agent.messages
               if message.get("role") == "tool"]
    assert [call["id"] for call in calls] == [
        reply["tool_call_id"] for reply in replies]
    assert len(replies) == sum(batches)
    assert all(call["extra_content"]["google"]["thought_signature"] == "test"
               for call in calls)


def test_last_round_is_reserved_for_an_answer(monkeypatch):
    agent, client, retriever = _agent(
        monkeypatch, [["maternity leave"], "Answer from retrieved evidence."])

    answer = agent._run_rounds([{"type": "function"}], max_rounds=2,
                               max_tool_calls=5)

    assert answer == "Answer from retrieved evidence."
    assert len(retriever.searches) == 1
    final = client.chat.completions.calls[-1]
    assert final.get("tool_choice") == "none"
    assert final["tools"] == [{"type": "function"}]


def test_unsupported_stream_fallback_keeps_final_answer_constraints(monkeypatch):
    response = httpx.Response(400, request=httpx.Request("POST", "https://test"))
    error = openai.BadRequestError("stream unsupported", response=response,
                                 body=None)
    agent, client, _ = _agent(monkeypatch, [error, "Available evidence only."])
    tools = [{"type": "function"}]

    assert agent._run_rounds(tools, max_rounds=1) == "Available evidence only."

    requests = client.chat.completions.calls
    assert len(requests) == 2
    assert requests[0].get("stream") is True
    assert not requests[1].get("stream")
    assert all(request["tools"] == tools for request in requests)
    assert all(request.get("tool_choice") == "none" for request in requests)


def test_citation_repair_allows_one_search_then_requires_answer(monkeypatch):
    agent, client, retriever = _agent(monkeypatch, [
        ["maternity leave"],
        "Section 99 of the Labour Act sets maternity leave.",
        ["Labour Act section 18", "another search", "one more search"],
        "Section 18 of the Labour Act sets maternity leave.",
    ])

    answer = agent.ask("How much maternity leave is provided?")

    assert answer == "Section 18 of the Labour Act sets maternity leave."
    assert agent._repaired is True
    assert agent.unverified == []
    assert len(retriever.searches) == 2  # initial research plus one repair
    assert len(client.chat.completions.calls) == 4
    final = client.chat.completions.calls[-1]
    assert final.get("tool_choice") == "none"
    assert final["tools"] == client.chat.completions.calls[0]["tools"]


def _quota_error():
    response = httpx.Response(429, request=httpx.Request("POST", "https://test"))
    return openai.RateLimitError("quota exhausted", response=response, body=None)


def _timeout_error():
    return openai.APITimeoutError(request=httpx.Request("POST", "https://test"))


@pytest.mark.parametrize("error_factory", [_quota_error, _timeout_error])
def test_exhausted_providers_do_not_add_nonstream_retry(monkeypatch, error_factory):
    agent, first, _ = _agent(monkeypatch, [error_factory()])
    second = _Client([error_factory()])
    agent.chain.append({"name": "test-fallback", "model": "test-model",
                        "client": second})

    with pytest.raises(type(error_factory())):
        agent.ask("Explain maternity leave.")

    for client in (first, second):
        assert len(client.chat.completions.calls) == 1
        assert client.chat.completions.calls[0].get("stream") is True


def test_provider_timeout_moves_to_fallback(monkeypatch):
    agent, first, _ = _agent(monkeypatch, [_timeout_error()])
    second = _Client(["The fallback answered."])
    agent.chain.append({"name": "test-fallback", "model": "test-model",
                        "client": second})

    assert agent.ask("Explain maternity leave.") == "The fallback answered."
    assert len(first.chat.completions.calls) == 1
    assert len(second.chat.completions.calls) == 1
    assert "test-primary" in agent_mod._PROVIDER_DOWN


def test_openai_can_be_selected_as_primary_provider(monkeypatch):
    monkeypatch.setattr(agent_mod, "CAIMEX_API_KEY", "")
    client = _Client(["The OpenAI provider answered."])
    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: client)
    monkeypatch.setattr(agent_mod, "PROVIDER", "openai")
    monkeypatch.setattr(agent_mod, "OPENAI_API_KEY", "test-openai")
    monkeypatch.setattr(agent_mod, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(agent_mod, "GEMINI_API_KEY", "")
    monkeypatch.setattr(agent_mod, "OLLAMA_MODEL", "")
    monkeypatch.setattr(agent_mod, "_PROVIDER_DOWN", {})
    monkeypatch.setattr(agent_mod, "VERIFY_CITATIONS", True)

    agent = agent_mod.LawAgent(retriever=_Retriever())

    assert [p["name"] for p in agent.chain][:2] == ["openai"]
    assert agent.ask("Explain maternity leave.") == "The OpenAI provider answered."


def test_failed_request_does_not_revisit_already_benched_fallback(monkeypatch):
    agent, first, _ = _agent(monkeypatch, [_quota_error()])
    second = _Client([])
    agent.chain.append({"name": "test-fallback", "model": "test-model",
                        "client": second})
    agent_mod._PROVIDER_DOWN["test-fallback"] = float("inf")

    with pytest.raises(openai.RateLimitError):
        agent.ask("Explain maternity leave.")

    assert len(first.chat.completions.calls) == 1
    assert second.chat.completions.calls == []


@pytest.mark.parametrize("timeout_seconds", [45.0, 12.0])
def test_clients_use_bounded_timeout_without_sdk_retries(monkeypatch,
                                                       timeout_seconds):
    options = []

    def client_factory(**kwargs):
        options.append(kwargs)
        return _Client([])

    monkeypatch.setattr(openai, "OpenAI", client_factory)
    monkeypatch.setattr(agent_mod, "CAIMEX_API_KEY", "")
    monkeypatch.setattr(agent_mod, "ANTHROPIC_API_KEY", "test-anthropic")
    monkeypatch.setattr(agent_mod, "GEMINI_API_KEY", "test-gemini")
    monkeypatch.setattr(agent_mod, "GEMINI_MODELS", ["test-model"])
    monkeypatch.setattr(agent_mod, "OLLAMA_MODEL", "test-ollama")
    monkeypatch.setattr(agent_mod, "LLM_TIMEOUT_SECONDS", timeout_seconds)

    agent_mod.LawAgent(retriever=_Retriever())

    assert len(options) == 3
    for kwargs in options:
        assert kwargs["max_retries"] == 0
        assert kwargs["timeout"].read == timeout_seconds
        assert kwargs["timeout"].connect == 5.0
