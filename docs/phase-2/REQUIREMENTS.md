# Phase 2 Requirements

Phase 2 is the **OBSERVE** phase.

It extends Phase 1 with read-only live external information.

## External Provider Architecture

### FR-P2-TOOL-01
The system shall access external data through provider abstractions.

### FR-P2-TOOL-02
The orchestrator shall not call vendor-specific APIs directly.

### FR-P2-TOOL-03
External results shall retain provider/source metadata and retrieval timestamps.

### FR-P2-TOOL-04
Provider failure shall not cause fabricated results.

## Maps and Driving

### FR-P2-MAPS-01
The system shall support retrieval of current driving routes through a configured provider.

### FR-P2-MAPS-02
The system shall support retrieval of current estimated driving duration and distance.

### FR-P2-MAPS-03
The system shall use relevant guest car-access information when comparing routes or local exploration options.

## Flights

### FR-P2-FLIGHT-01
The system shall support live flight search through a provider abstraction when configured.

### FR-P2-FLIGHT-02
Normalized flight options shall preserve relevant values supplied by the provider, including route, dates/times, stops, and price when available.

### FR-P2-FLIGHT-03
The system shall not invent flight schedules, availability, or prices.

## Rail and Intercity Bus

### FR-P2-RAIL-01
The system shall support live rail search where a supported source exists.

### FR-P2-BUS-01
The system shall support live intercity bus search where a supported source exists.

### FR-P2-PTRANS-01
Live public transport results shall be distinguishable from curated travel guidance.

## Weather

### FR-P2-WEATHER-01
The system shall support weather retrieval for relevant locations and dates where forecast data is available.

### FR-P2-WEATHER-02
Weather may be used to adapt travel or local exploration recommendations.

## Accommodation Availability

### FR-P2-ACC-01
The system shall support digital accommodation availability checks where a reliable supported source exists.

### FR-P2-ACC-02
Availability observations shall retain source and retrieval time.

### FR-P2-ACC-03
A property listing shall not be treated as confirmed room availability.

### FR-P2-ACC-04
The system shall not complete an accommodation booking.

## Tourism and Local Information

### FR-P2-TOUR-01
The system shall support retrieval of current tourism/place information where a supported source exists.

### FR-P2-TOUR-02
The system shall support current opening-hour or operating-status information where available.

### FR-P2-TOUR-03
The system shall distinguish curated organizer recommendations from externally retrieved facts.

## Travel Planning

### FR-P2-PLAN-01
The system shall combine curated travel guidance with live external information when both are relevant.

### FR-P2-PLAN-02
The system shall compare alternatives using relevant factors such as duration, transfers, driving requirement, party size, car access, arrival constraints, and verified cost.

### FR-P2-PLAN-03
The system shall explain meaningful trade-offs instead of returning only an unranked list.

### FR-P2-PLAN-04
Recommendations shall not be presented as guarantees.

## Provenance

### FR-P2-SOURCE-01
Live facts used by the application shall retain source metadata internally.

### FR-P2-SOURCE-02
The application shall retain the time at which live information was fetched.

### FR-P2-SOURCE-03
The response layer shall be able to identify information as live/currently retrieved when appropriate.

## Safety and Scope

### FR-P2-SAFE-01
External integrations shall remain read-only.

### FR-P2-SAFE-02
The system shall not purchase, reserve, cancel, call, pay, or send binding external communications.

## Non-Functional Requirements

### NFR-P2-01
External provider clients shall be replaceable and mockable.

### NFR-P2-02
Unit tests shall not depend on live provider availability.

### NFR-P2-03
Vendor-specific result formats shall be normalized before reaching planning/domain logic.

### NFR-P2-04
Timeouts and provider errors shall be handled gracefully.
