"""Held-out test set: cards no prompt was written or tuned on. Read-only against Anki.
E-J: 6 chunks of 8 backfill-priority cards (prop:lapses>=3, no saved mnemonic), 2 N5 + 3 N4 + 3 N3 each.
D:   8 N2 cards (mnemonic + sentence). Seed 2026, ids from 101."""
import json, random, sys
PROJECT = str(__import__("pathlib").Path(__file__).resolve().parents[3])
sys.path.insert(0, PROJECT)
from anki_client import AnkiClient  # noqa: E402
import mnemonic_prompt  # noqa: E402
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
from bench_prompts import LEARNER_EXAMPLE_WORDS  # noqa: E402

anki = AnkiClient()
cfg = json.load(open(f"{PROJECT}/config.json"))
rng = random.Random(2026)
dev = json.load(open(__import__("pathlib").Path(__file__).resolve().parent.parent / "cards.json"))
used = {c["noteId"] for c in dev}
banned_words = {c["vocabKanji"] for c in dev} | LEARNER_EXAMPLE_WORDS


def pool(level, extra):
    q = f'"deck:Ankidrone Essentials V8::*JLPT Tango {level}" {extra}'
    notes = anki.notes_for_batch(q, 5000)
    ok = [n for n in notes if n["kanjiChars"] and n["noteId"] not in used and n["vocabKanji"] not in banned_words
          and not n.get("isGrammar") and not mnemonic_prompt.split_saved_mnemonics(n.get("notes") or "")[1].strip()]
    rng.shuffle(ok)
    return ok


pools = {lv: pool(lv, "prop:lapses>=3") for lv in ("N5", "N4", "N3")}
pools["N2"] = pool("N2", "")
print({k: len(v) for k, v in pools.items()})
chunks = {}
for name in "EFGHIJ":
    chunks[name] = [pools["N5"].pop() for _ in range(2)] + [pools["N4"].pop() for _ in range(3)] + [pools["N3"].pop() for _ in range(3)]
chunks["D"] = [pools["N2"].pop() for _ in range(8)]
cards, cid = [], 101
for name, notes in chunks.items():
    for n in notes:
        chars = list(dict.fromkeys(n["kanjiChars"] + mnemonic_prompt.component_chars(n["vocabKanji"])))
        details = anki.get_kanji_details(chars, deck_name=cfg["kanjiDeckName"])
        n["kanjiDetails"] = {k: details[k] for k in chars if details.get(k)}
        cards.append({**n, "chunk": name, "id": cid, "needs": ["mnemonic", "sentence"] if name == "D" else ["mnemonic"],
                      "type": "vocab", "kanji": n["kanjiDetails"], "fix": None, "final": False})
        cid += 1
json.dump(cards, open("cards.json", "w"), ensure_ascii=False, indent=1)
for name in chunks:
    print(name, " ".join(c["vocabKanji"] for c in cards if c["chunk"] == name))
