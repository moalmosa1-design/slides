"""FHIR R4 access layer.

Two interchangeable clients:
  * HttpFhirClient - talks to a real EHR FHIR API with a SMART on FHIR access token.
  * MockFhirClient - serves a local FHIR Bundle (synthetic data) for development.

Both expose: read(resource_type, id) and search(resource_type, params).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

import httpx

Resource = dict[str, Any]


class FhirError(Exception):
    pass


class FhirClient(Protocol):
    def read(self, resource_type: str, resource_id: str) -> Resource: ...
    def search(self, resource_type: str, params: dict[str, str]) -> list[Resource]: ...


class HttpFhirClient:
    def __init__(self, base_url: str, access_token: str, timeout: float = 15.0):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/fhir+json"},
            timeout=timeout,
        )

    def read(self, resource_type: str, resource_id: str) -> Resource:
        r = self._http.get(f"{resource_type}/{resource_id}")
        if r.status_code == 404:
            raise FhirError(f"{resource_type}/{resource_id} not found")
        r.raise_for_status()
        return r.json()

    def search(self, resource_type: str, params: dict[str, str]) -> list[Resource]:
        out: list[Resource] = []
        r = self._http.get(resource_type, params=params)
        r.raise_for_status()
        bundle = r.json()
        # Follow at most a few pages so one tool call can't pull an unbounded record.
        for _ in range(5):
            out += [e["resource"] for e in bundle.get("entry", []) if "resource" in e]
            nxt = next((l["url"] for l in bundle.get("link", []) if l.get("relation") == "next"), None)
            if not nxt:
                break
            r = self._http.get(nxt)
            r.raise_for_status()
            bundle = r.json()
        return out


class MockFhirClient:
    """Serves a FHIR Bundle from disk. Supports the search params our tools use."""

    def __init__(self, bundle_path: Path):
        bundle = json.loads(Path(bundle_path).read_text())
        self._resources = [e["resource"] for e in bundle.get("entry", [])]

    def read(self, resource_type: str, resource_id: str) -> Resource:
        for res in self._resources:
            if res["resourceType"] == resource_type and res["id"] == resource_id:
                return res
        raise FhirError(f"{resource_type}/{resource_id} not found")

    def search(self, resource_type: str, params: dict[str, str]) -> list[Resource]:
        hits = [r for r in self._resources if r["resourceType"] == resource_type]
        for key, value in params.items():
            if key in ("patient", "subject"):
                hits = [r for r in hits if patient_ref_id(r) == value.split("/")[-1]]
            elif key == "_id":
                hits = [r for r in hits if r["id"] == value]
            elif key == "encounter":
                hits = [r for r in hits if _encounter_ids(r) & {value.split("/")[-1]}]
            elif key == "category":
                hits = [r for r in hits if value in json.dumps(r.get("category", []))]
            elif key in ("clinical-status", "status"):
                hits = [r for r in hits if value in json.dumps(r.get("clinicalStatus", r.get("status", "")))]
        if params.get("_sort") == "-date":
            hits.sort(key=resource_date, reverse=True)
        if "_count" in params:
            hits = hits[: int(params["_count"])]
        return hits


# ---------- helpers shared by tools ----------

def patient_ref_id(res: Resource) -> str | None:
    if res.get("resourceType") == "Patient":
        return res.get("id")
    ref = (res.get("subject") or res.get("patient") or {}).get("reference", "")
    return ref.split("/")[-1] or None


def _encounter_ids(res: Resource) -> set[str]:
    ids = set()
    if "encounter" in res:
        ids.add(res["encounter"].get("reference", "").split("/")[-1])
    for enc in (res.get("context") or {}).get("encounter", []):
        ids.add(enc.get("reference", "").split("/")[-1])
    return ids


def resource_date(res: Resource) -> str:
    for key in ("effectiveDateTime", "authoredOn", "recordedDate", "onsetDateTime", "performedDateTime", "date"):
        if res.get(key):
            return res[key]
    period = res.get("period") or res.get("performedPeriod") or {}
    return period.get("start", "")


def text_of(concept: dict | None) -> str:
    """Human-readable label of a CodeableConcept."""
    if not concept:
        return ""
    if concept.get("text"):
        return concept["text"]
    codings = concept.get("coding") or []
    return next((c.get("display") for c in codings if c.get("display")), codings[0].get("code", "") if codings else "")
