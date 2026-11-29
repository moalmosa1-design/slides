"""Generates patient_bundle.json - a small, fully SYNTHETIC FHIR R4 record for development.

python sample_data/build_bundle.py
"""

import base64
import json
from pathlib import Path

P = "Patient/pat-001"


def cc(text, code=None, system="http://snomed.info/sct"):
    c = {"text": text}
    if code:
        c["coding"] = [{"system": system, "code": code, "display": text}]
    return c


def note(text):
    return [{"attachment": {"contentType": "text/plain", "data": base64.b64encode(text.encode()).decode()}}]


DISCHARGE = """EMERGENCY DEPARTMENT DISCHARGE SUMMARY
Diagnosis: Community-acquired pneumonia, right lower lobe.
History: 3 days of fever, cough with yellow sputum, and tiredness.
Findings: Temp 38.6 C, oxygen saturation 94% on room air. Chest X-ray shows right lower lobe consolidation. White blood cell count raised at 14.2.
Treatment in ED: IV fluids, first dose of antibiotic, paracetamol.
Discharged home in stable condition.
Medications: Amoxicillin-clavulanate 875/125 mg by mouth twice daily for 7 days. Paracetamol 1 g every 6 hours as needed for fever, max 4 g per day.
Follow-up: See your primary care doctor in 7-10 days. Repeat chest X-ray in 6 weeks.
Return to the ED if: trouble breathing, chest pain, confusion, fever above 39.5 C after 48 hours of antibiotics, or unable to keep fluids down.
Dr. L. Haddad, Emergency Medicine"""

XRAY = """CHEST X-RAY, 2 VIEWS
Impression: Patchy consolidation in the right lower lobe consistent with pneumonia. No pleural effusion. Heart size normal.
Dr. K. Osei, Radiology"""

CLINIC = """DIABETES CLINIC - AFTER VISIT SUMMARY
Your HbA1c is 7.8%, up from 7.2% six months ago. Target agreed: below 7%.
Plan: Continue metformin 1000 mg twice daily with meals. Dietitian referral placed. Walk 30 minutes, 5 days a week.
Next appointment: 3 months, with repeat HbA1c beforehand.
Dr. R. Mensah, Endocrinology"""

resources = [
    {"resourceType": "Patient", "id": "pat-001", "name": [{"given": ["Sam"], "family": "Rivera", "text": "Sam Rivera"}],
     "gender": "female", "birthDate": "1971-04-09",
     "communication": [{"language": cc("English", "en", "urn:ietf:bcp:47")}]},
    # A second patient - tools must never return this record.
    {"resourceType": "Patient", "id": "pat-002", "name": [{"text": "Other Person"}], "birthDate": "1980-01-01"},
    {"resourceType": "Encounter", "id": "enc-other", "status": "finished", "subject": {"reference": "Patient/pat-002"},
     "class": {"code": "EMER"}, "period": {"start": "2026-03-01T10:00:00Z"}, "reasonCode": [cc("Fracture")]},

    # ---- Visit 1: ED, pneumonia ----
    {"resourceType": "Encounter", "id": "enc-ed-0312", "status": "finished", "subject": {"reference": P},
     "class": {"code": "EMER", "display": "Emergency"}, "type": [cc("Emergency department visit")],
     "period": {"start": "2026-03-12T19:40:00Z", "end": "2026-03-13T01:15:00Z"},
     "reasonCode": [cc("Fever and cough")], "serviceProvider": {"display": "Emergency Department"},
     "participant": [{"individual": {"display": "Dr. L. Haddad"}}]},
    {"resourceType": "Condition", "id": "cond-pna", "subject": {"reference": P}, "encounter": {"reference": "Encounter/enc-ed-0312"},
     "code": cc("Community-acquired pneumonia", "385093006"), "clinicalStatus": cc("active"),
     "verificationStatus": cc("confirmed"), "onsetDateTime": "2026-03-09"},
    {"resourceType": "Observation", "id": "obs-wbc", "status": "final", "subject": {"reference": P},
     "encounter": {"reference": "Encounter/enc-ed-0312"}, "category": [cc("laboratory")],
     "code": cc("White blood cell count"), "effectiveDateTime": "2026-03-12T20:10:00Z",
     "valueQuantity": {"value": 14.2, "unit": "10*3/uL"},
     "referenceRange": [{"low": {"value": 4.0}, "high": {"value": 11.0}}], "interpretation": [cc("High")]},
    {"resourceType": "Observation", "id": "obs-crp", "status": "final", "subject": {"reference": P},
     "encounter": {"reference": "Encounter/enc-ed-0312"}, "category": [cc("laboratory")],
     "code": cc("C-reactive protein"), "effectiveDateTime": "2026-03-12T20:10:00Z",
     "valueQuantity": {"value": 86, "unit": "mg/L"}, "referenceRange": [{"high": {"value": 5}, "text": "< 5 mg/L"}],
     "interpretation": [cc("High")]},
    {"resourceType": "Observation", "id": "obs-spo2", "status": "final", "subject": {"reference": P},
     "encounter": {"reference": "Encounter/enc-ed-0312"}, "category": [cc("vital-signs")],
     "code": cc("Oxygen saturation"), "effectiveDateTime": "2026-03-12T19:50:00Z",
     "valueQuantity": {"value": 94, "unit": "%"}},
    {"resourceType": "Procedure", "id": "proc-cxr", "status": "completed", "subject": {"reference": P},
     "encounter": {"reference": "Encounter/enc-ed-0312"}, "code": cc("Chest X-ray"), "performedDateTime": "2026-03-12T20:30:00Z"},
    {"resourceType": "MedicationRequest", "id": "med-amox", "status": "completed", "intent": "order", "subject": {"reference": P},
     "encounter": {"reference": "Encounter/enc-ed-0312"}, "medicationCodeableConcept": cc("Amoxicillin-clavulanate 875/125 mg tablet"),
     "dosageInstruction": [{"text": "Take 1 tablet by mouth twice daily for 7 days"}], "authoredOn": "2026-03-13",
     "requester": {"display": "Dr. L. Haddad"}, "reasonCode": [cc("Community-acquired pneumonia")]},
    {"resourceType": "MedicationRequest", "id": "med-para", "status": "active", "intent": "order", "subject": {"reference": P},
     "encounter": {"reference": "Encounter/enc-ed-0312"}, "medicationCodeableConcept": cc("Paracetamol 500 mg tablet"),
     "dosageInstruction": [{"text": "Take 2 tablets (1 g) every 6 hours as needed for fever. Max 8 tablets (4 g) in 24 hours"}],
     "authoredOn": "2026-03-13", "requester": {"display": "Dr. L. Haddad"}},
    {"resourceType": "DocumentReference", "id": "doc-ed-dc", "status": "current", "subject": {"reference": P},
     "context": {"encounter": [{"reference": "Encounter/enc-ed-0312"}]}, "type": cc("Discharge summary"),
     "description": "ED discharge summary", "date": "2026-03-13T01:10:00Z", "author": [{"display": "Dr. L. Haddad"}],
     "content": note(DISCHARGE)},
    {"resourceType": "DocumentReference", "id": "doc-cxr", "status": "current", "subject": {"reference": P},
     "context": {"encounter": [{"reference": "Encounter/enc-ed-0312"}]}, "type": cc("Radiology report"),
     "description": "Chest X-ray report", "date": "2026-03-12T21:00:00Z", "author": [{"display": "Dr. K. Osei"}],
     "content": note(XRAY)},

    # ---- Visit 2: diabetes clinic ----
    {"resourceType": "Encounter", "id": "enc-clinic-0205", "status": "finished", "subject": {"reference": P},
     "class": {"code": "AMB", "display": "Outpatient"}, "type": [cc("Endocrinology follow-up")],
     "period": {"start": "2026-02-05T09:00:00Z", "end": "2026-02-05T09:30:00Z"},
     "reasonCode": [cc("Type 2 diabetes review")], "serviceProvider": {"display": "Diabetes Clinic"},
     "participant": [{"individual": {"display": "Dr. R. Mensah"}}]},
    {"resourceType": "Condition", "id": "cond-t2dm", "subject": {"reference": P}, "encounter": {"reference": "Encounter/enc-clinic-0205"},
     "code": cc("Type 2 diabetes mellitus", "44054006"), "clinicalStatus": cc("active"),
     "verificationStatus": cc("confirmed"), "onsetDateTime": "2019-06-01"},
    {"resourceType": "Observation", "id": "obs-a1c", "status": "final", "subject": {"reference": P},
     "encounter": {"reference": "Encounter/enc-clinic-0205"}, "category": [cc("laboratory")],
     "code": cc("Hemoglobin A1c (HbA1c)"), "effectiveDateTime": "2026-02-01",
     "valueQuantity": {"value": 7.8, "unit": "%"}, "referenceRange": [{"text": "Below 5.7% (non-diabetic); individual target set by clinician"}],
     "interpretation": [cc("High")]},
    {"resourceType": "Observation", "id": "obs-a1c-old", "status": "final", "subject": {"reference": P},
     "category": [cc("laboratory")], "code": cc("Hemoglobin A1c (HbA1c)"), "effectiveDateTime": "2025-08-04",
     "valueQuantity": {"value": 7.2, "unit": "%"}, "interpretation": [cc("High")]},
    {"resourceType": "MedicationRequest", "id": "med-metformin", "status": "active", "intent": "order", "subject": {"reference": P},
     "encounter": {"reference": "Encounter/enc-clinic-0205"}, "medicationCodeableConcept": cc("Metformin 1000 mg tablet"),
     "dosageInstruction": [{"text": "Take 1 tablet by mouth twice daily with meals"}], "authoredOn": "2026-02-05",
     "requester": {"display": "Dr. R. Mensah"}, "reasonCode": [cc("Type 2 diabetes mellitus")]},
    {"resourceType": "DocumentReference", "id": "doc-clinic", "status": "current", "subject": {"reference": P},
     "context": {"encounter": [{"reference": "Encounter/enc-clinic-0205"}]}, "type": cc("After visit summary"),
     "description": "Diabetes clinic after-visit summary", "date": "2026-02-05T09:40:00Z",
     "author": [{"display": "Dr. R. Mensah"}], "content": note(CLINIC)},

    {"resourceType": "AllergyIntolerance", "id": "allergy-sulfa", "patient": {"reference": P},
     "code": cc("Sulfonamide antibiotics"), "clinicalStatus": cc("active"), "criticality": "high",
     "reaction": [{"manifestation": [cc("Hives")], "severity": "moderate"}]},
]

bundle = {"resourceType": "Bundle", "type": "collection", "entry": [{"resource": r} for r in resources]}
out = Path(__file__).with_name("patient_bundle.json")
out.write_text(json.dumps(bundle, indent=1))
print(f"wrote {out} ({len(resources)} resources)")
