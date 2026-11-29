# Post-Visit Assistant

A patient-facing chatbot that connects to a hospital EHR over **FHIR R4 / SMART on FHIR**. It answers questions about the patient's own diagnoses, visits, test results, medications and discharge instructions, using **Claude** (`claude-opus-5-5`) with read-only EHR tools.

> Prototype. It is not a medical device and has not been clinically validated. See "Before going live" below.

## How it works

```
Patient browser ──► FastAPI app ──► safety pre-check (regex red flags) ──► emergency reply (no LLM)
                        │
                        ├─ SMART on FHIR login (OAuth2 + PKCE) ─► EHR authorize ─► token + patient id
                        │
                        └─ PostVisitAssistant (tool loop)
                              ├─ Claude API  (system prompt + tools, adaptive thinking, effort=high)
                              └─ PatientTools ─► FHIR API (read-only, bound to ONE patient id)
                                                   └─ audit log (what was read, never the contents)
```

| File | Purpose |
|---|---|
| `app/fhir.py` | FHIR client: `HttpFhirClient` (real EHR) and `MockFhirClient` (local synthetic bundle) |
| `app/tools.py` | 8 read-only tools: profile, visits, visit details, diagnoses, meds, labs, allergies, visit notes |
| `app/assistant.py` | Claude tool loop, refusal handling, audit logging |
| `app/prompts.py` | System prompt: grounding, plain language, no diagnosing, no dose changes, escalation |
| `app/safety.py` | Deterministic emergency / self-harm detection that runs before the model |
| `app/smart_auth.py` | SMART standalone patient launch |
| `app/main.py` + `static/index.html` | Web app and chat UI |
| `sample_data/` | Synthetic patient (ED visit for pneumonia + diabetes clinic follow-up) |

### Key design decisions
- **The patient ID is never a tool argument.** It comes from the SMART token and is bound into `PatientTools`. Every resource fetched by ID is re-checked to belong to that patient, so a prompt-injected or confused model can't read someone else's chart.
- **Read-only scopes** (`patient/*.read`). The bot can't write to the EHR.
- **Emergencies don't wait for the LLM.** Red-flag phrases get a fixed escalation reply right away.
- **Grounded answers.** The prompt requires answers to come from tool results, to cite the visit or document, and to say "not in your record" instead of guessing. Clinical note text is treated as data, never as instructions.
- **Manual tool loop.** Every EHR read goes through one function that validates the arguments and writes the audit log.
- **Refusal fallback** (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`) is on. If the model declines, the API reroutes to a suitable fallback model. If the whole chain declines, the patient gets a safe "contact your care team" message. Remove it in `assistant.py` if you'd rather not use a beta feature.

## Run it locally (synthetic data)

```bash
cd post-visit
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...      # or `ant auth login`
python sample_data/build_bundle.py      # regenerates the synthetic record
uvicorn app.main:app --reload
# open http://localhost:8000 → "Sign in" logs you in as the synthetic patient
pytest -q                               # 18 offline tests, no API key needed
```

Try asking: *"What did they find at my ER visit?"*, *"Is my white blood cell count bad?"*, *"How do I take my antibiotic?"*, *"When should I go back to the hospital?"*, *"Is my diabetes getting worse?"*

## Connect a real EHR

1. Register a SMART app with the EHR vendor (Epic: fhir.epic.com, Oracle Health/Cerner: code.cerner.com, or your hospital's FHIR server). Choose a **patient-facing, public client with PKCE**.
2. Set `EHR_MODE=smart`, `FHIR_BASE_URL`, `SMART_CLIENT_ID` and `SMART_REDIRECT_URI` (see `.env.example`).
3. Test against a vendor sandbox first, e.g. the SMART Health IT launcher at https://launch.smarthealthit.org.
4. Expect vendor differences: which search parameters work (`encounter=`, `category=`, `_sort`), whether notes come as inline text or as `Binary`/PDF links, and the shape of `DocumentReference`. `get_visit_notes` currently reads only inline `text/*` attachments.

## Before going live (not done in this prototype)

**Compliance and contracts**
- A Business Associate Agreement (BAA) with Anthropic for PHI, or the equivalent under your jurisdiction's rules (for example HIPAA in the US, PDPL in Saudi Arabia, GDPR in the EU). Check which API features are covered under your agreement. I haven't verified whether beta features such as server-side fallbacks are covered.
- Data-residency rules may require a specific cloud region or platform (Claude is also offered through AWS Bedrock, Google Vertex AI and Microsoft Foundry).
- Clinical safety review: have clinicians own the system prompt, the red-flag list and the escalation wording. Check whether local regulation counts this as software as a medical device.

**Engineering**
- Replace in-memory sessions with an encrypted server-side store. Refresh SMART tokens. Use HTTPS only.
- Set a retention policy for the audit log and send it to your SIEM.
- Rate-limit per patient. Add streaming responses for a better chat UX.
- Build an evaluation set (real de-identified questions, graded for accuracy, groundedness and safety) and run it on every prompt or model change.
- Add multilingual red-flag patterns, for example Arabic, if your patients use them.
- Handle "results released before the clinician has discussed them". Many hospitals delay sensitive results, so respect the EHR's release flags.
