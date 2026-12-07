# Design decisions and lessons

Each point can be traced to code, tests or documents in this repository. There are no usage
numbers here, because none are recorded in the project.

## The model reads; it does not know

- **Closed lists.** The model classifies a message into known intents, topic ids and
  destination slugs, and the answer is validated. It cannot introduce a new fact by choosing
  (`domain/understanding.py`).
- **Fixed replies for fixed questions.** Frequent questions are answered from
  `topics.yaml`, word for word.
- **Rules as a fallback.** A rule reader answers when there is no key, or the model is slow
  or fails. Rules match whole words, because matching fragments picks the wrong answer.
- **Check what the model writes.** When the model rewords an answer, numbers, airlines and
  claims about flights or dress code that are not in the source data cause the verified
  text to be sent instead (`domain/grounding.py`). It is a blocklist and a number check, so
  it narrows the risk and does not remove it.
- **Test the reading, not only the code.** `nlu_cases.yaml` is a growing set of messages and
  their expected reading. A misread message becomes a case.

## Guests are the source for their own plans

- Travel dates read from a message are proposals. They are saved only after the guest says
  yes, because a misread date silently affects every later search.
- Only an explicit statement changes the profile, not a date that appears inside a question.

## Facts that change do not belong in curated data

- Curated routes give general guidance and no airlines, timetables or prices. Live providers
  supply those, and the reply says which is which.
- An unknown wedding question is recorded and the bot says it has no confirmed answer.
  Escalations notify nobody, so the replies do not promise that someone will follow up.

## External services

- **Secrets in URLs end up in logs.** HTTP libraries log request URLs, and the Telegram
  token and one provider key travel there. Their loggers are limited to warnings.
- **Sandboxes can look real.** Flight offers from a test token are invented, so they are
  hidden unless a development setting asks for them.
- **A plausible wrong answer is possible.** A routing engine snaps any point to the nearest
  road, so a place across an ocean can get a driving time. The adapter checks for that.
- **Durations need time zones.** Subtracting local clock times gives wrong flight lengths.
- **Quotas need brakes.** Searches are limited to the weeks around the wedding, cached, and
  capped per day and per guest. These counters live in memory, so they reset on restart and
  apply per instance; set limits at the provider too.

## Actions with consequences

The phone-call flow shows the intended shape: the guest confirms the exact request, the
rules are checked again at dispatch, a call is dispatched only once, callbacks need a secret
and an audit trail is kept. **It was never enabled in production**, and no voice vendor
adapter is included, so none of it is proven against real calls.

## Structure

- A modular monolith: Telegram, conversation, orchestrator, services and repositories are
  separate, so most behaviour is testable without Telegram or a model.
- Building in stages (know, then observe, then act) kept the first version useful without
  any external provider. The phase documents under `docs/` record that plan.

## What turning it into a template showed

Wedding details were spread far beyond the data tables: prompts, intent keywords, date
handling, travel limits, data migrations and tests. Keeping them in one validated folder
from the start would have been cheaper than separating them later.
