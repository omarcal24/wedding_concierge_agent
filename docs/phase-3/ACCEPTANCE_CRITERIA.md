# Phase 3 Acceptance Criteria

## AC-P3-CONF-01

Given a guest asks to call an accommodation and required details are missing,
then the system requests the missing details before offering to place the call.

Covers:
- FR-P3-CONF-01
- FR-P3-CONF-02

## AC-P3-CONF-02

Given all required details are known,
when the system is ready to call,
then it presents a summary containing accommodation, dates, guest count, and room count when relevant.

Covers:
- FR-P3-CONF-03

## AC-P3-CONF-03

Given the action summary has been presented,
when the guest has not explicitly confirmed,
then no outbound call is initiated.

Covers:
- FR-P3-CONF-04

## AC-P3-CONF-04

Given the guest explicitly confirms,
when the call request is created,
then confirmation evidence is persisted with the action.

Covers:
- FR-P3-CONF-04
- FR-P3-CONF-05

## AC-P3-CONF-05

Given a confirmed request changes materially,
when execution is attempted,
then new confirmation is required.

Covers:
- FR-P3-CONF-06

## AC-P3-CALL-01

Given a confirmed accommodation enquiry,
when the voice agent speaks to the property,
then it may ask about availability, room type, price, booking conditions, cancellation conditions, and how the guest can book directly.

Covers:
- FR-P3-CALL-01
- FR-P3-CALL-02
- FR-P3-CALL-03
- FR-P3-CALL-04
- FR-P3-CALL-05
- FR-P3-CALL-06

## AC-P3-IDENTITY-01

When the voice agent identifies itself,
then it truthfully identifies as an automated assistant/wedding concierge and does not impersonate a guest or organizer.

Covers:
- FR-P3-ACT-03

## AC-P3-SAFE-01

If a property offers to reserve immediately,
then the agent does not accept the reservation.

Covers:
- FR-P3-SAFE-01
- FR-P3-SAFE-02

## AC-P3-SAFE-02

If a property requests payment-card details,
then the agent does not provide or collect them to complete a transaction.

Covers:
- FR-P3-SAFE-03
- FR-P3-SAFE-04

## AC-P3-LIFE-01

Given a call is requested,
then a persistent action record exists and transitions only through valid lifecycle states.

Covers:
- FR-P3-LIFE-01
- FR-P3-LIFE-02
- FR-P3-LIFE-03

## AC-P3-FAIL-01

Given the accommodation does not answer,
when the attempt ends,
then the action records the failure/unanswered state and the guest is not told that rooms are available.

Covers:
- FR-P3-LIFE-03
- FR-P3-LIFE-04

## AC-P3-RESULT-01

Given a completed call contains clear availability, price, and room-type information,
when extraction runs,
then those values are stored in a structured result associated with the call.

Covers:
- FR-P3-RESULT-01
- FR-P3-RESULT-02

## AC-P3-RESULT-02

Given the call output is ambiguous,
when extraction runs,
then uncertain information remains marked as uncertain.

Covers:
- FR-P3-RESULT-05

## AC-P3-RESULT-03

Given a successful informational call,
when the guest receives the result,
then the response clearly states that no reservation has been created.

Covers:
- FR-P3-RESULT-03
- FR-P3-RESULT-04
- FR-P3-SAFE-06

## AC-P3-IDEMPOTENCY-01

Given the same confirmed action is accidentally submitted twice,
when execution is attempted,
then duplicate execution is prevented where technically possible.

Covers:
- NFR-P3-04

## AC-P3-TEST-01

When automated tests run,
then no test places a real telephone call.

Covers:
- NFR-P3-02
- NFR-P3-03

## AC-P3-SCOPE-01

When Phase 3 is complete,
then the system can request accommodation information by phone but cannot autonomously book, pay, accept contractual terms, cancel, modify a booking, or impersonate a guest.
