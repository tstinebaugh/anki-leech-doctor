"""Blind LLM judge for mnemonics (a different model family from the generators).

Every graded mnemonic is shuffled, stripped of which prompt/model wrote it, and scored 1-5 on
what the research says drives recall (docs/design/0005):
  interaction   the parts DO something to each other, and that action produces the meaning
  imagery       one concrete scene you can picture
  sound_fit     the English sound-alike covers the whole reading and is natural English
  meaning_link  the scene points unmistakably at the meaning
  concision     no filler; nothing a learner would have to wade through
Judgements are cached by (card, mnemonic text), so re-running only judges new items.

usage: judge.py [--model M] [--parallel N] [--only-variants v1,v4,...]
"""
import argparse
import asyncio
import csv
import hashlib
import json
import random
import re
import sys
from pathlib import Path

import httpx

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
import mnemonic_prompt  # noqa: E402
from run_bench import KEYS, NIM  # noqa: E402

CACHE = HERE / "judge_cache.json"
CRITERIA = ["interaction", "imagery", "sound_fit", "meaning_link", "concision"]

RUBRIC = """You grade Japanese vocabulary mnemonics for an adult English-speaking learner. You are strict and consistent.
Judge how well each mnemonic will help the learner RECALL the word's meaning and reading a week later, not how funny or clever it is: funny is not the same as memorable.

Score each criterion 1-5 (5 best):
- interaction: Do the kanji parts DO something to each other in one scene, and does that action cause the meaning? 5 = a clear cause-and-effect where the parts' action produces the meaning. 3 = parts appear together but mostly side by side. 1 = a list of parts, then the meaning.
- imagery: Is there one concrete scene you can picture? 5 = one vivid, specific scene. 3 = somewhat abstract or two loosely joined scenes. 1 = abstract statements.
- sound_fit: Does the English sound-alike sound like the WHOLE reading when said aloud, using ordinary English words, and is it part of the scene (seen or done, not just tacked on)? 5 = covers every syllable, natural, woven in. 3 = covers most of it, or awkward. 1 = misses much of the reading, is romaji, or is absent.
- meaning_link: Would the learner arrive at the correct English meaning (given below) from the scene, without confusing it with a near-synonym? 5 = unmistakable. 1 = vague or points elsewhere.
- concision: Is every sentence doing work (a part, the reading or the meaning)? 5 = nothing to cut. 3 = some scenery or repetition. 1 = mostly filler.

Use the card data to check the parts and the reading. Reply with a JSON array only, one object per item, in order:
[{"item": "<item id>", "interaction": n, "imagery": n, "sound_fit": n, "meaning_link": n, "concision": n}]"""


def key(card_id, text):
    return hashlib.sha1(f"{card_id}\n{text}".encode()).hexdigest()[:12]


def card_brief(card):
    p = mnemonic_prompt.card_payload(card)
    parts = []
    for k in p.get("kanji", []):
        comps = ", ".join(f"{c['part']} ({c.get('keyword') or c.get('meaning') or 'unnamed'})" for c in k.get("components", []))
        parts.append(f"{k['kanji']} ({k.get('keyword', '?')})" + (f" = {comps}" if comps else ""))
    return {"word": p["word"], "reading": p["reading"], "meaning": p["meaning"], "kanji": parts}


async def judge_batch(client, model, batch, sem):
    async with sem:
        items = [{"item": k, "card": card_brief(c), "mnemonic": t} for k, c, t in batch]
        payload = {"model": model, "temperature": 0.0, "max_tokens": 16384,
                   "messages": [{"role": "system", "content": RUBRIC},
                                {"role": "user", "content": json.dumps(items, ensure_ascii=False, indent=1)}]}
        headers = {"Authorization": f"Bearer {KEYS['NVIDIA_API_KEY']}"}
        for attempt in range(3):
            try:
                resp = await client.post(f"{NIM}/chat/completions", json=payload, headers=headers)
                if resp.status_code == 200:
                    text = resp.json()["choices"][0]["message"].get("content") or ""
                    text = re.sub(r"<think>.*?(?:</think>|$)", "", text, flags=re.S).strip()
                    text = text[text.find("["): text.rfind("]") + 1]
                    out = {}
                    for o in json.loads(text):
                        if all(isinstance(o.get(c), (int, float)) for c in CRITERIA):
                            out[str(o["item"])] = {c: float(o[c]) for c in CRITERIA}
                    return out
            except Exception as e:  # noqa: BLE001
                print("judge error:", type(e).__name__, str(e)[:120], flush=True)
            await asyncio.sleep(15 * (attempt + 1))
        return {}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="nvidia/nemotron-3-ultra-550b-a55b")
    ap.add_argument("--parallel", type=int, default=8)
    ap.add_argument("--per-call", type=int, default=6)
    ap.add_argument("--only-variants", default="")
    ap.add_argument("--csv", default="graded.csv")
    args = ap.parse_args()
    cards = {c["id"]: c for c in json.loads((HERE / "cards.json").read_text())}
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    wanted = set(filter(None, args.only_variants.split(",")))
    todo = {}
    for r in csv.DictReader(open(HERE / args.csv)):
        if not r["mnemonic"] or (wanted and r["variant"] not in wanted):
            continue
        k = key(r["id"], r["mnemonic"])
        if k not in cache:
            todo[k] = (k, cards[int(r["id"])], r["mnemonic"])
    items = list(todo.values())
    random.Random(1).shuffle(items)  # mixes prompts and models within every call
    batches = [items[i:i + args.per_call] for i in range(0, len(items), args.per_call)]
    print(f"judging {len(items)} new mnemonics in {len(batches)} calls", flush=True)
    sem = asyncio.Semaphore(args.parallel)
    async with httpx.AsyncClient(timeout=httpx.Timeout(400, connect=15)) as client:
        for done, result in enumerate(asyncio.as_completed([judge_batch(client, args.model, b, sem) for b in batches]), 1):
            cache.update(await result)
            CACHE.write_text(json.dumps(cache, indent=0))
            if done % 10 == 0:
                print(f"  {done}/{len(batches)} calls", flush=True)
    print(f"cache: {len(cache)} judged", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
