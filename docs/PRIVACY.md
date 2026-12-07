# Privacy note

This describes what the code does. It is not legal advice. If you run it, you are
responsible for your guests' data: tell them what the bot stores and who processes it.

## Stored in your database

| Data | Content |
|---|---|
| Guest profile | Telegram user ID, display name, language, origin city, party size, travel, arrival and departure dates, return origin, car, accommodation status and name, RSVP, unconfirmed proposals |
| Conversation | Telegram chat ID and the last question (up to 300 characters) |
| Escalations | The text of a question the bot could not answer |
| Access list | Telegram user ID and the label you give it |
| Phone calls (disabled) | Confirmations, request details, results and transcripts |

Nothing is deleted automatically. A retention function for call transcripts exists
(`purge_expired_transcripts`) but **nothing schedules it**. There is no command to export or
delete one guest's data: use SQL, or drop the database after the wedding.

## Sent to outside services

| Service | When | What |
|---|---|---|
| Telegram | Always | All messages and replies |
| OpenAI | Model key set | The message, the previous question, guest context such as name, origin and dates; call transcripts if calls are used |
| Langfuse | Enabled | Messages, replies, user ID, chat ID, display name, model prompts |
| SerpApi / Duffel | Flight search | Cities, dates and passenger count |
| Open-Meteo | Weather and place lookup | Place names and coordinates |
| OSRM | Driving times | Coordinates |
| Google Places | Opening hours | Place and town names |
| Renfe | Rail | Nothing about guests: the public timetable is downloaded |
| Voice provider (none included) | Calls | The accommodation's phone number and the stay details, not the guest's identity |

## Things to know

- With Langfuse enabled, messages from people **not** on your access list are traced too,
  because tracing starts before the access check.
- Application logs include chat IDs, and may include a fragment (up to 300 characters) of an
  invalid model response. Check your host's log retention.
- The webhook only checks the sender when `TELEGRAM_WEBHOOK_SECRET` is set. Always set it.
- `/id` answers anyone, with their own Telegram ID only.
- Your wedding folder is built into the container image. Keep the image registry private.
