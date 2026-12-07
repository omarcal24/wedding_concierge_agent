# Data Model

This document defines the conceptual data model for the Wedding Concierge.

The SQLAlchemy implementation may differ slightly, but it must preserve the responsibilities, constraints, and source-of-truth rules defined here.

## Principles

1. Wedding facts are stored as structured data.
2. The LLM is never the source of truth for wedding facts.
3. Guest profile information is separate from raw conversation history.
4. Curated recommendations are separate from live observations introduced in Phase 2.
5. User-facing data should be editable without changing application code.
6. Unknown values must remain unknown rather than being guessed.

## Guest

Represents one Telegram user / wedding guest profile.

| Field | Type | Required | Notes |
|---|---|---:|---|
| id | UUID/integer | yes | Primary key |
| telegram_user_id | string/bigint | yes | Unique |
| name | string | no | |
| preferred_language | string | no | `es` or `en` |
| origin | string | no | City/country/free form |
| party_size | integer | no | Positive when present |
| arrival_date | date | no | |
| departure_date | date | no | |
| has_car | boolean | no | Null means unknown |
| accommodation_status | string | no | unknown/looking/booked |
| accommodation_name | string | no | Informational |
| rsvp_status | string | no | unknown/invited/confirmed/declined |
| created_at | datetime | yes | |
| updated_at | datetime | yes | |

**Source of truth:** guest-specific context and preferences.

## Venue

| Field | Type | Required |
|---|---|---:|
| id | UUID/integer | yes |
| name | string | yes |
| address | string | yes |
| town | string | yes |
| latitude | decimal | no |
| longitude | decimal | no |
| map_url | string | no |
| parking_notes | text | no |
| organizer_notes | text | no |
| created_at | datetime | yes |
| updated_at | datetime | yes |

**Source of truth:** confirmed venue details.

## Event

Represents Friday pre-wedding, Saturday wedding, or another organizer-defined event.

| Field | Type | Required |
|---|---|---:|
| id | UUID/integer | yes |
| code | string | yes |
| name | string | yes |
| event_type | string | yes |
| date | date | yes |
| start_time | time | no |
| end_time | time | no |
| venue_id | FK -> Venue | no |
| description | text | no |
| dress_guidance | text | no |
| organizer_notes | text | no |
| status | string | yes |
| created_at | datetime | yes |
| updated_at | datetime | yes |

Constraints:

- `code` is unique.
- Draft/unconfirmed schedules must not be returned as confirmed facts.

**Source of truth:** wedding dates and schedules.

## WeddingTransport

Represents organizer-managed wedding transport.

| Field | Type | Required |
|---|---|---:|
| id | UUID/integer | yes |
| event_id | FK -> Event | yes |
| transport_type | string | yes |
| direction | string | yes |
| pickup_name | string | yes |
| pickup_address | string | no |
| pickup_time | datetime | no |
| destination_name | string | yes |
| destination_address | string | no |
| notes | text | no |
| status | string | yes |
| created_at | datetime | yes |
| updated_at | datetime | yes |

**Source of truth:** organizer-managed wedding bus/transport information.

## CuratedRoute

Represents organizer-approved travel guidance.

| Field | Type | Required |
|---|---|---:|
| id | UUID/integer | yes |
| origin_label | string | yes |
| destination_label | string | yes |
| title | string | yes |
| transport_mode | string | yes |
| recommendation_rank | integer | yes |
| summary | text | yes |
| steps | JSON/text | no |
| tradeoffs | text | no |
| suitable_for | text | no |
| booking_links | JSON | no |
| last_reviewed_at | date/datetime | no |
| active | boolean | yes |
| created_at | datetime | yes |
| updated_at | datetime | yes |

**Source of truth:** Phase 1 curated travel recommendations.

Not a source of live prices, schedules, or availability.

## Accommodation

| Field | Type | Required |
|---|---|---:|
| id | UUID/integer | yes |
| name | string | yes |
| town | string | yes |
| address | string | no |
| phone | string | no |
| website_url | string | no |
| booking_url | string | no |
| approximate_distance_note | string | no |
| organizer_priority | integer | no |
| organizer_notes | text | no |
| last_verified_at | date/datetime | no |
| active | boolean | yes |
| created_at | datetime | yes |
| updated_at | datetime | yes |

**Source of truth:** curated accommodation options.

`last_verified_at` means listing/contact information was reviewed; it does not imply room availability.

## Attraction

Represents an attraction, town, restaurant, nature location, or activity.

| Field | Type | Required |
|---|---|---:|
| id | UUID/integer | yes |
| name | string | yes |
| category | string | yes |
| town | string | yes |
| description | text | yes |
| suitable_without_car | boolean | no |
| suggested_duration_minutes | integer | no |
| organizer_notes | text | no |
| website_url | string | no |
| last_reviewed_at | date/datetime | no |
| active | boolean | yes |
| created_at | datetime | yes |
| updated_at | datetime | yes |

**Source of truth:** curated Phase 1 local recommendations.

Not a source of live opening hours or operating status.

## FAQ

| Field | Type | Required |
|---|---|---:|
| id | UUID/integer | yes |
| category | string | yes |
| question | text | yes |
| answer_es | text | no |
| answer_en | text | no |
| status | string | yes |
| created_at | datetime | yes |
| updated_at | datetime | yes |

At least one answer language must exist.

**Source of truth:** organizer-approved general wedding answers.

## Conversation

Conversation-level metadata. It does not replace the structured guest profile.

| Field | Type | Required |
|---|---|---:|
| id | UUID/integer | yes |
| guest_id | FK -> Guest | yes |
| telegram_chat_id | string/bigint | yes |
| status | string | yes |
| started_at | datetime | yes |
| last_message_at | datetime | yes |
| created_at | datetime | yes |
| updated_at | datetime | yes |

A separate message table may be added if detailed message persistence is required.

## Escalation

| Field | Type | Required |
|---|---|---:|
| id | UUID/integer | yes |
| guest_id | FK -> Guest | yes |
| conversation_id | FK -> Conversation | no |
| request_text | text | yes |
| reason | string | yes |
| status | string | yes |
| resolution_notes | text | no |
| created_at | datetime | yes |
| resolved_at | datetime | no |

**Source of truth:** unresolved human-assistance requests.

## Relationships

```text
Guest
  |
  +----< Conversation
  |         |
  |         +----< Escalation
  |
  +----< Escalation

Venue
  |
  +----< Event
           |
           +----< WeddingTransport

CuratedRoute      independent curated reference data
Accommodation     independent curated reference data
Attraction        independent curated reference data
FAQ               independent curated reference data
```

## Phase 1 trust hierarchy

1. Confirmed `Event`, `Venue`, and `WeddingTransport`
2. Confirmed organizer-authored `FAQ`
3. Curated `CuratedRoute`, `Accommodation`, and `Attraction`
4. `Guest` profile for guest-specific context
5. LLM reasoning only for interpretation and wording

The LLM is never a factual source.

## Phase 2 extension rule

Live external observations must be stored separately from curated records and must retain:

- provider/source
- retrieved timestamp
- normalized result
- freshness information when relevant

Live results must never overwrite organizer-controlled wedding facts.

## Phase 3 extension rule

Phase 3 may add:

- `ExternalAction`
- `CallRequest`
- `CallAttempt`
- `CallResult`

Explicit guest confirmation must be persisted before an external action is executed.
