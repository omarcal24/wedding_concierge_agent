# Adapting the concierge to your wedding

## 1. Create your folder

```bash
cp -R weddings/example weddings/ours
```

Then set `WEDDING_DIR=weddings/ours` in `.env`. Git ignores every folder under `weddings/`
except `example`, because yours will hold addresses and phone numbers. Keep your own copy
somewhere private.

| File | What it holds |
|---|---|
| `wedding.yaml` | Couple, assistant name, dates, languages, venue, base town, region, bus, RSVP opening, travel settings, key facts |
| `events.yaml` | Events with times, and wedding transport |
| `routes.yaml` | Your travel advice per origin city, and what to say for other cities |
| `accommodations.yaml` | Places to stay, with the recommendation order |
| `places.yaml` | Destinations to visit and attractions; the first destination is the base town |
| `faqs.yaml` | Extra questions and answers |
| `topics.yaml` | Fixed replies to commands and frequent questions, with their patterns |
| `nlu_cases.yaml` | Examples of how messages must be read |

The app checks all of it at start-up and names the file and field that is wrong.

## 2. Edit the content

**Placeholders.** Texts in the YAML files may use `{couple}`, `{assistant}`,
`{assistant_emoji}`, `{wedding_date}`, `{prewedding_date}`, `{venue_name}`,
`{venue_address}`, `{venue_town}`, `{base_town}`, `{base_town_short}`, `{region}`,
`{rsvp_opens}`, `{emergency_number}`, `{bus_pickup}` and `{bus_stops}`.

**Not everything is a placeholder.** Times, dress code, parking and similar details are
written directly into `topics.yaml`, `events.yaml` and `key_facts`. Read every file once
and replace all the example's text, not only `wedding.yaml`.

**Aliases matter.** List the ways guests write your venue, base town and region (without
accents, lowercase is fine). `base_town.not_to_confuse_with` tells the model about a
better-known place with a similar name.

**Topics.** A topic has an id, a description the model uses to choose it, a pattern the
rule reader uses, and an answer. Patterns are Python regular expressions over lowercase text
without accents. The first match wins, so put specific topics first. Quote them as YAML
block scalars (`>-`) to avoid escaping problems.

**Dates.** `travel.search_from` and `search_until` bound live searches, so guests cannot
use your paid quota for other trips. A date a guest writes without a year is read as the
wedding year, unless only the year before or after falls inside that window.

**Travel.** `gateway_cities` are where guests fly into. `return_cities` limits where a
return search may start; each needs to be in `backend/app/domain/airports.py`, and you can
add cities there. `rail_station` is your nearest Renfe station; remove it outside Spain.

**Do not write facts that change.** Leave airlines, timetables, prices and opening hours out
of curated texts unless you will keep them up to date. Live providers exist for those.

**Optional parts.** `bus`, `rail_station` and `pre_wedding` can be removed. If you remove
one, also remove the texts and topics that mention it.

## 3. Check it and load it

```bash
python -m backend.app.db.seed
```

```bash
python scripts/eval_nlu.py --rules
```

Rewrite `nlu_cases.yaml` for your own places. Cases marked `llm_only` are not expected to
pass the offline reader. With a model key, `python scripts/eval_nlu.py` also scores the
model; it makes one paid call per case.

The test suite is written against the example wedding and always uses it.

## 4. Minimal setup

A working bot needs four things:

1. A PostgreSQL database (`DATABASE_URL`), migrated and seeded.
2. A bot from [@BotFather](https://t.me/BotFather) (`TELEGRAM_BOT_TOKEN`).
3. A public HTTPS URL registered as the bot's webhook, with `TELEGRAM_WEBHOOK_SECRET`. See
   [DEPLOYMENT.md](DEPLOYMENT.md); for local testing, any HTTPS tunnel works.
4. Each guest allowed with `python -m backend.app.db.whitelist_cli add <id> --label "Name"`.
   Guests get their ID by sending `/id` to the bot.

Set `ORGANIZER_CONTACT_NAME` and `ORGANIZER_CONTACT_CHANNEL` so that urgent messages get a
person to contact.

## 5. Optional integrations

Everything below is off until configured. Variable names are in `.env.example`. Provider
terms, prices and quotas change: check them yourself.

| Integration | Turn on with | Adds | Limits |
|---|---|---|---|
| Language model (OpenAI) | `LLM_API_KEY` | Much better reading of free text, general questions, friendlier wording | Paid. Only OpenAI is implemented, behind `LLMClient`. Messages and some guest context are sent to it. |
| Driving times (OSRM) | `LIVE_TOOLS_ENABLED=true`, `MAPS_PROVIDER=osrm` | Distances and durations by car | Public demo server, no traffic data, no service guarantee. |
| Weather (Open-Meteo) | `WEATHER_PROVIDER=open_meteo` | Forecast near the date | Only a few days ahead. Check the licence terms for your use. |
| Flights (SerpApi) | `FLIGHTS_PROVIDER=serpapi`, `SERPAPI_API_KEY` | Google Flights results | Uses plan quota. Daily and per-guest caps; counters are in memory, per instance. |
| Flights (Duffel) | `FLIGHTS_PROVIDER=duffel`, `DUFFEL_ACCESS_TOKEN` | Flight offers, search only | Needs a live token: test-mode offers are fake and hidden. |
| Rail (Renfe) | `RAIL_PROVIDER=renfe_gtfs` | Timetabled trains to your station | **Spain only**, long-distance and high-speed feed. Timetables, not seats or prices. |
| Opening hours (Google Places) | `PLACES_PROVIDER=google`, `GOOGLE_PLACES_API_KEY` | Current hours of a named place | Paid beyond the free allowance. Set a quota in the console. |
| Tracing (Langfuse) | `LANGFUSE_ENABLED=true` and keys | Traces of conversations and model calls | Sends guest messages and replies to Langfuse. |
| Phone calls | `CALLS_ENABLED`, `VOICE_PROVIDER` | Asking accommodations about availability by phone | **Not usable as shipped**: no voice vendor adapter. Never enabled in production. Legal duties for automated calls and recording apply. |

`LIVE_TOOLS_ENABLED=true` is needed for every live provider.

## Languages

Replies are in Spanish or English, chosen from the message, with
`languages.default` in `wedding.yaml` as the fallback. Set `supported` to a single language
to always answer in it. Texts that exist as `es`/`en` pairs are shown in the guest's
language; event names and descriptions, routes, and accommodation notes are shown as you
wrote them. Adding a third language needs code changes. The bot's command names are Spanish.
