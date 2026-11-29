"""SMART on FHIR "standalone patient launch" (OAuth 2.0 authorization code + PKCE).

Flow: /login -> EHR authorize page (patient signs in with their portal account)
-> /callback?code=... -> token exchange -> access_token + `patient` id.
The `patient` value in the token response is what scopes every tool call.

Spec: https://build.fhir.org/ig/HL7/smart-app-launch/
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx


@dataclass
class SmartConfig:
    authorization_endpoint: str
    token_endpoint: str


@dataclass
class PendingAuth:
    state: str
    code_verifier: str


@dataclass
class SmartToken:
    access_token: str
    patient_id: str
    expires_in: int | None
    refresh_token: str | None


def discover(fhir_base_url: str) -> SmartConfig:
    r = httpx.get(fhir_base_url.rstrip("/") + "/.well-known/smart-configuration", timeout=10)
    r.raise_for_status()
    cfg = r.json()
    return SmartConfig(cfg["authorization_endpoint"], cfg["token_endpoint"])


def start(cfg: SmartConfig, *, client_id: str, redirect_uri: str, scopes: str, fhir_base_url: str) -> tuple[str, PendingAuth]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    url = cfg.authorization_endpoint + "?" + urlencode({
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scopes,
        "state": state,
        "aud": fhir_base_url,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    return url, PendingAuth(state, verifier)


def finish(cfg: SmartConfig, pending: PendingAuth, *, code: str, state: str, client_id: str, redirect_uri: str) -> SmartToken:
    if not secrets.compare_digest(state, pending.state):
        raise PermissionError("OAuth state mismatch")
    r = httpx.post(cfg.token_endpoint, data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": pending.code_verifier,
    }, timeout=15)
    r.raise_for_status()
    tok = r.json()
    if not tok.get("patient"):
        raise PermissionError("EHR did not return a patient context; request the launch/patient scope")
    return SmartToken(tok["access_token"], tok["patient"], tok.get("expires_in"), tok.get("refresh_token"))
