"""FastAPI web app: patient sign-in + chat endpoint + minimal UI.

Run:  uvicorn app.main:app --reload
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

import anthropic
from fastapi import Cookie, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field

from . import smart_auth
from .assistant import AuditLog, PostVisitAssistant
from .config import settings
from .fhir import HttpFhirClient, MockFhirClient
from .tools import PatientTools

app = FastAPI(title="Post-Visit Assistant")
STATIC = Path(__file__).parent / "static"
SESSION_TTL = 30 * 60  # seconds of inactivity
COOKIE = "pv_session"

_claude = anthropic.Anthropic()
_audit = AuditLog(settings.audit_log)


@dataclass
class Session:
    assistant: PostVisitAssistant
    last_seen: float = field(default_factory=time.time)


# In-memory for the prototype. Production: encrypted server-side store (e.g. Redis
# with TLS + at-rest encryption), tokens never sent to the browser.
_sessions: dict[str, Session] = {}
_pending: dict[str, smart_auth.PendingAuth] = {}
_smart_cfg: smart_auth.SmartConfig | None = None


def _new_session(fhir, patient_id: str) -> str:
    sid = secrets.token_urlsafe(32)
    _sessions[sid] = Session(PostVisitAssistant(
        _claude, PatientTools(fhir, patient_id), _audit,
        model=settings.model,
        emergency_number=settings.emergency_number,
        crisis_line=settings.crisis_line,
        max_iterations=settings.max_tool_iterations,
    ))
    _audit.write("session_start", patient_id, mode=settings.ehr_mode)
    return sid


def _set_cookie(resp: Response, sid: str) -> None:
    resp.set_cookie(COOKIE, sid, httponly=True, samesite="lax", secure=settings.ehr_mode == "smart", max_age=SESSION_TTL)


def _get_session(sid: str | None) -> Session:
    s = _sessions.get(sid or "")
    if not s or time.time() - s.last_seen > SESSION_TTL:
        _sessions.pop(sid or "", None)
        raise HTTPException(401, "Please sign in again.")
    s.last_seen = time.time()
    return s


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/login")
def login():
    global _smart_cfg
    if settings.ehr_mode == "mock":
        sid = _new_session(MockFhirClient(settings.mock_bundle), settings.mock_patient_id)
        resp = RedirectResponse("/")
        _set_cookie(resp, sid)
        return resp
    _smart_cfg = _smart_cfg or smart_auth.discover(settings.fhir_base_url)
    url, pending = smart_auth.start(
        _smart_cfg, client_id=settings.smart_client_id, redirect_uri=settings.smart_redirect_uri,
        scopes=settings.smart_scopes, fhir_base_url=settings.fhir_base_url,
    )
    _pending[pending.state] = pending
    return RedirectResponse(url)


@app.get("/callback")
def callback(code: str, state: str):
    pending = _pending.pop(state, None)
    if not pending or not _smart_cfg:
        raise HTTPException(400, "Sign-in expired. Please start again.")
    token = smart_auth.finish(_smart_cfg, pending, code=code, state=state,
                              client_id=settings.smart_client_id, redirect_uri=settings.smart_redirect_uri)
    sid = _new_session(HttpFhirClient(settings.fhir_base_url, token.access_token), token.patient_id)
    resp = RedirectResponse("/")
    _set_cookie(resp, sid)
    return resp


@app.post("/logout")
def logout(response: Response, pv_session: str | None = Cookie(default=None)):
    _sessions.pop(pv_session or "", None)
    response.delete_cookie(COOKIE)
    return {"ok": True}


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


@app.get("/api/me")
def me(pv_session: str | None = Cookie(default=None)):
    s = _get_session(pv_session)
    return s.assistant.tools.get_patient_profile()


@app.post("/api/chat")
def chat(body: ChatIn, pv_session: str | None = Cookie(default=None)):
    s = _get_session(pv_session)
    reply = s.assistant.ask(body.message)
    return {"reply": reply.text, "kind": reply.kind, "tools_used": reply.tools_used}
