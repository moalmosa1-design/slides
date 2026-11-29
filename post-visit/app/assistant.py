"""The chat loop: patient message -> Claude (+ EHR tools) -> answer.

A manual tool loop is used (rather than the SDK's beta tool runner) so that
every tool call passes through one place where it is validated and written
to the audit log.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anthropic

from .fhir import FhirError
from .prompts import build_system_prompt
from .safety import check_message
from .tools import TOOL_DEFINITIONS, PatientTools, ToolInputError

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
REFUSAL_REPLY = (
    "I'm not able to help with that request here. For questions about your care, "
    "please contact your care team directly."
)
ERROR_REPLY = "Sorry, I couldn't reach the assistant service just now. Please try again in a moment."


@dataclass
class Reply:
    text: str
    kind: str = "answer"  # answer | emergency | self_harm | refusal | error | incomplete
    tools_used: list[str] = field(default_factory=list)


class AuditLog:
    """Append-only JSON lines. Records WHAT was accessed, never record contents."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def write(self, event: str, patient_id: str, **fields: Any) -> None:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "event": event,
            # Pseudonymous ID - map back via your EHR if an investigation needs it.
            "patient": hashlib.sha256(patient_id.encode()).hexdigest()[:16],
            **fields,
        }
        with self.path.open("a") as f:
            f.write(json.dumps(entry) + "\n")


def _echo_safe(content: list[Any]) -> list[Any]:
    """After a mid-output refusal fallback, model-internal blocks before the last
    `fallback` block must not be sent back (thinking / tool_use). Keep the rest."""
    last = max((i for i, b in enumerate(content) if b.type == "fallback"), default=-1)
    if last < 0:
        return list(content)
    drop = {"thinking", "redacted_thinking", "tool_use"}
    return [b for i, b in enumerate(content) if i >= last or b.type not in drop]


class PostVisitAssistant:
    def __init__(
        self,
        client: anthropic.Anthropic,
        tools: PatientTools,
        audit: AuditLog,
        *,
        model: str,
        emergency_number: str,
        crisis_line: str,
        max_iterations: int = 8,
    ):
        self.client = client
        self.tools = tools
        self.audit = audit
        self.model = model
        self.emergency_number = emergency_number
        self.crisis_line = crisis_line
        self.max_iterations = max_iterations
        self.system = [{
            "type": "text",
            "text": build_system_prompt(emergency_number, crisis_line),
            "cache_control": {"type": "ephemeral"},
        }]
        self.messages: list[dict[str, Any]] = []

    @property
    def patient_id(self) -> str:
        return self.tools.patient_id

    def ask(self, text: str) -> Reply:
        text = text.strip()[:4000]
        safety = check_message(text, self.emergency_number, self.crisis_line)
        if safety:
            self.audit.write("safety_escalation", self.patient_id, kind=safety.kind)
            return Reply(safety.message, kind=safety.kind)

        checkpoint = len(self.messages)
        self.messages.append({"role": "user", "content": text})
        tools_used: list[str] = []

        for _ in range(self.max_iterations):
            try:
                response = self.client.beta.messages.create(
                    model=self.model,
                    max_tokens=16000,
                    system=self.system,
                    tools=TOOL_DEFINITIONS,
                    messages=self.messages,
                    thinking={"type": "adaptive"},
                    output_config={"effort": "high"},
                    betas=[FALLBACK_BETA],
                    fallbacks="default",
                )
            except anthropic.APIStatusError as e:
                log.error("Claude API error %s request_id=%s", e.status_code, e.request_id)
                del self.messages[checkpoint:]
                return Reply(ERROR_REPLY, kind="error", tools_used=tools_used)
            except anthropic.APIConnectionError:
                log.exception("Claude API connection error")
                del self.messages[checkpoint:]
                return Reply(ERROR_REPLY, kind="error", tools_used=tools_used)

            if response.stop_reason == "refusal":
                category = getattr(response.stop_details, "category", None)
                self.audit.write("refusal", self.patient_id, category=category, request_id=getattr(response, "_request_id", None))
                del self.messages[checkpoint:]  # keep history valid and free of the declined turn
                return Reply(REFUSAL_REPLY, kind="refusal", tools_used=tools_used)

            self.messages.append({"role": "assistant", "content": _echo_safe(response.content)})

            if response.stop_reason == "pause_turn":
                continue

            tool_calls = [b for b in response.content if b.type == "tool_use"]
            if response.stop_reason == "tool_use" and tool_calls:
                self.messages.append({"role": "user", "content": [self._run_tool(b, tools_used) for b in tool_calls]})
                continue

            answer = "\n".join(b.text for b in response.content if b.type == "text").strip()
            kind = "incomplete" if response.stop_reason == "max_tokens" else "answer"
            self.audit.write("answer", self.patient_id, tools=tools_used, model=response.model,
                             stop_reason=response.stop_reason, request_id=getattr(response, "_request_id", None))
            return Reply(answer or "I wasn't able to put together an answer. Could you rephrase?", kind, tools_used)

        self.audit.write("iteration_limit", self.patient_id, tools=tools_used)
        return Reply(
            "That question needed more lookups than I can do at once. Could you ask about one visit or topic at a time?",
            kind="incomplete", tools_used=tools_used,
        )

    def _run_tool(self, block: Any, tools_used: list[str]) -> dict[str, Any]:
        tools_used.append(block.name)
        args = block.input if isinstance(block.input, dict) else {}
        try:
            content, is_error = self.tools.run(block.name, args), False
        except (ToolInputError, FhirError) as e:
            content, is_error = str(e), True
        except Exception:  # EHR outage, unexpected FHIR shape, ...
            log.exception("Tool %s failed", block.name)
            content, is_error = "The medical record system could not be reached for this lookup.", True
        self.audit.write("ehr_read", self.patient_id, tool=block.name, args=args, ok=not is_error)
        return {"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": is_error}
