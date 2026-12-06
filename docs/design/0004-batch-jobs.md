# 0004: Background batch jobs, several cards per request

- **Status:** Accepted, implemented 2026-12-04
- **Area:** `batch_jobs.py`, `batch_prompts.py`, `gemini_client.py`, `db.py`, `static/batch.js`

## Context

Gemini's free tier limits **requests per day** (about 20 per model), not cards or tokens.
The card screen spends one request on a mnemonic and at least one more on a sentence (up
to three when the sentence fails its format checks). That caps a day at a few dozen cards,
while a JLPT Tango deck has well over a thousand notes, and clicking through them one at a
time would take months.

## Decision

A batch job is an Anki search plus settings (parts to write, cards per request, review or
auto-write, personas, JLPT level and mnemonic style frozen at creation). One asyncio task
in the server, the runner, works through active jobs one request at a time.

| Table | One row per | Holds |
|---|---|---|
| `batch_jobs` | job | search, settings, status, requests used, when to resume |
| `batch_items` | note in a job | the note's fields when loaded (with kanji stories), the results, errors, attempts |

- **Many cards per request.** `batch_prompts` builds one prompt for a chunk of cards with
  each card's `needs` (mnemonic, sentence or both), using the card screen's mnemonic rules
  and card details from `mnemonic_prompt` (see 0005), asks for a JSON array
  (`responseMimeType: application/json`) and raises the output limit with the chunk size.
- **Every card is checked alone,** with the same sentence checks and fixes as the card
  screen. A card that fails keeps the parts that passed and goes back in the queue with what
  was wrong (`fix`), so the next request asks only for the missing part. After three tries it
  is marked failed. A reply cut off by the output limit still yields every complete card.
- **Quota.** All batch requests in a quota day share a budget (`batchDailyBudget`, default
  300, counted from the call log: answered Gemini requests with task `batch`), so the
  buttons in the app keep some quota. When the budget or every model's quota is spent, the
  job waits until the reset and resumes by itself. Busy models delay the job by
  `Retry-After`. A request that fails outright halves the chunk size; four in a row pause the job.
- **Results** wait for review on the Batch screen, or are written as they arrive in auto mode.
  Writing appends the mnemonic to the notes (like the Save button), replaces the sentence and
  clears its audio, and tags the note `ai::mnemonic` / `ai::sentence`. New jobs skip parts
  a note is already tagged for, and notes still pending or waiting for review in another job.

## Consequences

- The free tier goes much further. At 8 cards per request, 300 requests a day covers about
  2,400 cards; a 1,657-note Tango N2 deck takes about a day. (The default was 100 until
  2026-12-06; Flash-Lite's free tier was reported at about 500 requests a day per model.)
- Batch prompts skip the RAG "confusable cards" contrast that the card screen adds;
  regenerate a mnemonic on the card screen when you want one.
- With an OpenAI-compatible fallback provider configured, batch requests fall through to it
  once Gemini is out of quota, like any other request. They don't count towards the budget.
- Replacing a deck's sentence clears its audio. Review mode shows the old sentence next to
  the new one before anything is written.
