"""Exercises the chat loop with a scripted fake Claude client (no network)."""

import json
from pathlib import Path
from types import SimpleNamespace as NS

from app.assistant import AuditLog, PostVisitAssistant
from app.fhir import MockFhirClient
from app.tools import PatientTools

BUNDLE = Path(__file__).resolve().parent.parent / "sample_data" / "patient_bundle.json"


class FakeMessages:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})  # snapshot
        return self.responses.pop(0)


def fake_client(responses):
    msgs = FakeMessages(responses)
    return NS(beta=NS(messages=msgs)), msgs


def resp(stop, *blocks):
    return NS(stop_reason=stop, content=list(blocks), model="claude-opus-5-5", stop_details=None)


def make(tmp_path, responses):
    client, msgs = fake_client(responses)
    a = PostVisitAssistant(client, PatientTools(MockFhirClient(BUNDLE), "pat-001"), AuditLog(tmp_path / "audit.jsonl"),
                           model="claude-opus-5-5", emergency_number="911", crisis_line="988")
    return a, msgs


def test_tool_loop(tmp_path):
    a, msgs = make(tmp_path, [
        resp("tool_use", NS(type="tool_use", id="t1", name="list_visits", input={})),
        resp("end_turn", NS(type="text", text="Your last visit was to the ED on 12 March.")),
    ])
    r = a.ask("When was my last visit?")
    assert r.kind == "answer" and "12 March" in r.text and r.tools_used == ["list_visits"]
    tool_result = msgs.calls[1]["messages"][-1]["content"][0]
    assert tool_result["tool_use_id"] == "t1" and not tool_result["is_error"]
    assert "enc-ed-0312" in tool_result["content"]
    assert msgs.calls[0]["fallbacks"] == "default"
    audit = [json.loads(l) for l in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert [e["event"] for e in audit] == ["ehr_read", "answer"]
    assert "pat-001" not in (tmp_path / "audit.jsonl").read_text()


def test_tool_error_returned_to_model(tmp_path):
    a, msgs = make(tmp_path, [
        resp("tool_use", NS(type="tool_use", id="t1", name="get_visit_details", input={"encounter_id": "enc-other"})),
        resp("end_turn", NS(type="text", text="I couldn't find that visit.")),
    ])
    a.ask("Tell me about visit enc-other")
    result = msgs.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "Fracture" not in result["content"]


def test_emergency_skips_model(tmp_path):
    a, msgs = make(tmp_path, [])
    r = a.ask("I have chest pain right now")
    assert r.kind == "emergency" and msgs.calls == []


def test_refusal_rolls_back_history(tmp_path):
    a, _ = make(tmp_path, [resp("refusal")])
    r = a.ask("something")
    assert r.kind == "refusal" and a.messages == []
