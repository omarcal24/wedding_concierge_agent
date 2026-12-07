# Wedding Concierge

A Telegram assistant that answers wedding guests' questions, built as a template you can
configure for your own wedding. It was built for a real wedding; everything that identified
it has been removed. The wedding in [`weddings/example/`](weddings/example) is **fictional**.

## The problem

Guests ask the couple the same things again and again, often late and from another country:
what time, where, how do I get there, where do I sleep, is there a bus, what do I wear. The
answers exist, scattered over an invitation, a few chats and the couple's heads.

A chatbot that makes answers up is worse than no chatbot. So the rule here is that **the
language model is never the source of truth**: wedding facts come from your files, changing
facts come from external services, and when neither has the answer the bot says so.

## A sample conversation

Real output from the example wedding with no API keys (the rule-based reader), shortened.

> **Guest:** Where is the wedding?
>
> **Lumo:** 📍 Masía La Cometa Azul
> 📌 Camino de Ejemplo s/n (dirección ficticia), Vilabertran
> 🅿️ Guest parking is available.
> It is a few minutes by car from Figueres.
> 🚌 The wedding bus leaves from la Rambla de Figueres.

> **Guest:** I arrive on 9 June
>
> **Lumo:** Here is what I understood:
> • Arrival in Figueres: Friday, June 9, 2028 (2028-06-09)
> Is this correct? Reply "yes" to save it, "no" to discard it, or tell me what to fix.

> **Guest:** Is there a dress code?
>
> **Lumo:** 👗 Summer cocktail. Avoid thin heels: part of the party is on grass.

> **Guest:** Will there be fireworks?
>
> **Lumo:** I don't have confirmed information about that yet. If it's urgent, type "urgent"
> and I'll tell you who to contact.

## What it does

- Event details, venue, bus, dress code and other fixed answers, in Spanish and English
- Curated travel routes, accommodation and local recommendations
- Remembers a guest's origin and travel dates, after the guest confirms them
- Optional live information: flights, rail, driving times, weather, opening hours
- Access limited to the guests you allow
- An experimental, disabled flow for phoning accommodations (no voice provider included)

It never books, pays or reserves anything.

## Architecture

```mermaid
flowchart TD
    G[Guest on Telegram] --> W[FastAPI webhook]
    W --> C[Conversation service<br/>access list, profile, confirmations]
    C --> U[Query understanding<br/>LLM picks from closed lists, rules as fallback]
    U --> O[Orchestrator]
    O --> S[Domain services<br/>wedding, travel, accommodation, explore]
    O --> L[Live information<br/>optional read-only providers]
    S --> D[(PostgreSQL)]
    F[weddings/your-wedding/*.yaml] -- validated at start-up --> S
    F -- seed --> D
    L --> E[Flights, rail, maps,<br/>weather, places]
    O --> R[Reply composer<br/>optional LLM wording, checked against the facts]
    R --> G
```

More detail in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick start

You need Python 3.12+ and Docker. No API keys are needed to try it.

```bash
cp .env.example .env
```

```bash
docker compose up -d --wait db
```

```bash
python3.12 -m venv .venv && source .venv/bin/activate
```

```bash
pip install -e ".[dev]"
```

```bash
alembic upgrade head
```

```bash
python -m backend.app.db.seed
```

```bash
python -m backend.app.db.whitelist_cli add 1 --label "Local test"
```

```bash
uvicorn backend.app.main:app
```

In a second terminal, send a message the way Telegram would. With no bot token nothing is
sent anywhere, and the reply comes back in the response:

```bash
curl -s localhost:8000/telegram/webhook -H 'Content-Type: application/json' \
  -d '{"update_id":1,"message":{"message_id":1,"date":0,"chat":{"id":1,"type":"private"},"from":{"id":1,"is_bot":false,"first_name":"Alex"},"text":"Where is the wedding?"}}'
```

To connect a real bot, add a language model or turn on live information, see
[docs/ADAPT.md](docs/ADAPT.md).

## Make it yours

Copy `weddings/example/` to `weddings/<name>/`, edit the YAML files, and set `WEDDING_DIR`.
Invalid content stops the app at start-up with the file and field named. Git ignores every
wedding folder except the example, so your details are not committed by accident.

## Limits

- **Spanish and English only.** Reading rules, fixed replies and date parsing cover those two.
- **Rail guidance is Spain only**, from Renfe's published timetable.
- **Built around Spain** in other places too: curated event and route texts are written in
  one language, and the default search currency and calling hours assume it.
- Without a language model key the bot understands much less free-form text.
- Escalations are recorded in the database, but nobody is notified.

## Documentation

| Document | Content |
|---|---|
| [ADAPT.md](docs/ADAPT.md) | Configure your wedding, minimal setup, optional integrations |
| [PRIVACY.md](docs/PRIVACY.md) | What guest data is stored and what leaves your server |
| [LESSONS.md](docs/LESSONS.md) | Design decisions and what the code learned the hard way |
| [DEPLOYMENT.md](docs/DEPLOYMENT.md) | Cloud Run with a managed PostgreSQL |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md), [DATA_MODEL.md](docs/DATA_MODEL.md) | Internals |
| [SAFETY_AND_GUARDRAILS.md](docs/SAFETY_AND_GUARDRAILS.md) | What the bot must never do |

## Development

```bash
pytest
```

```bash
ruff check . && ruff format --check .
```

Tests use an in-memory SQLite database, the example wedding and fake providers.

## License

[MIT](LICENSE).
