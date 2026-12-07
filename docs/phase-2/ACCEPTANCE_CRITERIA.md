# Phase 2 Acceptance Criteria

## AC-P2-MAPS-01

Given a configured maps provider,
when a guest requests a driving route to the base town,
then the system returns externally retrieved distance and estimated driving duration.

Covers:
- FR-P2-MAPS-01
- FR-P2-MAPS-02

## AC-P2-TRAVEL-01

Given a guest origin, a curated route, and available live providers,
when the guest asks how to travel to the wedding,
then the system:

- retrieves the curated recommendation,
- retrieves relevant live observations,
- compares meaningful alternatives,
- explains trade-offs,
- and does not initiate a purchase or reservation.

Covers:
- FR-P2-PLAN-01
- FR-P2-PLAN-02
- FR-P2-PLAN-03
- FR-P2-SAFE-01

## AC-P2-FLIGHT-01

Given a flight provider returns options,
when the workflow consumes them,
then normalized results retain provider/source and retrieval timestamp.

Covers:
- FR-P2-FLIGHT-01
- FR-P2-FLIGHT-02
- FR-P2-SOURCE-01
- FR-P2-SOURCE-02

## AC-P2-FLIGHT-02

Given the flight provider returns no result,
when the guest asks for flight availability or price,
then the system does not invent a schedule, availability status, or price.

Covers:
- FR-P2-FLIGHT-03
- FR-P2-TOOL-04

## AC-P2-WEATHER-01

Given weather data is available,
when a guest asks what to do locally,
then the system may adapt recommendations using that weather.

Covers:
- FR-P2-WEATHER-01
- FR-P2-WEATHER-02

## AC-P2-ACC-01

Given a supported source reports live room availability,
when a guest asks whether the property has rooms,
then the answer is based on that result and retains provenance internally.

Covers:
- FR-P2-ACC-01
- FR-P2-ACC-02

## AC-P2-ACC-02

Given a property listing exists but live availability is unavailable,
when the guest asks whether rooms are available,
then the system does not claim confirmed availability.

Note: with no live availability source configured for the wedding area, this is the expected
behaviour for every property. Availability is confirmed by Phase 3 calls.

Covers:
- FR-P2-ACC-03

## AC-P2-TOUR-01

Given a supported provider supplies current opening information,
when the guest asks whether an attraction is open,
then the response is based on the external result rather than model memory.

Covers:
- FR-P2-TOUR-01
- FR-P2-TOUR-02

## AC-P2-PROVIDER-01

Given an external provider times out,
when a workflow requests it,
then the application handles the error, does not fabricate data, and may fall back to curated information.

Covers:
- FR-P2-TOOL-04
- NFR-P2-04

## AC-P2-SOURCE-01

Given a live fact is used,
then its normalized representation contains source/provider, retrieval timestamp, and normalized value/result.

Covers:
- FR-P2-TOOL-03
- FR-P2-SOURCE-01
- FR-P2-SOURCE-02

## AC-P2-SCOPE-01

When Phase 2 is complete,
then no workflow can book accommodation, purchase transport, make payments, cancel reservations, call a business, or send binding external communications.

Covers:
- FR-P2-SAFE-01
- FR-P2-SAFE-02
