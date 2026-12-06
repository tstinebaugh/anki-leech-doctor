"""Sends the benchmark chunks to Gemini and NVIDIA NIM models and saves the raw replies.

Mirrors the app's requests: Gemini gets responseMimeType JSON, high thinking (3.x models) and
batch_prompts.output_token_limit; NVIDIA gets the app's chat-completions payload (temperature
0.7, max_tokens = the same limit). Nothing is written to the app's database or to Anki.

usage: run_bench.py <variant> <model[,model...]> <chunk[,chunk...]> [--parallel N]
"""
import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
import batch_prompts  # noqa: E402
import bench_prompts  # noqa: E402

PROJECT = Path(__file__).resolve().parents[2]
GEMINI = "https://generativelanguage.googleapis.com/v1beta"
NIM = "https://integrate.api.nvidia.com/v1"
TIMEOUT = 300.0


def env_keys():
    keys = {}
    for line in (PROJECT / ".env").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            keys[k.strip()] = v.strip().strip('"').strip("'")
    return keys


KEYS = env_keys()
# The app uses config.json's apiKey before GEMINI_API_KEY (GeminiClient.api_key)
_cfg_key = (json.loads((PROJECT / "config.json").read_text()).get("apiKey") or "").strip()
if _cfg_key:
    KEYS["GEMINI_API_KEY"] = _cfg_key


def is_gemini(model):
    return model.startswith("gemini") or model.startswith("gemma")


async def call(client, model, system, user, max_tokens):
    t0 = time.monotonic()
    if is_gemini(model):
        gen = {"temperature": 0.7, "maxOutputTokens": max_tokens, "responseMimeType": "application/json"}
        if "gemma" not in model:
            gen["thinkingConfig"] = {"thinkingLevel": "high", "includeThoughts": False}
        payload = {"contents": [{"role": "user", "parts": [{"text": user}]}],
                   "systemInstruction": {"parts": [{"text": system}]}, "generationConfig": gen}
        resp = await client.post(f"{GEMINI}/models/{model}:generateContent", json=payload,
                                 headers={"x-goog-api-key": KEYS["GEMINI_API_KEY"]})
        dt = time.monotonic() - t0
        out = {"status": resp.status_code, "latency": dt}
        try:
            data = resp.json()
        except Exception:
            data = {"raw": resp.text[:2000]}
        if resp.status_code == 200:
            cand = (data.get("candidates") or [{}])[0]
            out["text"] = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if not p.get("thought"))
            out["finish"] = cand.get("finishReason")
            u = data.get("usageMetadata") or {}
            out["usage"] = {"prompt": u.get("promptTokenCount"), "output": u.get("candidatesTokenCount"),
                            "thought": u.get("thoughtsTokenCount")}
            out["served_by"] = data.get("modelVersion")
        else:
            out["error"] = json.dumps(data)[:1500]
        return out

    payload = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
               "temperature": 0.7, "max_tokens": max(max_tokens, 4096)}
    payload.update(json.loads(os.environ.get("BENCH_EXTRA", "{}")))  # e.g. reasoning switches
    headers = {"Authorization": f"Bearer {KEYS['NVIDIA_API_KEY']}", "Content-Type": "application/json"}
    resp = await client.post(f"{NIM}/chat/completions", json=payload, headers=headers)
    if resp.status_code == 400 and "max_tokens" in resp.text:  # some NIM models cap max_tokens lower
        payload["max_tokens"] = 16384
        resp = await client.post(f"{NIM}/chat/completions", json=payload, headers=headers)
        if resp.status_code == 400 and "max_tokens" in resp.text:
            payload["max_tokens"] = 8192
            resp = await client.post(f"{NIM}/chat/completions", json=payload, headers=headers)
    dt = time.monotonic() - t0
    out = {"status": resp.status_code, "latency": dt,
           "ratelimit": {k: v for k, v in resp.headers.items() if "ratelimit" in k.lower() or k.lower() == "retry-after"}}
    try:
        data = resp.json()
    except Exception:
        data = {"raw": resp.text[:2000]}
    if resp.status_code == 200:
        ch = (data.get("choices") or [{}])[0]
        msg = ch.get("message") or {}
        import re
        out["text"] = re.sub(r"<think>.*?(?:</think>|$)", "", str(msg.get("content") or ""), flags=re.DOTALL).strip()
        out["finish"] = ch.get("finish_reason")
        u = data.get("usage") or {}
        out["usage"] = {"prompt": u.get("prompt_tokens"), "output": u.get("completion_tokens"),
                        "thought": (u.get("completion_tokens_details") or {}).get("reasoning_tokens")}
        out["has_reasoning"] = bool(msg.get("reasoning_content") or msg.get("reasoning"))
    else:
        out["error"] = json.dumps(data)[:1500]
    return out


async def run_one(client, variant, model, chunk, cards, sem):
    async with sem:
        group = [c for c in cards if c["chunk"] == chunk]
        jlpt = "N2" if chunk == "D" else "N3"
        system, user = bench_prompts.VARIANTS[variant](group, jlpt)
        max_tokens = batch_prompts.output_token_limit(group)
        path = HERE / "results" / variant / (model.replace("/", "__") + os.environ.get("BENCH_TAG", "")) / f"{chunk}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        attempts = []
        for attempt in range(3):
            try:
                res = await call(client, model, system, user, max_tokens)
            except httpx.TimeoutException:
                res = {"status": "timeout", "latency": TIMEOUT}
            except Exception as e:
                res = {"status": "error", "error": f"{type(e).__name__}: {e}", "latency": 0}
            attempts.append(res)
            if res.get("status") == 200 and res.get("text"):
                break
            if res.get("status") in (429, 503, 500, 502, "timeout"):
                await asyncio.sleep(20 * (attempt + 1))
                continue
            break
        final = attempts[-1]
        path.write_text(json.dumps({"variant": variant, "model": model + os.environ.get("BENCH_TAG", ""), "chunk": chunk, "attempts": attempts,
                                    "system_chars": len(system), "user_chars": len(user)}, ensure_ascii=False, indent=1))
        print(f"{variant} {model} {chunk}: status={final.get('status')} {final.get('latency', 0):.1f}s "
              f"tries={len(attempts)} out={((final.get('usage') or {}).get('output'))} finish={final.get('finish')}", flush=True)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("variant")
    ap.add_argument("models")
    ap.add_argument("chunks")
    ap.add_argument("--parallel", type=int, default=1, help="requests in flight per model")
    args = ap.parse_args()
    cards = json.loads((HERE / "cards.json").read_text())
    async with httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT, connect=15)) as client:
        jobs = []
        for model in args.models.split(","):
            sem = asyncio.Semaphore(args.parallel)
            for chunk in args.chunks.split(","):
                jobs.append(run_one(client, args.variant, model, chunk, cards, sem))
        await asyncio.gather(*jobs)


if __name__ == "__main__":
    asyncio.run(main())
