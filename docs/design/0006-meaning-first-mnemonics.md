# 0006: Meaning-first mnemonics ("v2")

- **Status:** Accepted, implemented 2026-12-07. On trial against the V4 prompt (see "How we'll know").
- **Area:** `mnemonic_prompt.py`, `kanjidic.py`, `batch_prompts.py`, `batch_jobs.py`, `app.py`, `scripts/build_kanjidic.py`

## Context

The mnemonics from [0005](0005-mnemonic-prompt.md) have three sections:
- a TL;DR hook;
- a story built from the kanji's components;
- a phonetic link.

All three repeat one scene, and the reading goes in as an English sound-alike. The benchmark
([2026-12-06](../research/2026-12-06-mnemonic-model-prompt-benchmark.md)) made that format
reliable (V4). It didn't ask whether the format fits how the learner forgets words.

Reading the learner's own review data (read-only, 2026-12-06) shows:
- Vocabulary cards show the word in a Japanese sentence. The learner has to recall its
  meaning and reading, so these are recognition cards.
- All 2,200 RTK kanji cards are done, but the median kanji has failed 5 times.
- In vocabulary the learner never fails, 49% of the kanji have failed 3+ times in RTK. In
  vocabulary that failed 6+ times, it's 65%. Weak kanji meanings go with vocabulary leeches.
- The learner says they often forget the English sound-alikes.
- About 7% of leech cards contain a kanji that isn't in the RTK deck. The app sent such a
  kanji with no meaning. For 睫毛 the model then made up "a spindly hook" and called 睫 "eye".

What the research says (sources in 0005):
- **Sound-alikes (the keyword method):** good for first learning, mixed over the long term.
- **Elaborate kanji mnemonics:** learners lose the meaning in them.
- **Interaction:** an image where things interact is what helps recall.
- **Most N5-N3 words are kanji compounds read with each kanji's usual on-reading.** A new
  pun for every word repeats what the kanji already give. Tying the reading to a known word
  with the same kanji and reading reuses that.

## Decision

A fifth mnemonic style, `meaning` ("🧩 Meaning-first"), with these sections:

| Section | What it holds |
| :--- | :--- |
| 🧩 Meaning | One line: the kanji keywords added up, then the step to the word's real meaning: 結 (tie) + 構 (posture) → well put together → "fine; quite" |
| 🔑 Kanji | One bullet per kanji: keyword plus a cue of at most 12 words, compressed from the learner's own RTK story (components when there is no story) |
| 🎬 Scene | 15-35 words: the kanji, by keyword, act on each other and end on the meaning |
| 🔊 Reading | One bullet per part of the reading. On-readings are anchored to a word that shares them; a sound-alike appears only for a special reading, or for a one-kanji word read by its kun-reading |
| 🔍 Contrast | Only when look-alike cards are listed, as before |

Grammar cards keep their sections. The other four styles are unchanged: their prompts are
byte-for-byte what they were.

**Data, so the model doesn't have to guess:**
- **KANJIDIC2** (`kanjidic_data.json`, CC BY-SA 4.0, see `DATA_SOURCES.md`). A kanji with no
  RTK keyword now gets its dictionary meaning in every style. The meaning-first rules ask
  the model to mark it with *.
- **The reading split is done in code** (`kanjidic.reading_parts`). Each kanji's share of the
  reading is matched against its dictionary on- and kun-readings, with sound changes:
  voicing (かみ → がみ), p-sound (はつ → ぱつ), small っ (けつ → けっ). Kanji that can't be
  matched become one "special" part, kept as small as possible. In 睫毛 (まつげ) only 睫 is
  special, because げ is 毛 (け) voiced. In the prototype the model called the はら of
  腹が立つ irregular; code gets that right.
- **Anchors come from the learner's own words.** The readings of the learner's mature cards
  (interval at least 21 days, not leeches, not in the kanji deck) are split the same way and
  indexed, about 3,000 notes in 2 s, rebuilt every 6 hours. Each on- or kun-reading gets up
  to two `known_words` that share it, said the same way first: 結構 → 結婚 (けっこん),
  結局 (けっきょく). The word itself, or a longer word containing it, doesn't count.

**Checks** (`check_mnemonic`, as for the other styles: a card that fails goes back with
what was wrong):
- the four sections are there;
- no kanji outside the card, its components, look-alikes and the reading section;
- an anchor word must read the kanji the same way, checked by splitting the anchor: 留学
  (りゅうがく) is rejected for the る of 留守;
- an anchor may not be the card's own word (お留守 for 留守);
- a sound-alike may not be written as syllables ("koo-yah").

**Tags and upgrading.** Notes written with a meaning-first mnemonic are tagged
`ai::mnemonic::v2`, from batch jobs and from the card screen's Save. That tag is a child of
`ai::mnemonic`, so `tag:ai::mnemonic` finds every AI mnemonic and
`tag:ai::mnemonic -tag:ai::mnemonic::v2` finds the older ones.

A job that replaces mnemonics redoes every note whose mnemonic isn't in the job's own format:
- for meaning-first, that's the v2 tag or a 🧩 Meaning heading;
- replacing drops the old format's tag.

The batch form's *🧩 Has an older mnemonic* filter sets up exactly that job. Most older
mnemonics were saved from the card screen without a tag, so the filter also searches the
notes text.

## How we'll know

The benchmark graded structure, not recall. This format is a bet on what helps this learner
remember, so it is judged on their reviews:
- Split a set of comparable leeches.
- Write V4 mnemonics to half and meaning-first to the other half.
- After 3-4 weeks, compare lapses per review after the mnemonic was written. The write time
  is in `batch_items.applied_at`.

If meaning-first does better, the upgrade filter regenerates the rest.

## Trial (2026-12-07, 9 of the learner's leeches, one request each, Flash-Lite)

**What worked:**
- Every reading split was right.
- Most anchors came from the learner's mature cards: 結婚, 日本製, 上品, 信号, 平仮名, 眉毛.
- The kanji cues reused the learner's own stories (Spider-Man for 結, the Dutch boy for 拶).
- 睫 came out as "eyelashes*" instead of "eye".

**What the checks added afterwards catch:**
- 留守 and 挨拶 were "anchored" to the word itself.
- 悔しい got "koo-yah".

**Still weak:**
- some scenes;
- sound-alikes that cover only part of the reading ("mat" for まつ);
- cues for kanji with neither a story nor nameable parts.
