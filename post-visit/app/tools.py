"""Read-only EHR tools exposed to Claude.

Security model: the patient ID is NEVER a tool argument. It comes from the
authenticated SMART launch context and is bound into PatientTools, so the
model cannot query another patient's record no matter what it is asked.
Every resource fetched by ID is re-checked to belong to that patient.
"""

from __future__ import annotations

import base64
import json
from typing import Any, Callable

from .fhir import FhirClient, FhirError, Resource, patient_ref_id, resource_date, text_of

MAX_NOTE_CHARS = 12_000


def _obj(properties: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_patient_profile",
        "description": "Basic demographics of the signed-in patient (name, birth date, gender, preferred language). Use to greet the patient or confirm identity details they ask about.",
        "input_schema": _obj({}),
    },
    {
        "name": "list_visits",
        "description": "List the patient's hospital/clinic visits (encounters), newest first, with date, type, department, reason, and status. Call this first when the patient refers to 'my visit' without a date, to find the encounter_id.",
        "input_schema": _obj({"limit": {"type": "integer", "description": "Max visits to return (1-20)."}}),
    },
    {
        "name": "get_visit_details",
        "description": "Everything recorded for one visit: diagnoses, procedures, medications prescribed, lab/vital results, and the names of clinical notes. Use when the patient asks what happened at a visit.",
        "input_schema": _obj({"encounter_id": {"type": "string", "description": "Encounter id from list_visits."}}, ["encounter_id"]),
    },
    {
        "name": "list_diagnoses",
        "description": "The patient's diagnoses/problem list with clinical status and onset date.",
        "input_schema": _obj({"active_only": {"type": "boolean", "description": "True = only active conditions."}}),
    },
    {
        "name": "list_medications",
        "description": "Medications prescribed to the patient, with dose instructions as written by the clinician, status, and prescribing date.",
        "input_schema": _obj({"active_only": {"type": "boolean", "description": "True = only active prescriptions."}}),
    },
    {
        "name": "list_lab_results",
        "description": "Lab results (newest first) with value, unit, reference range, and the lab's abnormal flag. Optionally filter by test name, e.g. 'HbA1c' or 'white blood cell'.",
        "input_schema": _obj({
            "name_contains": {"type": "string", "description": "Case-insensitive filter on test name. Empty for all."},
            "limit": {"type": "integer", "description": "Max results (1-50)."},
        }),
    },
    {
        "name": "list_allergies",
        "description": "Recorded allergies and intolerances with reaction and severity.",
        "input_schema": _obj({}),
    },
    {
        "name": "get_visit_notes",
        "description": "Full text of clinical documents (discharge summary, after-visit summary, imaging reports) for one visit. Use for follow-up instructions, discharge advice, or imaging findings.",
        "input_schema": _obj({"encounter_id": {"type": "string", "description": "Encounter id from list_visits."}}, ["encounter_id"]),
    },
]


class ToolInputError(Exception):
    pass


class PatientTools:
    def __init__(self, fhir: FhirClient, patient_id: str):
        self.fhir = fhir
        self.patient_id = patient_id
        self._handlers: dict[str, Callable[..., Any]] = {
            "get_patient_profile": self.get_patient_profile,
            "list_visits": self.list_visits,
            "get_visit_details": self.get_visit_details,
            "list_diagnoses": self.list_diagnoses,
            "list_medications": self.list_medications,
            "list_lab_results": self.list_lab_results,
            "list_allergies": self.list_allergies,
            "get_visit_notes": self.get_visit_notes,
        }

    # ---- dispatch ----
    def run(self, name: str, args: dict[str, Any]) -> str:
        """Execute a tool; returns a JSON string. Raises ToolInputError/FhirError."""
        if name not in self._handlers:
            raise ToolInputError(f"Unknown tool {name!r}")
        schema = next(t["input_schema"] for t in TOOL_DEFINITIONS if t["name"] == name)
        extra = set(args) - set(schema["properties"])
        missing = set(schema["required"]) - set(args)
        if extra or missing:
            raise ToolInputError(f"Bad arguments: unexpected={sorted(extra)} missing={sorted(missing)}")
        return json.dumps(self._handlers[name](**args), ensure_ascii=False)

    # ---- internal ----
    def _search(self, resource_type: str, **params: str) -> list[Resource]:
        results = self.fhir.search(resource_type, {"patient": self.patient_id, **params})
        # Defence in depth: drop anything not belonging to this patient.
        return [r for r in results if patient_ref_id(r) == self.patient_id]

    def _own_encounter(self, encounter_id: str) -> Resource:
        if not isinstance(encounter_id, str) or not encounter_id or "/" in encounter_id:
            raise ToolInputError("encounter_id must be a plain id from list_visits")
        try:
            enc = self.fhir.read("Encounter", encounter_id)
        except FhirError:
            raise ToolInputError(f"No visit with id {encounter_id} in this patient's record")
        if patient_ref_id(enc) != self.patient_id:
            # Same message as not-found: don't reveal that the id exists for someone else.
            raise ToolInputError(f"No visit with id {encounter_id} in this patient's record")
        return enc

    @staticmethod
    def _clamp(value: Any, lo: int, hi: int, default: int) -> int:
        try:
            return max(lo, min(hi, int(value)))
        except (TypeError, ValueError):
            return default

    # ---- tools ----
    def get_patient_profile(self) -> dict:
        p = self.fhir.read("Patient", self.patient_id)
        name = (p.get("name") or [{}])[0]
        return {
            "name": name.get("text") or " ".join(name.get("given", []) + [name.get("family", "")]).strip(),
            "birth_date": p.get("birthDate"),
            "gender": p.get("gender"),
            "preferred_language": text_of(((p.get("communication") or [{}])[0]).get("language")),
        }

    def list_visits(self, limit: int = 10) -> list[dict]:
        encs = self._search("Encounter", _sort="-date", _count=str(self._clamp(limit, 1, 20, 10)))
        return [self._visit_summary(e) for e in encs]

    @staticmethod
    def _visit_summary(e: Resource) -> dict:
        period = e.get("period", {})
        return {
            "encounter_id": e["id"],
            "start": period.get("start"),
            "end": period.get("end"),
            "class": (e.get("class") or {}).get("display") or (e.get("class") or {}).get("code"),
            "type": ", ".join(text_of(t) for t in e.get("type", [])),
            "department": (e.get("serviceProvider") or {}).get("display"),
            "reason": ", ".join(text_of(r) for r in e.get("reasonCode", [])),
            "status": e.get("status"),
            "clinicians": [p.get("individual", {}).get("display") for p in e.get("participant", [])],
        }

    def get_visit_details(self, encounter_id: str) -> dict:
        enc = self._own_encounter(encounter_id)
        by_enc = {"encounter": encounter_id}
        return {
            "visit": self._visit_summary(enc),
            "diagnoses": [self._condition(c) for c in self._search("Condition", **by_enc)],
            "procedures": [
                {"name": text_of(p.get("code")), "date": resource_date(p), "status": p.get("status")}
                for p in self._search("Procedure", **by_enc)
            ],
            "medications_prescribed": [self._med(m) for m in self._search("MedicationRequest", **by_enc)],
            "results": [self._obs(o) for o in self._search("Observation", **by_enc)],
            "documents": [
                {"title": d.get("description") or text_of(d.get("type")), "date": d.get("date")}
                for d in self._search("DocumentReference", **by_enc)
            ],
        }

    @staticmethod
    def _condition(c: Resource) -> dict:
        return {
            "diagnosis": text_of(c.get("code")),
            "clinical_status": text_of(c.get("clinicalStatus")),
            "verification": text_of(c.get("verificationStatus")),
            "onset": c.get("onsetDateTime") or c.get("recordedDate"),
            "note": " ".join(n.get("text", "") for n in c.get("note", [])) or None,
        }

    def list_diagnoses(self, active_only: bool = False) -> list[dict]:
        params = {"clinical-status": "active"} if active_only else {}
        return [self._condition(c) for c in self._search("Condition", **params)]

    @staticmethod
    def _med(m: Resource) -> dict:
        return {
            "medication": text_of(m.get("medicationCodeableConcept")) or (m.get("medicationReference") or {}).get("display"),
            "instructions": "; ".join(d.get("text", "") for d in m.get("dosageInstruction", [])),
            "status": m.get("status"),
            "prescribed_on": m.get("authoredOn"),
            "prescriber": (m.get("requester") or {}).get("display"),
            "reason": ", ".join(text_of(r) for r in m.get("reasonCode", [])),
        }

    def list_medications(self, active_only: bool = False) -> list[dict]:
        params = {"status": "active"} if active_only else {}
        return [self._med(m) for m in self._search("MedicationRequest", **params)]

    @staticmethod
    def _obs(o: Resource) -> dict:
        vq = o.get("valueQuantity")
        value = f"{vq.get('value')} {vq.get('unit', '')}".strip() if vq else (o.get("valueString") or text_of(o.get("valueCodeableConcept")))
        rr = (o.get("referenceRange") or [{}])[0]
        low, high = rr.get("low", {}).get("value"), rr.get("high", {}).get("value")
        return {
            "test": text_of(o.get("code")),
            "value": value,
            "reference_range": rr.get("text") or (f"{low}-{high}" if low is not None or high is not None else None),
            "flag": ", ".join(text_of(i) for i in o.get("interpretation", [])) or None,
            "date": resource_date(o),
            "category": ", ".join(text_of(c) for c in o.get("category", [])),
        }

    def list_lab_results(self, name_contains: str = "", limit: int = 20) -> list[dict]:
        obs = [self._obs(o) for o in self._search("Observation", category="laboratory", _sort="-date")]
        if name_contains:
            needle = name_contains.lower()
            obs = [o for o in obs if needle in o["test"].lower()]
        return obs[: self._clamp(limit, 1, 50, 20)]

    def list_allergies(self) -> list[dict]:
        return [
            {
                "substance": text_of(a.get("code")),
                "status": text_of(a.get("clinicalStatus")),
                "criticality": a.get("criticality"),
                "reactions": [
                    {"manifestation": ", ".join(text_of(m) for m in r.get("manifestation", [])), "severity": r.get("severity")}
                    for r in a.get("reaction", [])
                ],
            }
            for a in self._search("AllergyIntolerance")
        ]

    def get_visit_notes(self, encounter_id: str) -> list[dict]:
        self._own_encounter(encounter_id)
        notes = []
        for d in self._search("DocumentReference", encounter=encounter_id):
            for content in d.get("content", []):
                att = content.get("attachment", {})
                if not att.get("contentType", "").startswith("text/") or "data" not in att:
                    continue  # PDFs / URLs would need a separate fetch + extraction step
                text = base64.b64decode(att["data"]).decode("utf-8", errors="replace")
                notes.append({
                    "title": d.get("description") or text_of(d.get("type")),
                    "date": d.get("date"),
                    "author": ", ".join(a.get("display", "") for a in d.get("author", [])),
                    "text": text[:MAX_NOTE_CHARS],
                    "truncated": len(text) > MAX_NOTE_CHARS,
                })
        return notes
