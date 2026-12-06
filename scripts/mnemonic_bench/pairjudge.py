"""Blind pairwise judge: which of two mnemonics for the same card helps recall more.
Each pair is asked in both orders; a win needs both orders to agree (else a tie).
Cached by (card, text A, text B, order)."""
import asyncio, hashlib, json, re, sys
from pathlib import Path
import httpx
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from judge import card_brief  # noqa: E402
from run_bench import KEYS, NIM  # noqa: E402

CACHE = HERE / "pair_cache.json"
MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
PROMPT = """You compare two mnemonics for the same Japanese word, written for an adult English-speaking learner who uses Heisig's RTK keywords.
Decide which one the learner is more likely to RECALL correctly a week later: the meaning, the reading, and the kanji's parts. Funny or long is not the same as memorable.
What matters, in order:
1. The sound-alike: real English words that, said aloud, sound like the WHOLE reading. Romaji chopped into syllables ("su, ka, re") or a sound-alike that skips part of the reading is weak.
2. One concrete scene where the parts act on each other and that action produces the meaning. A list of parts, or parts that merely appear, is weak.
3. The scene points unmistakably at the meaning given.
4. Nothing to wade through: repetition, scenery or keyword lists in brackets that do no work make it worse.
Write at most three short sentences comparing them, then a last line exactly "WINNER: A" or "WINNER: B"."""


def _key(*parts):
    return hashlib.sha1("\n\x00".join(map(str, parts)).encode()).hexdigest()[:16]


async def ask(client, sem, card, a, b):
    user = json.dumps({"card": card_brief(card)}, ensure_ascii=False) + f"\n\n--- A ---\n{a}\n\n--- B ---\n{b}"
    payload = {"model": MODEL, "temperature": 0.0, "max_tokens": 8192,
               "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": user}]}
    async with sem:
        for attempt in range(3):
            try:
                r = await client.post(f"{NIM}/chat/completions", json=payload,
                                      headers={"Authorization": f"Bearer {KEYS['NVIDIA_API_KEY']}"})
                if r.status_code == 200:
                    t = r.json()["choices"][0]["message"].get("content") or ""
                    t = re.sub(r"<think>.*?(?:</think>|$)", "", t, flags=re.S)
                    m = re.findall(r"WINNER:\s*\**\s*([AB])", t)
                    if m:
                        return m[-1]
            except Exception as e:  # noqa: BLE001
                print("pair error:", type(e).__name__, str(e)[:100], flush=True)
            await asyncio.sleep(10 * (attempt + 1))
    return None


async def compare(pairs, parallel=8):
    """pairs: list of (card, text1, text2). Returns list of 1 (text1 wins), -1, or 0 (split/failed)."""
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    sem = asyncio.Semaphore(parallel)
    async with httpx.AsyncClient(timeout=httpx.Timeout(400, connect=15)) as client:
        async def one(card, x, y):
            k1, k2 = _key(card["id"], x, y), _key(card["id"], y, x)
            jobs = []
            for k, a, b in ((k1, x, y), (k2, y, x)):
                jobs.append(cache[k] if k in cache else ask(client, sem, card, a, b))
            res = [j if isinstance(j, str) or j is None else await j for j in jobs]
            for k, v in zip((k1, k2), res):
                if v:
                    cache[k] = v
            CACHE.write_text(json.dumps(cache))
            first = {"A": 1, "B": -1}.get(res[0], 0)
            second = {"A": -1, "B": 1}.get(res[1], 0)
            return (first + second) // 2 if first == second else 0
        return await asyncio.gather(*[one(c, x, y) for c, x, y in pairs])
