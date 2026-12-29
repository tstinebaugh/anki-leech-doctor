# 0007: Duplicate finder

- **Status:** Accepted, implemented 2026-12-29
- **Area:** `duplicates.py`, `anki_client.py`, `static/duplicates.js`

## Context

The mining screen checks one new word against Anki, but nothing looked across whole decks.
The JLPT Tango decks overlap: of the 3,607 N2 and N1 cards measured, 213 have a word that is
already on a card in a deck being studied. Clearing them is cheapest before those decks start.

The spelling alone can't decide it. Of those 213 cards, some are the same word again (製品),
some teach a new meaning (破る "to tear" / "to defeat") and some are another word (弾く ひく /
はじく). Tango also splits a word into one card per meaning (引く[1] … 引く[6]).

## Decision

A scan reads every vocabulary note once (about 3 s for 8,400 notes), indexes the words in the
decks to compare with, and judges **each extra card on its own**:

| Kind | Rule | On the real decks |
|---|---|---|
| `reading` | no reading in common with any card you have | 17 |
| `same` | the card you have covers its first meaning, or at least half of its meanings | 82 |
| `meaning` | everything else | 114 |

- **Meanings are compared by their English words**, stemmed, without filler ("to", "something").
  There are no synonyms, so response / answer lands in `meaning`. That mistake costs one look;
  the opposite one would hide a meaning not learned yet, and `same` is the only kind with a
  *Suspend all* button. The rules were tuned by reading all 213 results.
- **Particles count:** "turn on" is not "turn".
- **Numbered cards are held to more.** 道[2] "road (e.g. to victory), course, way" starts with
  the plain word's meaning, so the first gloss isn't enough. Numbered cards whose definitions are
  identical (滑る[2] and [3], both "slip") always go to `meaning`: only their sentences differ.
- **A missing reading is unknown, not different.**
- **Which card is the extra:** the one in *Find extras in*. A deck can be in both rows (N1
  against N2), and then the later deck in Anki's order has the extra. A card listed as `same`
  never counts as the one you have, so *Suspend all* always leaves an active card of each word.
  Suspended cards don't count as ones you have either.
- **Nothing is deleted.** Suspending tags the note `dup::suspended`, and *Restore* only touches
  notes with that tag, so cards you suspended yourself stay suspended. *Keep both* tags
  `dup::keep`. The tags live in Anki, so there is no table to keep in step with it.
- **Defaults:** extras are looked for in decks where at least 90% of cards are new, and compared
  with every other deck. Grammar cards are left out: 〜ばかり is no duplicate of ばかり.

## Alternatives

- **Asking Gemini** whether two definitions mean the same would sort `meaning` better. It costs
  quota for something the two cards side by side settle in seconds.
- **The radar's embeddings** need indexed decks and only give a similarity score, which can't
  tell a synonym from a related meaning.
- **Merging or deleting notes** can't be undone and loses the second example sentence.
