# Wedding Concierge — Coding Agent Instructions

## Product

This repository implements a Telegram-based AI concierge for a wedding.

The system assists guests with:

- Wedding logistics
- Travel planning
- Accommodation
- Tourism and local recommendations
- Guest-specific context
- Human escalation

Later phases introduce:

- Live travel and accommodation data
- Voice calls to accommodation providers

## Architecture principles

1. Keep the Telegram layer separate from domain logic.
2. The LLM must never be the source of truth for wedding facts.
3. Wedding schedules, addresses and transport details must come from structured data.
4. External facts that can change must come from tools/APIs.
5. All actions with external consequences require explicit confirmation.
6. Prefer deterministic code over LLM reasoning whenever possible.
7. Never invent availability, prices, schedules or reservations.
8. Unknown wedding-specific information should be escalated.

## Technology

- Python
- FastAPI
- PostgreSQL
- SQLAlchemy
- Pydantic
- Telegram Bot API
- Cloud Run
- LLM API through an abstraction layer

## Engineering standards

- Type hints required
- Pydantic schemas for API boundaries
- Unit tests for domain logic
- Integration tests for tools
- No API keys committed to git
- Environment variables for configuration
- Structured logging
- Async I/O for network operations

## Repository rules

Before implementing a feature:

1. Read `docs/PRODUCT.md`
2. Read `docs/ARCHITECTURE.md`
3. Read the relevant phase's `AGENT.md`
4. Read its `REQUIREMENTS.md`
5. Implement only the scoped task
6. Run tests
7. Update documentation if architecture changes