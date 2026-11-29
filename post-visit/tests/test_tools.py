import json
from pathlib import Path

import pytest

from app.fhir import MockFhirClient
from app.tools import TOOL_DEFINITIONS, PatientTools, ToolInputError

BUNDLE = Path(__file__).resolve().parent.parent / "sample_data" / "patient_bundle.json"


@pytest.fixture
def tools():
    return PatientTools(MockFhirClient(BUNDLE), "pat-001")


def run(tools, name, **args):
    return json.loads(tools.run(name, args))


def test_every_definition_has_a_handler(tools):
    for t in TOOL_DEFINITIONS:
        assert t["name"] in tools._handlers
        assert t["input_schema"]["additionalProperties"] is False


def test_visits_newest_first_and_only_own(tools):
    visits = run(tools, "list_visits")
    assert [v["encounter_id"] for v in visits] == ["enc-ed-0312", "enc-clinic-0205"]


def test_visit_details(tools):
    d = run(tools, "get_visit_details", encounter_id="enc-ed-0312")
    assert d["diagnoses"][0]["diagnosis"] == "Community-acquired pneumonia"
    assert {r["test"] for r in d["results"]} >= {"White blood cell count", "C-reactive protein"}
    assert len(d["medications_prescribed"]) == 2


def test_cannot_read_other_patients_visit(tools):
    with pytest.raises(ToolInputError, match="No visit"):
        tools.run("get_visit_details", {"encounter_id": "enc-other"})
    with pytest.raises(ToolInputError):
        tools.run("get_visit_notes", {"encounter_id": "../Encounter/enc-other"})


def test_lab_filter(tools):
    a1c = run(tools, "list_lab_results", name_contains="a1c")
    assert [o["value"] for o in a1c] == ["7.8 %", "7.2 %"]
    assert a1c[0]["flag"] == "High"


def test_active_meds(tools):
    meds = run(tools, "list_medications", active_only=True)
    assert {m["medication"] for m in meds} == {"Paracetamol 500 mg tablet", "Metformin 1000 mg tablet"}


def test_notes_decoded(tools):
    notes = run(tools, "get_visit_notes", encounter_id="enc-ed-0312")
    assert any("Return to the ED if" in n["text"] for n in notes)


def test_rejects_patient_id_argument(tools):
    with pytest.raises(ToolInputError, match="unexpected"):
        tools.run("list_visits", {"patient_id": "pat-002"})
