# Phase 3 Tasks

## P3-01 — External Action Model

Implements:
- FR-P3-LIFE-01
- FR-P3-LIFE-02
- FR-P3-CONF-05
- NFR-P3-05

- Add persistent call/action entities.
- Add lifecycle state.
- Link action to guest and accommodation.
- Store requested parameters.
- Store confirmation metadata.

## P3-02 — Confirmation Workflow

Implements:
- FR-P3-CONF-01
- FR-P3-CONF-02
- FR-P3-CONF-03
- FR-P3-CONF-04
- FR-P3-CONF-06

- Validate required parameters.
- Ask for missing parameters.
- Generate action summary.
- Require explicit confirmation.
- Require re-confirmation after material changes.

## P3-03 — Voice Provider Abstraction

Implements:
- FR-P3-ACT-01
- NFR-P3-01
- NFR-P3-02
- NFR-P3-03

- Define `VoiceCallProvider`.
- Implement selected adapter.
- Support outbound call initiation.
- Normalize call state/events.
- Make provider mockable.

## P3-04 — Accommodation Call Policy

Implements:
- FR-P3-ACT-02
- FR-P3-ACT-03
- FR-P3-CALL-01
- FR-P3-CALL-02
- FR-P3-CALL-03
- FR-P3-CALL-04
- FR-P3-CALL-05
- FR-P3-CALL-06
- FR-P3-SAFE-01
- FR-P3-SAFE-02
- FR-P3-SAFE-03
- FR-P3-SAFE-04
- FR-P3-SAFE-05

- Define allowed purpose/questions.
- Define truthful identification.
- Prevent transactional actions.
- Prevent reservation acceptance.
- Prevent payment handling.
- Prevent cancellation/modification.

## P3-05 — Call Lifecycle Service

Implements:
- FR-P3-LIFE-02
- FR-P3-LIFE-03
- FR-P3-LIFE-04
- NFR-P3-04

- Manage lifecycle transitions.
- Prevent duplicate execution.
- Record call attempts.
- Handle unanswered/failed calls.
- Prevent false results after failure.

## P3-06 — Result Extraction

Implements:
- FR-P3-RESULT-01
- FR-P3-RESULT-02
- FR-P3-RESULT-05

- Extract structured facts.
- Preserve uncertainty.
- Separate raw call data from normalized result.

## P3-07 — Guest Result Delivery

Implements:
- FR-P3-RESULT-03
- FR-P3-RESULT-04
- FR-P3-SAFE-06

- Generate guest summary.
- State clearly that no reservation was created.
- Provide direct booking/contact next steps when available.

## P3-08 — Privacy and Retention

Implements:
- FR-P3-PRIV-01
- FR-P3-PRIV-02
- FR-P3-PRIV-03

- Define configurable transcript/audio retention.
- Prevent cross-guest data access.
- Minimize stored call data.
- Document retention decisions.

## P3-09 — Auditability

Implements:
- FR-P3-CONF-05
- FR-P3-LIFE-01
- NFR-P3-05

- Record confirmation.
- Record action creation.
- Record lifecycle transitions.
- Record call attempts/results.

## P3-10 — Phase 3 Test Suite

Implements:
- NFR-P3-02
- NFR-P3-03
- NFR-P3-04
- all Phase 3 safety requirements

- Test missing-information workflow.
- Test explicit confirmation.
- Test re-confirmation after parameter change.
- Test successful mocked call.
- Test failed/unanswered calls.
- Test duplicate execution prevention.
- Test forbidden transactional behavior.
- Test uncertain result extraction.
- Verify no automated test places a real call.

## Stage A implementation notes

Built and tested with a scripted fake voice provider; **no real call can be placed**. Calls
were never enabled in production.

- P3-01, 02, 04, 05, 06, 07, 08, 09 and 10 are implemented (`backend/app/calls/`).
- P3-03: `VoiceCallProvider` exists with an unconfigured (fail-closed) default. The vendor
  adapter is stage B; a test asserts no telephony vendor is wired into the app.
- Guardrails beyond the requirements: calls only 09:00–20:00 in the wedding's time zone, at most 2 calls per
  guest per day (`CALLS_PER_GUEST_PER_DAY`), at most one call per property and dates per 24 h
  (`CALLS_COOLDOWN_HOURS`), stays of at most 14 nights, dates inside the wedding window.

### Privacy and retention decisions (P3-08)

- **No audio is stored.** Only the text transcript, and only what is needed to audit the call.
- **Transcripts expire** `CALLS_TRANSCRIPT_RETENTION_DAYS` days after the call (default 30;
  0 keeps none). The structured result stays; `purge_expired_transcripts` deletes the text, but
  nothing schedules it yet: do that before enabling calls.
- **The guest's identity is not sent to the voice provider or the property.** The call script
  carries the property, the dates and the party size, never a name or contact.
- **A guest only reaches their own calls** (`get_for_guest`); results are never shared.
- The voice agent says it is an automated assistant at the start of every call, as the EU AI
  Act's transparency rules and FR-P3-ACT-03 require. Whether informational calls to businesses
  need further consent or notice in Spain has not been confirmed: get legal advice before
  enabling calls for real guests.
