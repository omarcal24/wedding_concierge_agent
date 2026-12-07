# Safety and Guardrails

## Information hierarchy

Sources are trusted in the following order:

1. Wedding database
2. Organizer-entered information
3. External APIs
4. Curated recommendations
5. LLM reasoning

The LLM itself is never considered a factual source for the wedding, or for anything
that changes (prices, hours, timetables, availability, forecasts, entry requirements).

The one exception is **stable general knowledge** that is not about the wedding — the
language spoken, currency, plugs, tipping, customs, what a dish is, history, and which
everyday over-the-counter medicine to ask for at a local pharmacy (no diagnosis, no
doses; alarming symptoms → call 112) (`backend/app/domain/general.py`). The model must decline anything else, declined
questions are escalated as before, and every answer is labelled "Información general
(no de los novios)" so it is never mistaken for the couple's information. The bot does not
search the web.

## External actions

Actions are classified:

### Read-only

No confirmation required.

Examples:

- search route
- retrieve weather
- search accommodation

### Communication action

Explicit confirmation required.

Examples:

- call hotel
- contact supplier

### Transactional

Not supported.

Examples:

- purchase
- reservation
- payment
- cancellation

## Hallucination policy

If data is unavailable:

DO NOT infer a wedding-specific fact.

Return:

"I don't have confirmed information about that yet."

Then offer escalation.