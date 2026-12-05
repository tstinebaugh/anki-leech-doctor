# 0005: One mnemonic prompt for the card screen and batch jobs

- **Status:** Accepted, implemented 2026-12-05
- **Area:** `mnemonic_prompt.py`, `gemini_client.py`, `batch_prompts.py`, `batch_jobs.py`, `app.py`

## Context

The card screen and batch jobs had separate mnemonic prompts. The batch one was a condensed
rewrite, so the same word got a differently shaped mnemonic depending on where it was made.
Neither prompt sent the kanji's components: the model decomposed each kanji from memory and
sometimes got it wrong. 揃 came back as 扌 + 比; it is 扌 + 前. A story built on the wrong
parts teaches the wrong shape. The app already had decomposition data for 27,584 kanji
(`kanji_ids_data.json`), but it was used only to find look-alike cards.

## What the research says

- **Keyword method.** A sound-alike keyword linked to the meaning in one image reliably
  speeds learning and improves immediate recall of foreign vocabulary. Evidence on long-term
  retention is more mixed.
  ([Springer review](https://link.springer.com/10.3758/s13421-019-00936-2),
  [Cambridge review of adult L2 vocabulary training](https://www.cambridge.org/core/journals/studies-in-second-language-acquisition/article/review-of-laboratory-studies-of-adult-second-language-vocabulary-training/18F0A5D1FFC829CE05931B2EEE83124A))
- **Interaction beats bizarreness.** How much the items in an image interact strongly
  predicts cued recall. Bizarreness helps mainly by making an image distinctive, appears
  mostly in mixed lists, and disappears when the material gets complex.
  ([Bizarreness versus interaction](https://digitalcommons.mtu.edu/michigantech-p/5227),
  [Robinson-Riegler & McDaniel 1994](https://link.springer.com/content/pdf/10.3758/BF03209255.pdf),
  [McDaniel & Einstein](https://profiles.wustl.edu/en/publications/bizarre-imagery-as-an-effective-memory-aid-the-importance-of-dist/))
- **Kanji mnemonics that are too complex lose the meaning.** In a year-long study,
  learners reported losing a kanji's meaning inside overly elaborate mnemonics.
  ([Oxford study](https://ora.ox.ac.uk/objects/uuid:51a0c552-8389-4d77-8071-e09a37be859f))
- **Component stories must use the real components.** Stories that misstate what the parts
  are teach a wrong picture of the character.
  ([Language Log](https://languagelog.ldc.upenn.edu/nll/?p=1811))
- **Learners' own keywords and story styles matter.** Koohii learners' RTK mnemonics build
  on component keywords. A generator primed with one of the learner's own past mnemonics
  matched their style better than a prompt tuned to all learners.
  ([Lee, Scarlatos & Lan 2025](https://arxiv.org/html/2507.05137v2))
- **LLM mnemonics can match human ones.** Generated keyword mnemonics were rated comparable
  to human-written ones for imageability, coherence and usefulness.
  ([Lee, McNichols & Lan 2024](https://arxiv.org/html/2409.13952))
- **What learners prefer isn't what helps them learn.** Students' stated preferences for
  LLM mnemonics didn't match which mnemonics actually helped them learn.
  ([Balepur et al. 2024, SMART](https://arxiv.org/html/2406.15352v2))
  So the prompt aims at structure (real parts, interaction, sound, meaning) more than at
  being entertaining.

## Decision

`mnemonic_prompt.py` is the only place that says how to write a mnemonic. The card screen
sends one card and gets markdown back. Batch jobs send several cards with the same rules and
the same per-card details, and add their sentence task and JSON reply format around them.
A test checks that both send the same rules and card details.

**What the model gets for each card:** the word, reading and meaning. For each kanji:
- the learner's keyword and story;
- its top-level components from the IDS data;
- for each component, the learner's keyword, or else RTK's primitive name for shapes that
  aren't kanji (扌 fingers, 刂 saber, 阝 pinnacle on the left and city walls on the right).

Also the card's notes, an optional hint, and look-alike cards (card screen only).

**The rules, in order:**
1. Build only on the given components.
2. Use the learner's keywords and story names.
3. Make the parts act on each other in one concrete scene that produces the meaning.
4. Put an English sound-alike of the reading inside that scene.
5. End on the meaning.
6. No filler.

Sections: the TL;DR hook, the story, the phonetic link, and a contrast section when there
are look-alikes. Grammar cards use a hook, a scene and a formation cue. Each section has a
length target; minimalist style is short on purpose. In a word of two or more kanji the
hook joins the kanji's keywords and leaves their parts to the story; a hook that listed every
part of every kanji read as a garbled list. The sound-alike must be English words in every
syllable ("Hon, bye!" for はんばい, not "han-bye"), followed by the reading in kana.

**Parts the learner can name.** Some IDS components are rare characters nobody has a keyword
for: 売 is 𡉅 + 儿 in the data. A rare part is replaced by the common kanji it is a variant
of (⺝ → 月, 𧾷 → 足), split into its own parts (𡉅 → 士 + 冖, 咅 → 立 + 口), or kept
whole when splitting gives no nameable parts either (龶).

Rare parts that can't be split into nameable ones (𠃌, 疌, 复...) are named in words: the
rules say not to write their character, and the check flags one that is written.

**Only the learner's own notes.** The notes field also holds mnemonics generated earlier.
`split_saved_mnemonics` keeps the text before the first one: only that is sent as
`existing_notes` (sending the rest got old mistakes copied into new mnemonics), and a batch
job set to replace mnemonics writes the new one after it.

**The right kanji card.** The kanji-deck lookup falls back to a plain search, which also
finds cards that only mention the character: 宀 and 儿 both came back as 窓 "window". A
card counts only when its kanji field is the character; otherwise the part gets its RTK
primitive name (宀 house). Batch jobs saved with the older lookup are looked up again
before their next request (`KANJI_LOOKUP_VERSION`).

**Checked after the reply.** `check_mnemonic` flags a missing or empty section and any kanji
the card didn't give (an invented part such as 比 in 揃, or a Chinese simplified form). Parts
deeper inside the given kanji, and the full forms of radicals (竹 for ⺮), are allowed. A
flagged batch mnemonic goes back in the queue with the problem as its `fix`, and is kept on
its last try so there is something to review. The card screen asks once more and keeps the
second answer. A contrast section written for a card with no look-alikes is dropped in code.
Of the 181 batch mnemonics made before the check, 13 had no story and about 9 used
invented parts.

**Thinking.** Mnemonic and batch requests ask for high thinking. At medium, Flash-Lite
skipped thinking on 63 of 81 batch replies, and those replies came back with romaji
sound-alikes and mislabelled parts. With high, every trial reply thought first.

## Consequences

- Mnemonics use the kanji's real components and the learner's RTK keywords for them. On the
  card screen this costs one extra local AnkiConnect lookup per mnemonic; a batch job looks
  them up once when it loads.
- Same rules, different lengths. In tests on the same 8 cards, batch stories came out at
  about 50 words (median), and about 52 whether a request held 4 cards or 8. Single cards
  ran 70–80 words, close to the 72-word median of mnemonics already saved from the card
  screen. Models write each card shorter when asked for several at once. The length targets
  narrow the gap, and the no-filler rule keeps them from closing it with padding.
- An example in the rules gets copied when the card is the example word itself, so the
  rules use 休む, a word most learners met early, as their only example.
- Look-alike contrast still comes only from the card screen, where the RAG index runs.
- The checks cost requests only when they fail: a batch retry rides along with the next
  chunk's cards; on the card screen it is one more request.
- High thinking makes mnemonic requests slower (about 10-20 s for a batch of 8) and uses
  more tokens, which the free tier doesn't count.
