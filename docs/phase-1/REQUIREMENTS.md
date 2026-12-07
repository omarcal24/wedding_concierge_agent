# Phase 1 Requirements

Phase 1 is the **KNOW** phase.

## Telegram

### FR-P1-TG-01
The system shall receive guest text messages through Telegram.

### FR-P1-TG-02
The system shall associate each Telegram user with a persistent guest profile.

### FR-P1-TG-03
The system shall return concierge responses through Telegram.

## Guest Profile and Memory

### FR-P1-GUEST-01
The system shall persist a guest profile independently from raw conversation history.

### FR-P1-GUEST-02
The guest profile shall support at least:

- Telegram user ID
- Name when known
- Preferred language
- Origin
- Party size
- Arrival date
- Departure date
- Car access
- Accommodation status when known
- RSVP status when known

### FR-P1-GUEST-03
The system shall update guest profile fields only from explicit user or organizer information.

### FR-P1-GUEST-04
The system shall use relevant stored guest context in later responses.

### FR-P1-GUEST-05
Travel dates read from free text (Spanish or English, for example "3 de junio") shall be
read by deterministic code, shown back to the guest in a fixed format, and saved to the profile
only after the guest confirms them. Corrections shall replace the proposal and repeat the
confirmation until the guest confirms or discards it. A date whose meaning (arrival or
departure) is unclear shall be clarified before it can be saved. A question asked in the same
message shall be answered after confirmation.

The profile shall distinguish the day the guest leaves their own city for the base town, the
arrival there, and the return trip. The return trip may start from a city other than the base town
(for example Barcelona) and the guest may say they need no return trip ("solo ida"). A correction
that gives a date a new meaning shall replace the old meaning rather than keep both.

## Language

### FR-P1-LANG-01
The system shall support Spanish and English.

### FR-P1-LANG-02
The system shall normally respond in the language used by the guest.

## Wedding Information

### FR-P1-WEDDING-01
The system shall provide confirmed information about the Friday pre-wedding gathering.

### FR-P1-WEDDING-02
The system shall provide confirmed information about the Saturday wedding.

### FR-P1-WEDDING-03
The system shall provide confirmed venue information.

### FR-P1-WEDDING-04
The system shall provide confirmed organizer-managed bus and transportation information.

### FR-P1-WEDDING-05
Wedding-specific facts shall be retrieved from structured project data.

### FR-P1-WEDDING-06
The system shall not infer missing wedding schedules, addresses, or organizer decisions.

## Travel

### FR-P1-TRAVEL-01
The system shall provide curated travel recommendations from supported origins to the wedding's base town.

### FR-P1-TRAVEL-02
The system shall support multiple curated alternatives when available.

### FR-P1-TRAVEL-03
The system shall explain relevant trade-offs such as convenience, transfers, driving requirement, and suitability for groups.

### FR-P1-TRAVEL-04
The system shall not present curated guidance as live transport information.

### FR-P1-TRAVEL-05
The system shall not claim current transport prices, schedules, or availability.

## Accommodation

### FR-P1-ACC-01
The system shall provide curated accommodation options stored in project data.

### FR-P1-ACC-02
Accommodation records shall include structured contact/booking information when available.

### FR-P1-ACC-03
The system shall not claim live room availability.

## Local Exploration

### FR-P1-EXPLORE-01
The system shall provide curated recommendations for the base town and surrounding areas.

### FR-P1-EXPLORE-02
The system shall use relevant guest context such as car access, available dates, or party composition when useful.

### FR-P1-EXPLORE-03
The system shall not claim live opening hours, weather, or current operating status.

## Orchestration

### FR-P1-ORCH-01
The system shall route a guest request to the appropriate domain capability.

### FR-P1-ORCH-02
A single guest message may use more than one domain capability.

### FR-P1-ORCH-03
The orchestrator shall not access PostgreSQL directly.

### FR-P1-ORCH-04
The orchestrator shall not contain Telegram-specific implementation logic.

## Human Escalation

### FR-P1-ESC-01
The system shall offer human assistance when confirmed information is unavailable.

### FR-P1-ESC-02
The system shall persist an escalation record for requests requiring organizer follow-up.

### FR-P1-ESC-03
The system shall not fabricate an answer instead of escalating.

## Non-Functional Requirements

### NFR-P1-01
Domain services shall be independently unit-testable.

### NFR-P1-02
Secrets shall be provided through environment variables.

### NFR-P1-03
Unit tests shall not require live external services.

### NFR-P1-04
The application shall use structured logging.

### NFR-P1-05
The application shall expose a health endpoint suitable for Cloud Run.

### NFR-P1-06
Database schema changes shall be managed through migrations.

### NFR-P1-07
The application shall remain a modular monolith during Phase 1.
