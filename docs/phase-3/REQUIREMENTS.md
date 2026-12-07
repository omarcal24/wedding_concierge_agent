# Phase 3 Requirements

Phase 3 is the **ACT** phase.

Its initial scope is limited to outbound accommodation-information calls.

## Action Scope

### FR-P3-ACT-01
The system shall support outbound calls to accommodation providers for information requests.

### FR-P3-ACT-02
The allowed call purpose shall be limited to accommodation availability and related informational questions unless future requirements explicitly expand scope.

### FR-P3-ACT-03
The system shall identify itself truthfully as an automated assistant or wedding concierge and shall not impersonate a guest or organizer.

## Required Information

### FR-P3-CONF-01
Before initiating a call, the system shall know:

- Accommodation identity
- Check-in date
- Check-out date
- Number of guests
- Number of rooms when relevant

### FR-P3-CONF-02
If required details are missing, the system shall request them before confirmation.

## Confirmation

### FR-P3-CONF-03
Before initiating a call, the system shall present a clear action summary.

### FR-P3-CONF-04
A call shall only be initiated after explicit guest confirmation.

### FR-P3-CONF-05
The system shall persist evidence of confirmation associated with the call request.

### FR-P3-CONF-06
Changing a material parameter after confirmation shall require new confirmation.

## Allowed Questions

### FR-P3-CALL-01
The voice agent may ask whether accommodation is available.

### FR-P3-CALL-02
The voice agent may ask about room types.

### FR-P3-CALL-03
The voice agent may ask about prices.

### FR-P3-CALL-04
The voice agent may ask about booking conditions.

### FR-P3-CALL-05
The voice agent may ask about cancellation conditions.

### FR-P3-CALL-06
The voice agent may ask how the guest can complete the reservation directly.

## Forbidden Actions

### FR-P3-SAFE-01
The system shall not make a reservation.

### FR-P3-SAFE-02
The system shall not accept an offer or contractual term on behalf of the guest.

### FR-P3-SAFE-03
The system shall not provide or collect payment-card details to complete a transaction.

### FR-P3-SAFE-04
The system shall not authorize or execute payment.

### FR-P3-SAFE-05
The system shall not cancel or modify an existing booking.

### FR-P3-SAFE-06
The system shall not claim that informational availability constitutes a confirmed reservation.

## Call Lifecycle

### FR-P3-LIFE-01
Each requested call shall have a persistent action/call record.

### FR-P3-LIFE-02
The lifecycle shall support at least:

- pending_confirmation
- confirmed
- queued
- in_progress
- completed
- failed
- cancelled

### FR-P3-LIFE-03
The system shall record call attempt status.

### FR-P3-LIFE-04
Failed, unanswered, or unclear calls shall not produce fabricated availability.

## Call Result

### FR-P3-RESULT-01
The system shall extract structured facts from a completed accommodation call.

### FR-P3-RESULT-02
Structured results may include availability, room type, price, booking conditions, cancellation conditions, booking instructions, notes, and uncertainty.

### FR-P3-RESULT-03
The system shall report the result to the requesting guest.

### FR-P3-RESULT-04
The response shall make clear that no reservation has been created.

### FR-P3-RESULT-05
Uncertain extraction shall remain uncertain.

## Privacy and Retention

### FR-P3-PRIV-01
Call data shall be limited to information necessary for the enquiry and operational audit.

### FR-P3-PRIV-02
Transcript/audio retention shall be configurable and documented.

### FR-P3-PRIV-03
One guest's call data shall not be exposed to another guest.

## Non-Functional Requirements

### NFR-P3-01
The voice provider shall be accessed through an abstraction layer.

### NFR-P3-02
The voice provider shall be mockable in automated tests.

### NFR-P3-03
Unit tests shall not place real phone calls.

### NFR-P3-04
External action execution shall be idempotent where technically possible.

### NFR-P3-05
Call and confirmation events shall be auditable.
