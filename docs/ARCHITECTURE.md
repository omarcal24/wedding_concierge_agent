Telegram
    ↓
API / webhook
    ↓
Conversation service
    ↓
Query understanding  (LLM reads → validated GuestQuery; rules as fallback)
    ↓
Orchestrator         (deterministic: GuestQuery → handler)
    ↓
┌──────────────┬──────────────┬───────────────┐
Wedding Info   Travel         Accommodation
                                      │
                               Local Explorer
    ↓
Tools / DB / external APIs

## Agent philosophy

The system uses a single primary conversational orchestrator.

"Travel Agent", "Accommodation Agent" and "Explorer Agent" are domain
capabilities, not necessarily independent autonomous LLM processes.

Do not implement multi-agent agent-to-agent conversations unless there is
a demonstrated need.

## Query understanding

Reading a message is separate from answering it.

```
message + previous turn (conversations.last_query)
    ├─ slash command / explicit request for a human → rules (never left to the model)
    ├─ LLM (understanding.py): JSON with intents, topic_id, destination, aspect, preference
    │     every value is checked against closed lists (intent labels, topic ids,
    │     active destination slugs, "region"); unknown values are dropped
    └─ on no key, timeout (NLU_TIMEOUT_SECONDS) or unusable output → rules (intents.py)
    ↓
GuestQuery → Orchestrator → deterministic handlers → (composer for travel/wedding text)
```

- The model only classifies and extracts. It never writes an answer, so a misreading can
  pick the wrong curated sheet but cannot invent a fact.
- Place names are entities (`GuestQuery.destination`), not intents: "¿cómo llego a Figueres?"
  is travel. Rule matching uses whole words ("ahora" is not "hora").
- Follow-ups ("¿y en Girona?") are read with the previous question's reading, stored as
  JSON in `conversations.last_query`.

### Fixing a misread message

Do not add a keyword. Add the message and its expected reading to the wedding's `nlu_cases.yaml`
(mark `llm_only: true` if the offline rules are not expected to get it), then:

- `pytest tests/test_nlu_eval.py` — the rule reader on every non-`llm_only` case (CI);
- `python scripts/eval_nlu.py` — the LLM reader on every case, with accuracy and failures.

Fix it in the prompt, the closed lists or the data, and keep the case as a regression test.
Disagreements between the LLM and the rules are logged as `nlu_rules_disagree`.

## Phase 2 — live provider layer

```
ConversationService.handle_telegram_text_live
    ├─ curated reply (Phase 1, unchanged, LLM-composed)
    └─ LiveInfoService.enrich  → appended verbatim, never passed through the LLM
            ↓
        ProviderRegistry (backend/app/providers)
            ↓  MapsProvider / TravelSearchProvider / WeatherProvider /
            ↓  AccommodationProvider / PlacesProvider   (read-only Protocols)
        adapters (osrm, open-meteo) → normalized models → ToolResult envelope
```

- Every provider call goes through `call_provider`: timeouts and vendor errors become
  `ToolResult` errors carrying no data, and the curated answer stands.
- `ToolResult` keeps `source`, `fetched_at` and `from_cache`; the live section prints both.
- Disabled by default (`LIVE_TOOLS_ENABLED=false`). `MAPS_PROVIDER=osrm` and
  `WEATHER_PROVIDER=open_meteo` enable the shipped adapters. Flights, rail, bus,
  accommodation availability and places default to `unconfigured` providers that fail
  closed; no vendor is selected for them yet.
- Interfaces expose only `get_*` / `search_*` methods (enforced by a test).

## Phase 3 — outbound information calls

```
Guest message
    ↓
ConversationService → CallFlow            (backend/app/calls/confirmation.py)
    │   gathers details → summary → explicit "yes" → CallRequest: confirmed
    ↓
reply sent to the guest, then schedule_dispatch(call_id)
    ↓
CallService.dispatch                       (backend/app/calls/service.py)
    │   atomic confirmed → queued claim, limits, hours, script from policy.py
    ↓
VoiceCallProvider.start_call               (abstraction; no vendor adapter in stage A)
    ↓
POST /voice/webhook (shared secret) → provider.parse_event → CallService.handle_event
    ↓
transcript → extractor → validate_extraction → CallResult → message to the guest
```

- **Lifecycle:** `pending_confirmation → confirmed → queued → in_progress → completed | failed`,
  with `cancelled` reachable before the call is dialled. Only moves listed in
  `calls/states.py` are possible, and each one writes a `CallEvent` (append-only audit trail).
- **Nothing is dialled without a yes.** The confirmation stores the guest's own words, the
  summary they agreed to and a snapshot of the parameters. If any material parameter differs
  at dispatch, the call is not placed; changing one after confirming returns to
  `pending_confirmation`.
- **No duplicates:** dispatch claims the request with an atomic `confirmed → queued` update, so
  a request submitted twice is dialled once.
- **Policy is instructions plus a check.** `policy.py` tells the voice agent to identify as an
  automated assistant and only ask the six permitted things; `scan_agent_turns` then flags a
  transcript in which the agent accepted a booking, gave payment details, cancelled something
  or claimed to be a person.
- **Extraction cannot invent.** A fact is "stated" only if the quote offered as evidence really
  appears in what the property said and the property did not hedge; prices must have been
  spoken. Everything else stays "uncertain" or "unknown".
- **Fails closed:** with no provider configured, `calls_enabled` off, outside 09:00–20:00
  in the wedding's time zone, over the per-guest or per-property limits, or for a property without a phone,
  no call is made and the guest is given the contact details instead.


## General-knowledge questions

When the query reader returns `general` ("¿qué idioma se habla en Figueres?", "¿qué es el
xuixo?", "¿hay cajeros en Figueres?"), `GeneralKnowledgeService` asks the model to answer from
its own knowledge in 1–4 sentences — for practical questions, what is usual in a small
town in the wedding's country plus a tip (check a map app), never that a specific business exists — or
reply `NO_ANSWER` for anything about the wedding, anything that changes, or visas and
entry requirements. Everyday over-the-counter medicines are allowed: which active
ingredient to ask for at a local pharmacy (Tylenol/Panadol → paracetamol, Advil →
ibuprofeno), with no diagnosis and no doses (the leaflet or the pharmacist decides), and a
pointer to a doctor for anything serious; alarming symptoms get the wedding's emergency number, never a
decline. Wider medical questions are declined. A declined (or empty, or overlong) answer falls through to
the usual "no tengo información confirmada" reply and an escalation. Answers are labelled
as general information and are not composed again. There is no web search: changing facts
come from the live tools.

## Frequent guest questions

The wedding's `topics.yaml` holds the couple's confirmed answers to frequent questions. The
query understanding may pick a topic id from this list (the rules use each topic's pattern);
any other id is discarded and the question stays unanswered (and escalated). The model never
writes these answers, and they are sent without LLM composition.

Escalations are only stored in the `escalations` table; nobody is notified, so replies must
not promise a follow-up. For urgent matters and requests for a person the bot gives the contact
in `ORGANIZER_CONTACT_NAME` / `ORGANIZER_CONTACT_CHANNEL` (set on the server, never in git).

## Wedding content

Everything about a particular wedding lives in one folder, chosen by `WEDDING_DIR`.
`backend/app/content/` reads and validates it with Pydantic when the app starts; invalid
content stops the start-up with the file and field named. Code, prompts and intent keywords
take names, places and dates from it, and `backend/app/db/seed.py` copies the curated parts
into the database. See [ADAPT.md](ADAPT.md).

Migrations 0006 and 0009 are empty on purpose: they once changed wedding data, which now
comes from the seed. They remain so that the revision chain is unbroken.
