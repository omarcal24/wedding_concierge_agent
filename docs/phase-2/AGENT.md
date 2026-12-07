# Phase 2 Coding Agent

## Objective

Add live information sources without breaking the deterministic Phase 1
knowledge system.

Phase 1 remains the fallback and source of curated recommendations.

## New capabilities

The system may retrieve:

- flights
- train schedules
- bus schedules
- driving routes
- travel durations
- weather
- accommodation availability when exposed digitally
- opening hours
- current tourism information

## Critical rule

Live information must never overwrite curated wedding information.

For example:

Wedding bus departure time:
    → Wedding database

Guest's flight departure time:
    → External travel provider

Restaurant opening hours:
    → External provider

## Tool interface

External providers must be accessed through domain interfaces.

Example:

TravelSearchProvider
    search_flights(...)
    search_trains(...)
    search_buses(...)

MapsProvider
    get_route(...)
    get_drive_time(...)

WeatherProvider
    get_forecast(...)

AccommodationProvider
    search_availability(...)

Do not call vendor APIs directly from the orchestrator.

# Phase 2 Tasks

## P2-01 Tool infrastructure

Create common external-tool result schema:

- source
- fetched_at
- confidence
- raw_reference
- normalized_result

## P2-02 Maps

Implement:

- driving routes
- travel duration
- distance

## P2-03 Flight search

Implement flight search provider interface.

## P2-04 Rail / bus

Implement available public transport providers.

## P2-05 Live accommodation

Search availability where technically supported.

## P2-06 Weather

Provide forecast-based recommendations.

## P2-07 Tourism search

Retrieve current:

- opening hours
- attractions
- restaurant status

## P2-08 Travel planning workflow

Combine:

curated recommendation
+
live information
+
guest profile

into a personalized itinerary.

## P2-09 Source provenance

Responses involving external facts must retain source and timestamp.

## P2-10 Tests

Mock all external APIs.

Never depend on real providers during unit tests.