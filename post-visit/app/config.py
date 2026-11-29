"""Runtime settings, read from environment variables (see .env.example)."""

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    model: str = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
    ehr_mode: str = os.getenv("EHR_MODE", "mock")  # "mock" | "smart"
    mock_bundle: Path = Path(os.getenv("MOCK_BUNDLE", ROOT / "sample_data" / "patient_bundle.json"))
    mock_patient_id: str = os.getenv("MOCK_PATIENT_ID", "pat-001")

    fhir_base_url: str = os.getenv("FHIR_BASE_URL", "")
    smart_client_id: str = os.getenv("SMART_CLIENT_ID", "")
    smart_redirect_uri: str = os.getenv("SMART_REDIRECT_URI", "http://localhost:8000/callback")
    smart_scopes: str = os.getenv(
        "SMART_SCOPES",
        "launch/patient openid fhirUser patient/*.read",
    )

    emergency_number: str = os.getenv("EMERGENCY_NUMBER", "911")
    crisis_line: str = os.getenv("CRISIS_LINE", "988")
    audit_log: Path = Path(os.getenv("AUDIT_LOG", ROOT / "audit.log.jsonl"))
    max_tool_iterations: int = int(os.getenv("MAX_TOOL_ITERATIONS", "8"))


settings = Settings()
