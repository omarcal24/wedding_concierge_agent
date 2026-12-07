# Phase 3 Coding Agent

## Objective

Allow the concierge to call accommodation providers to ask about
availability.

This phase introduces actions involving real humans outside the application.

## Permitted action

The system may call accommodation providers to REQUEST INFORMATION.

Examples:

- room availability
- room types
- prices
- booking conditions
- cancellation conditions

## Forbidden autonomous actions

The agent MUST NOT:

- make a booking
- provide payment details
- accept financial terms
- cancel an existing booking
- modify a reservation
- impersonate the guest
- agree to contractual commitments

## Confirmation requirement

Before initiating a call, the guest must explicitly confirm:

- accommodation
- dates
- party size
- number of rooms

Example:

"Do you want me to call Hotel X and ask about availability for
2 adults from 9 to 11 June?"

Only an explicit affirmative response permits execution.

Guest
 ↓
request availability
 ↓
Agent gathers missing details
 ↓
Agent shows action summary
 ↓
Guest confirms
 ↓
Call job created
 ↓
Voice provider
 ↓
Hotel conversation
 ↓
Transcript
 ↓
Structured extraction
 ↓
Validation
 ↓
Guest receives result