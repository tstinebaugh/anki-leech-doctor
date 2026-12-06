# Batch mnemonics: Gemini free tier vs NVIDIA NIM, and four prompt versions

Run on 2026-12-06 with `scripts/mnemonic_bench/` (build_testset → run_bench → grade).
The question: can the free NVIDIA models give better mnemonics, or more of them, than the Gemini
free tier for backfilling N5–N3 (about 3,900 notes) and then N2 (1,654)?

## Short answer

- **Better output: no.** Gemini Flash-Lite with an improved prompt scored highest (0.96). The best
  NVIDIA model, Nemotron 3 Ultra, reached 0.86–0.92 with the same prompt and is 4–6× slower per request.
- **More throughput: not needed.** Gemini Flash-Lite answers 8 cards in about 15 s. The limit that
  bound was the app's own `batchDailyBudget` (100 requests), not Gemini's quota; it is now 300.
- **The prompt mattered more than the provider.** Version 4 of the prompt lifted Flash-Lite from 0.89 to
  0.96, and Nemotron from 0.78 to 0.86–0.92.

## Test set

32 real cards from the decks, in 4 chunks of 8 (the app's chunk size), sent exactly as batch jobs
send them (same card payload, kanji parts and learner keywords from the kanji deck):

| Chunk | Cards | Asked for |
|---|---|---|
| A, B | 3 N5 + 2 N4 + 3 N3 each, random | mnemonic |
| C | 8 of the 30 "bad kanji" cards from batch job 3 (rare parts, 吃驚, 痺れる, 賛成…) | mnemonic |
| D | 8 new N2 cards | mnemonic + sentence |

## How mnemonics were scored

Each mnemonic gets 11 checks from the rules in 0005 (and the research behind them). `acc` is their mean.

| Check | Rule |
|---|---|
| app | passes the app's own `check_mnemonic` (sections, no invented kanji, no rare characters) |
| kw / parts | each kanji's learner keyword, and each component's keyword or meaning, is used (real parts, learner's words) |
| labels | every `字 (name)` pair names the right part |
| sound | the reading is inside the story, not only in the hook (keyword method: sound and meaning in one image) |
| english | the sound-alike is English words, not romaji ("Go, Han!" for ごはん and "swee-zook-can" fail; checked against /usr/share/dict/words) |
| meaning | the story's last two sentences state the meaning |
| length | story 50–100 words (asked 60–90) |
| hook | multi-kanji hook names every kanji |
| hook_clean | multi-kanji hook names only the kanji, not every part (0005: a list of parts reads as garble) |
| no_leak | no "?" placeholder in the text |

A grader can't judge how vivid a mnemonic is, so I also hand-read 4 hard words across the top set-ups.
Scores vary between runs: Flash-Lite with V1 scored 0.93 and then 0.86 on the same cards. Differences
under about 0.05 from a single run are noise.

## The four prompt versions

| Version | What changes |
|---|---|
| V1 | The app's current batch prompt (`batch_prompts.system_instruction`) |
| V2 | Plan, then write: shorter rules, and each card fills a JSON `plan` (parts, sound-alike, action) before the mnemonic |
| V3 | V1 + two complete worked examples (話す, 教室 with a "?" part) + a checklist to run before replying |
| V4 | V3 + an emphasis block on what V1–V3 got wrong: cause and effect rather than a list, one sound-alike covering every mora, multi-kanji hooks naming only the kanji, never write "?" |

## Results (all runs pooled; chunks A–D)

| Prompt | Model | Cards | Requests ok | Median s / 8 cards | acc | sound | english | length | hook_clean |
|---|---|---|---|---|---|---|---|---|---|
| **V4** | **gemini-flash-lite-latest** | 56 | 7/7 | **17** | **0.96** | 0.98 | 0.89 | 0.96 | 0.89 |
| V3 | gemini-3-flash-preview | 24 | 3/3 | 21 | 0.96 | 1.00 | 0.92 | 0.75 | 1.00 |
| V4 | gemini-3.1-flash-lite-preview | 24 | 3/3 | 23 | 0.94 | 0.96 | 0.92 | 0.46 | 1.00 |
| V4 | nemotron-3-ultra, 8 in parallel | 64 | 8/8 | 108 | 0.92 | 0.98 | 0.94 | 0.69 | 0.70 |
| V3 | gemini-flash-lite-latest | 24 | 3/3 | 16 | 0.91 | 0.92 | 0.79 | 1.00 | 0.62 |
| V4 | gemini-3-flash-preview | 56 | 7/7 | 42 | 0.89* | 0.84 | 0.82 | 0.88 | 0.91 |
| V1 | gemini-flash-lite-latest | 56 | 7/7 | 14 | 0.89 | 0.96 | 0.86 | 0.61 | 0.57 |
| V4 | nemotron-3-ultra | 32 | 4/4 | 63 | 0.86 | 0.78 | 0.56 | 0.72 | 0.69 |
| V1 | gemini-3.1-flash-lite-preview | 24 | 3/3 | 18 | 0.85 | 0.96 | 0.50 | 0.67 | 0.71 |
| V2 | gemini-flash-lite-latest | 24 | 3/3 | 20 | 0.77 | 0.29 | 0.54 | 0.17 | 1.00 |
| V1 | nemotron-3-ultra | 24 | 3/3 | 58 | 0.78 | 0.12 | 0.88 | 0.79 | 0.58 |
| V1 | glm-5.3-flash | 8 of 16 | 1/2 | 287 | 0.83 on the 8 returned | | | | |
| V1 | kimi-k3.1-pro, mistral-large-4, minimax-m3.1-flash, step-5-preview | 0 | 0 | timed out (3 × 300 s) or 503 "queue max_wait_ms limit reached" | | | | | |
| V1 | nemotron-3.5-lightning / super-vl | 0 | 0 | reasoning used all 17,792 output tokens; with reasoning off: 1 of 8 cards (lightning), 30-word stories (super) | | | | | |

\* Gemini 3 Flash with V4 scored 0.98–0.99 on the cards it returned. On one hard chunk, high thinking used
17,080 tokens and the reply hit `MAX_TOKENS` with 3 of 8 cards done.

Sentences (N2 chunk D, the app's own sentence checks): 8/8 for Flash-Lite V1, Gemini 3 Flash V4 and Nemotron V4.
Flash-Lite V4 got 0/8: it put the reading outside the bold, `<b>接近</b>[せっきん]`. The app would catch this
and retry, but it is a format slip that code could repair (see below).

### What the hand-read showed

- **V2 (plan first) hurt.** The sound-alike went into the plan and dropped out of the story (sound 0.29),
  and stories shrank to about 40 words. A structured plan in the JSON isn't worth its tokens.
- **V3 examples fixed rule-following, not quality.** Sentences still sat side by side ("A woman and a
  child are there; everyone likes her"), and Flash-Lite hooks listed every part of 治療方法.
- **V4's emphasis block changed the stories.** "The 女 (woman) scoops up the 子 (child) and hugs it so
  tightly that the neighborhood melts: she is liked." Sound-alikes now cover the whole reading
  ("Scar, Ray, rue!" for すかれる, where V1 gave "Sue, car"). Four-kanji compounds are still the weakest.
- **Weaknesses common to every model:** some scenery filler, and long compounds (4+ kanji) crowd the story.

## Throughput

| | Gemini Flash-Lite | NVIDIA Nemotron 3 Ultra |
|---|---|---|
| One 8-card request | ~15 s | ~60 s (45–175 s) |
| Published free limit | ~15 RPM, ~500 RPD reported (Oct 2026, third-party readings, not official) | ~40 RPM, no daily cap (community-reported; NVIDIA calls it "for prototyping") |
| Measured | your log: 116 requests in one day without a quota error | 8 parallel requests: 8/8 ok, 64 cards in 206 s ≈ 1,100 cards/hour |
| Cards per day at 8/request | ~4,000 per 500 requests | unbounded in principle; slower and lower quality |

Gemini Flash models (3-flash-preview, 3.6, 3.7, 3.8) allow 20 requests per day each. Use them for
spot fixes, not for backfill.

## Backfill plan this supports

Review history (read-only AnkiConnect, 2026-12-06):

| Level | Cards | 0 lapses | 1–2 | 3–5 | 6+ | Median interval |
|---|---|---|---|---|---|---|
| N5 | 1,022 | 619 | 194 | 109 | 100 | 225 d |
| N4 | 894 | 388 | 149 | 141 | 216 | 79 d |
| N3 | 1,996 | 584 | 280 | 265 | 867 | 34 d |

Mnemonics help most where recall fails. Order the queue `prop:lapses>=3` first (~1,700 cards), then
1–2 lapses (~620), and the never-lapsed cards last or not at all (1,591, mostly mature N5).

671 of the 1,698 cards with 3+ lapses already have a saved mnemonic in their notes, and batch jobs
now skip those unless "replace" is on (`needed_parts`). What is left to generate:

| | N5 | N4 | N3 | Total |
|---|---|---|---|---|
| 3+ lapses, no saved mnemonic | 183 | 283 | 561 | ~1,030 |
| 1–2 lapses (none has one) | | | | ~620 |

At 8 cards per request:

- **N5–N3, lapsed cards without a mnemonic (~1,650):** ~210 requests, one day at the new budget of 300.
- **All of N5–N3 (~3,900):** ~490 requests.
- **N2 (1,654, mnemonic + sentence):** ~210 requests.

## Fixes this turned up

1. ~~Adopt V4 in `batch_prompts`~~ Done: `batch_prompts.worked_examples()` adds the worked examples, the
   checklist and the emphasis block for the RTK (playful) style; the batch prompt now equals the benchmarked
   V4 byte for byte. The single-card prompt (`mnemonic_prompt.rules`) is unchanged and untested with V4.
2. ~~Repair `<b>X</b>[reading]` → `<b>X[reading]</b>` in code before the sentence check.~~ Done:
   `furigana.move_reading_into_bold` plus `gemini_client._extend_bold_over_okurigana` (bold also takes in
   conjugated okurigana: 当たって, 包んで, 好かれる). On 602 real deck sentences corrupted this way, the
   sentence check went from 0 to 598 passing; 549 (91%) match the deck's own bolding exactly, and the rest
   differ only by including an auxiliary (てしまいました).
3. `tidy_mnemonic`: also remove "(the ? part)" and "? part" leaks.
4. Don't send `existing_notes` that are only the deck's "JLPT Tango N5 item 0506" text.
5. Flash with high thinking can use the whole output limit on hard chunks: raise `THINKING_HEADROOM`
   for non-Lite Flash models, or ask them for medium thinking.
6. Fallback provider: `minimaxai/minimax-m3.1-flash` times out. `nvidia/nemotron-3-ultra-550b-a55b`
   answers, but needs a batch timeout of about 240 s, not `OPENAI_COMPAT_TIMEOUT` (60 s).
7. ~~Card data: 辛い~~ Not broken (corrected): `辛[×つら]い 辛[から]い` is the deck's notation for "read から
   here, not つら", and つらい has its own card. What batch jobs lack is a contrast hook for same-kanji
   pairs, so a mnemonic for one reading doesn't blur into the other.

## Limits of this test

- 24–112 graded mnemonics per set-up, one or two runs each; the rule grader saturates near 0.96, so it
  cannot rank prompts above that level.
- The grader checks the rules from the research, not recall itself. The real measure is the lapse
  rate of rehabbed leeches over the next month.
- The NVIDIA catalogue and its load change often. On another day Kimi or Mistral may answer.

## Round 2: more prompt versions, held out against overfitting

Three more versions, each testing one idea from the research (not from what the grader rewards), all on top of V4:

- **V5 lean:** story 40–60 words, no scenery.
- **V6 sound-alike as a thing:** the sound-alike is a person or object that acts in the scene (Atkinson's
  keyword method), e.g. "peel off your HAZmat SUit (はずす)", not a shouted catchphrase.
- **V7 learner's voice:** V4 plus two of the learner's own saved mnemonics (外す, 奢る) as style anchors (Lee et al. 2025).

Guarding against overfitting:

1. The rule grader was frozen (sha1 f2114987) before any round-2 output existed. `grade.py` is that
   copy; only its import path has changed since.
2. An LLM judge was tried and rejected. Nemotron Ultra's 1–5 scores did not track blind human ratings
   (Spearman −0.04 over 20 items; it gave nearly everything 5 for imagery and meaning). A pairwise
   both-orders version agreed on only 9 of 15 decisive pairs. Optimising prompts against it would have
   fit its noise. `judge.py` and `pairjudge.py` are kept for the record.
3. Versions were picked on the dev set (the 32 round-1 cards, 2 runs each), then compared once on a
   **held-out set** of 56 new cards (`heldout/build_heldout.py`, seed 2026): 48 cards with 3+ lapses and
   no saved mnemonic (2 N5, 3 N4, 3 N3 per chunk), and 8 N2 cards that also need a sentence.
4. Decision rule, set before the held-out runs: switch from V4 only if the 95% bootstrap CI of the
   per-card difference excludes zero; on a tie keep the simpler prompt.

Dev (Flash-Lite, frozen grader): V4 0.94/0.98, V5 0.89/0.89, V6 0.95/0.98, V7 0.96/0.96. V5 lost on
sound-alikes (english 0.69/0.84) and often cut stories under 40 words, so it was dropped.

Held-out (Flash-Lite, 56 cards × 2 runs, frozen grader):

| | acc run 1 / 2 | vs V4 (mean per card) | 95% CI | cards better / worse |
|---|---|---|---|---|
| V1 (current app) | 0.87 / 0.87 | −0.082 | −0.098 to −0.065 | 3 / 50 |
| V4 | 0.95 / 0.96 | | | |
| V6 | 0.96 / 0.96 | +0.006 | −0.006 to +0.017 | 26 / 19 |
| V7 | 0.96 / 0.95 | +0.001 | −0.009 to +0.012 | 20 / 26 |

N2 sentences passed the app's checks 63 of 64 times (all V4/V6/V7 runs passed), with the bold fix in place.

Blind pairwise read (24 held-out pairs, V4 against V6 or V7, order randomised, key revealed after the
picks were saved): V6 preferred 9 of 12 (sign test p = 0.15); V7 7 of 12 (p = 0.77).

**Result.** On cards it was never tuned on, V4's gain over the current prompt holds up clearly. None of
the round-2 versions beats V4 by the rule set in advance, so V4 stays the pick. V6 is the only one with a
consistent lean (never worse on any check, preferred 9 of 12 blind): a cheap thing to try later, judged
by the real measure below rather than by more benchmark rounds. Shorter (V5) is worse; priming with the
learner's own mnemonics (V7) adds nothing measurable.
