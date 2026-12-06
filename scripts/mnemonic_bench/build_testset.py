"""Builds a fixed test set for the mnemonic benchmark (read-only against Anki and the app DB).

Chunks of 8 cards, the size batch jobs use:
  A, B  typical backfill cards: 3 N5 + 2 N4 + 3 N3, random (seed 7)
  C     hard cards: the 30 "bad kanji" notes from batch job 3, 8 of them
  D     new N2 cards, for the mnemonic + sentence test
"""
import json
import random
import sqlite3
import sys

PROJECT = str(__import__("pathlib").Path(__file__).resolve().parents[2])
sys.path.insert(0, PROJECT)

from anki_client import AnkiClient  # noqa: E402
import mnemonic_prompt  # noqa: E402

OUT = sys.argv[1]
anki = AnkiClient()
cfg = json.load(open(f"{PROJECT}/config.json"))
rng = random.Random(7)


def deck(level):
    return f'"deck:Ankidrone Essentials V8::*JLPT Tango {level}"'


def sample(level, k, exclude):
    notes = [n for n in anki.notes_for_batch(deck(level), 5000) if n["noteId"] not in exclude]
    with_kanji = [n for n in notes if n["kanjiChars"]]
    return rng.sample(with_kanji, k)


used = set()
chunks = {}
for name in ("A", "B"):
    picked = sample("N5", 3, used) + sample("N4", 2, used) + sample("N3", 3, used)
    used |= {n["noteId"] for n in picked}
    chunks[name] = picked
chunks["D"] = sample("N2", 8, used)

# Hard set: the stored cards of job 3 (already have kanji details at the current lookup version)
db = sqlite3.connect(f"{PROJECT}/leech_doctor.db")
hard = [json.loads(r[0]) for r in db.execute("select card from batch_items where job_id=3 order by id")]
chunks["C"] = rng.sample(hard, 8)

# Kanji stories + component keywords, as BatchRunner._load does
for name in ("A", "B", "D"):
    for n in chunks[name]:
        chars = list(dict.fromkeys(n["kanjiChars"] + mnemonic_prompt.component_chars(n["vocabKanji"])))
        details = anki.get_kanji_details(chars, deck_name=cfg["kanjiDeckName"])
        n["kanjiDetails"] = {k: details[k] for k in chars if details.get(k)}

cards = []
cid = 1
for name, notes in chunks.items():
    for n in notes:
        needs = ["mnemonic", "sentence"] if name == "D" else ["mnemonic"]
        cards.append({**n, "chunk": name, "id": cid, "needs": needs, "type": "grammar" if n.get("isGrammar") else "vocab",
                      "kanji": n.get("kanjiDetails") or {}, "fix": None, "final": False})
        cid += 1
json.dump(cards, open(OUT, "w"), ensure_ascii=False, indent=1)
for name in chunks:
    print(name, " ".join(f"{c['vocabKanji']}({c.get('deckName','').split('Tango ')[-1] or 'hard'})" for c in cards if c["chunk"] == name))
