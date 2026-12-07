# Project structure

```text
.
├── AGENTS.md                 instructions for coding agents
├── backend/app/
│   ├── api/                  Telegram and voice webhooks
│   ├── calls/                phone-call workflow (disabled)
│   ├── content/              loads and validates the wedding folder
│   ├── core/                 settings and logging
│   ├── db/                   session, seed, access-list CLI
│   ├── domain/               reading messages and answering them
│   ├── integrations/         Telegram, language model, tracing
│   ├── providers/            live information adapters
│   └── tools/                tool schemas
├── weddings/example/         the fictional example wedding
├── docs/                     product, architecture and phase documents
├── infra/alembic/            database migrations
├── scripts/                  NLU evaluation, secret upload
└── tests/
```
