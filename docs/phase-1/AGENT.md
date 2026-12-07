# Phase 1 Coding Agent

## Objective

Implement the first usable version of the Wedding Concierge.

A guest must be able to contact the Telegram bot and obtain grounded answers
about:

- wedding information
- transportation
- accommodation
- local tourism

The system should retain basic guest context between messages.

## Allowed capabilities

The application MAY:

- read wedding information from PostgreSQL
- read curated travel routes
- read curated accommodation options
- maintain guest preferences
- use an LLM to classify and compose responses
- ask follow-up questions
- escalate to a human

The application MUST NOT:

- search live flights
- claim live hotel availability
- make reservations
- call businesses
- perform payments
- invent wedding facts

## Components to implement

### Telegram gateway

Responsibilities:

- receive webhook updates
- map Telegram user ID to guest
- send responses
- handle Telegram errors

### Conversation service

Responsibilities:

- load guest profile
- store conversation state
- invoke orchestrator
- save updated profile

### Orchestrator

Supported intents:

- wedding_info
- travel
- accommodation
- explore
- help
- unknown

### Wedding service

Reads deterministic wedding information.

### Travel service

Uses curated route data.

### Accommodation service

Uses curated accommodation records.

### Explorer service

Uses curated destination information.

### Human escalation

If confidence is low or requested information is unavailable:

return an escalation response and save an escalation record.