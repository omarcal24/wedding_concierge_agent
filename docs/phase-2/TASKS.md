# Phase 2 Tasks

## P2-01 — External Tool Infrastructure

Implements:
- FR-P2-TOOL-01
- FR-P2-TOOL-02
- FR-P2-TOOL-03
- FR-P2-TOOL-04
- NFR-P2-03
- NFR-P2-04

- Define provider interfaces.
- Define normalized result schemas.
- Add source metadata and retrieval timestamps.
- Add timeout/failure handling.
- Keep vendor implementations outside orchestrator logic.

## P2-02 — Maps Provider

Implements:
- FR-P2-MAPS-01
- FR-P2-MAPS-02
- FR-P2-MAPS-03

- Define `MapsProvider`.
- Normalize route results.
- Return driving duration and distance.
- Use guest car access in planning.

## P2-03 — Flight Search Provider

Implements:
- FR-P2-FLIGHT-01
- FR-P2-FLIGHT-02
- FR-P2-FLIGHT-03

- Define `FlightSearchProvider`.
- Implement selected adapter.
- Normalize flight results.
- Preserve provenance.
- Handle empty results safely.

Implementation notes:
- Flights use SerpApi's Google Flights engine (`FLIGHTS_PROVIDER=serpapi`, `SERPAPI_API_KEY`).
  Duffel was tried first: its test mode returns generated flights, and a live token needs
  account activation. The Duffel adapter stays available (`FLIGHTS_PROVIDER=duffel`).
- Search is one-way per direction, read-only, and limited to the `google_flights` and
  `google_flights_autocomplete` engines. Airport codes come from a built-in table of common
  cities; an unlisted city is looked up once and remembered.
- Each search uses plan quota (free plan: 250 a month). Results are cached for six hours and
  searches are capped per day (`SERPAPI_DAILY_CALL_LIMIT`, default 10).
- The key travels in the request URL, so HTTP client logging is held at WARNING.
- Guardrail: paid live searches are limited in code (`domain/travel_window.py`) to the
  wedding's travel window (`travel.search_from` to `search_until` in `wedding.yaml`), so the bot cannot be used as a
  personal flight search. A date outside it is not searched and the guest is told so, both in
  the confirmation and in the answer. Outbound searches only go to the wedding's gateway
  cities; return searches may only start from the listed `return_cities`. The
  providers refuse before using any quota.

## P2-04 — Rail and Intercity Bus Providers

Implements:
- FR-P2-RAIL-01
- FR-P2-BUS-01
- FR-P2-PTRANS-01

- Define rail provider interface.
- Define intercity bus provider interface.
- Implement supported adapters.
- Normalize schedule/route results.

Implementation notes:
- Rail uses `RailGuidanceProvider` backed by Renfe's published GTFS (`RAIL_PROVIDER=renfe_gtfs`).
  It returns indicative service only (direct trips per day, duration range, time of day), never
  specific departures, and tells the guest to check renfe.com.
- The feed is refreshed on a schedule with its ETag. If the guest's date is beyond the feed, the
  answer says timetables are not published yet and is based on the last covered week.
- The nearest station is set with `travel.rail_station`; without one, rail guidance is off.
- Intercity bus has no supported self-serve source, so it stays curated guidance for now.

## P2-05 — Weather Provider

Implements:
- FR-P2-WEATHER-01
- FR-P2-WEATHER-02

- Define weather provider abstraction.
- Retrieve supported forecasts.
- Feed relevant observations into recommendations.

## P2-06 — Accommodation Availability Provider

Implements:
- FR-P2-ACC-01
- FR-P2-ACC-02
- FR-P2-ACC-03
- FR-P2-ACC-04

- Define accommodation availability interface.
- Implement supported adapter(s).
- Normalize availability observations.
- Keep booking unavailable.

Decision (scope):
- No live availability source is configured. Small guesthouses and rural stays, common
  around wedding venues, are often not exposed by any self-serve availability API, and the one
  workable self-serve source (Google Hotels via a scraping API) only covers hotels Google lists.
- Accommodation therefore stays a curated list (Phase 1). The bot must say availability is
  unconfirmed (FR-P2-ACC-03) and must never imply rooms are free.
- `AccommodationProvider` stays in place and fails closed (`unconfigured`), so a real source can
  be added later without changing workflows.
- Confirming availability is handled by Phase 3: a guest-confirmed outbound call to the property.
- Accommodation guidance centres on the base town.

## P2-07 — Tourism / Places Provider

Implements:
- FR-P2-TOUR-01
- FR-P2-TOUR-02
- FR-P2-TOUR-03

- Define current-place provider abstraction.
- Retrieve opening/operating information when available.
- Combine live facts with curated recommendations.

## P2-08 — Travel Planning Workflow

Implements:
- FR-P2-PLAN-01
- FR-P2-PLAN-02
- FR-P2-PLAN-03
- FR-P2-PLAN-04

- Start from curated route when one exists.
- Retrieve relevant live information.
- Compare alternatives.
- Explain trade-offs.
- Use guest constraints.
- Avoid guarantee language.

## P2-09 — Provenance and Freshness

Implements:
- FR-P2-SOURCE-01
- FR-P2-SOURCE-02
- FR-P2-SOURCE-03

- Store provider metadata.
- Store retrieval timestamp.
- Make provenance available to response composition.
- Make stale cached data identifiable.

## P2-10 — Phase 2 Test Suite

Implements:
- NFR-P2-01
- NFR-P2-02
- NFR-P2-04
- FR-P2-SAFE-01
- FR-P2-SAFE-02

- Mock all external providers.
- Test success, timeout, failure, and empty-result paths.
- Test fallback to curated information.
- Verify no external write action exists.
