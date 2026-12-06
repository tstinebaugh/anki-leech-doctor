"""Grades every saved reply against the mnemonic rules (docs/design/0005) and prints a table.

Per vocab mnemonic (each 0..1, averaged into `acc`):
  app       passes the app's own check_mnemonic (sections, no invented kanji, no rare chars)
  kw        each kanji's own learner keyword appears (rule 2)
  parts     each named component's keyword/meaning appears (rule 1: build on the real parts)
  labels    every "字 (name)" pair names the right thing (no mislabelled parts)
  sound     the reading in kana appears inside the story section (rule 4: sound in the scene)
  english   the sound-alike before "(reading)" is real English words, not romaji (rule 4)
  meaning   the story's last two sentences contain the English meaning (rule 5)
  length    story 50-100 words (asked 60-90)
  hook      multi-kanji words: the hook names every kanji by its keyword
Sentences (chunk D) are graded by the app's own sentence checks.
"""
import csv
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
import batch_prompts  # noqa: E402
import mnemonic_prompt  # noqa: E402
from gemini_client import clean_mnemonic_text  # noqa: E402

WORDS = {w.strip().lower() for w in open("/usr/share/dict/words")}
WORDS |= {"ok", "okay", "yo", "hey", "oh", "uh", "ah", "hmm", "wow", "yay", "nah", "ya", "yep", "nope", "bro", "dude",
          "gonna", "wanna", "selfie", "emoji", "wifi", "pizza", "taco", "sushi", "tofu", "ramen", "sake", "sumo", "tokyo",
          "ninja", "karate", "anime", "manga", "kimono", "samurai", "honda", "toyota", "subaru", "mazda", "nissan", "yamaha",
          "i'm", "it's", "let's", "don't", "can't", "you're", "we're", "that's", "he's", "she's", "who's", "what's", "isn't",
          "ain't", "y'all", "o'clock", "gotta", "lotta", "kinda", "sorta", "hippo", "mojo", "jedi", "nacho", "macho", "ego"}
STOP = {"the", "a", "an", "to", "of", "or", "and", "be", "in", "on", "for", "with", "one's", "something", "someone",
        "etc", "as", "at", "by", "is", "it", "that", "this", "very", "become", "get", "make", "do"}
HEPBURN = dict(zip(
    "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをんがぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽ",
    "a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no ha hi fu he ho ma mi mu me mo ya yu yo "
    "ra ri ru re ro wa o n ga gi gu ge go za ji zu ze zo da ji zu de do ba bi bu be bo pa pi pu pe po".split()))


def is_word(t):
    t = t.lower().replace("’", "'")
    if t in WORDS:
        return True
    stems = [t[:-2] if t.endswith("'s") else None, t[:-1] if t.endswith("s") else None,
             t[:-2] if t.endswith("es") else None, t[:-3] + "y" if t.endswith("ies") else None,
             t[:-2] if t.endswith("ed") else None, t[:-1] if t.endswith("ed") else None,
             t[:-3] if t.endswith("ing") else None, t[:-3] + "e" if t.endswith("ing") else None,
             t[:-2] if t.endswith("er") else None, t[:-2] if t.endswith("ly") else None]
    return any(x and x in WORDS for x in stems)


def kata_to_hira(s):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)


def _kana_only(text):
    return kata_to_hira("".join(c for c in text if "ぁ" <= c <= "ゖ" or "ァ" <= c <= "ヺ" or c == "ー"))


def readings(card):
    """Every acceptable kana reading: each alternative (抱[いだ]く/ 抱[だ]く, 吃驚[きっきょう、びっくり]),
    with and without a trailing (する)/(な), and the bracketed part alone (ご 馳走[ちそう] -> ちそう)."""
    text = mnemonic_prompt.plain(card.get("vocabFurigana", ""))
    text = re.sub(r"＜[^＞]*＞|<[^>]*>|\[\d+\]|[(（][^)）]*[)）]", "", text)
    out = []
    for piece in re.split(r"\s*[/／・]\s*", text):
        brackets = re.findall(r"\[×?([^\]]+)\]", piece)
        if len(brackets) == 1 and re.search(r"[、,]", brackets[0]):
            for alt in re.split(r"[、,]", brackets[0]):
                out.append(_kana_only(re.sub(r"[一-鿿々〆ヶ]+\[[^\]]*\]", alt, piece)))
        out.append(_kana_only(re.sub(r"[一-鿿々〆ヶ]+\[×?([^\]]+)\]", r"\1", piece)))
        if len(brackets) == 1 and piece.lstrip().startswith(("ご", "お", "御")):
            out.append(_kana_only(brackets[0]))
    return [r for r in dict.fromkeys(out) if r and not re.search(r"[、,]", r)]


def reading_kana(card):
    rs = readings(card)
    return rs[0] if rs else ""


def romaji(kana):
    out, i = "", 0
    while i < len(kana):
        c = kana[i]
        if c == "っ":
            nxt = HEPBURN.get(kana[i + 1:i + 2], "")
            out += nxt[:1]
        elif c in "ゃゅょ" and out:
            out = out[:-1] + {"ゃ": "ya", "ゅ": "yu", "ょ": "yo"}[c] if not out.endswith(("shi", "chi", "ji")) else \
                out[:-1] + {"ゃ": "a", "ゅ": "u", "ょ": "o"}[c]
        elif c == "ー":
            out += out[-1:] if out else ""
        else:
            out += HEPBURN.get(c, "")
        i += 1
    return out


_ENG_RULES = [("tion", "shon"), ("ee", "i"), ("ea", "i"), ("oo", "u"), ("ou", "au"), ("ay", "ei"), ("ey", "ei"),
              ("igh", "ai"), ("ph", "f"), ("ck", "k"), ("c(?=[eiy])", "s"), ("c", "k"), ("qu", "ku"), ("x", "ks"),
              ("y(?![aeiou])", "i"), ("w(?![aeiou])", "u"), ("l", "r"), ("v", "b"), ("th", "s")]


def _rough_sound(text):
    s = re.sub(r"[^a-z]", "", text.lower())
    for a, b in _ENG_RULES:
        s = re.sub(a, b, s)
    return re.sub(r"e$", "", re.sub(r"([a-z])\1+", r"\1", s))


def sound_coverage(alike, kana):
    """Share of the reading's romaji that the English sound-alike matches, in order (rough:
    English spelling is mapped to romaji-like letters). 'Scar, Ray, rue' for すかれる ~0.9,
    'motor' for もとめる ~0.5."""
    import difflib
    r = re.sub(r"([a-z])\1+", r"\1", romaji(kana))
    e = _rough_sound(alike)
    if not r or not e:
        return 0.0
    matched = sum(b.size for b in difflib.SequenceMatcher(None, r, e, autojunk=False).get_matching_blocks())
    return min(1.0, matched / len(r))


def section(text, name):
    for heading, body in mnemonic_prompt._sections(text):
        if name in heading:
            return body
    return ""


def names_for(payload):
    """{char: {names}} for every kanji and named component, plus (kanji keywords, component names)."""
    names = defaultdict(set)
    kanji_kw, comp = [], []
    for k in payload.get("kanji", []):
        if k.get("keyword"):
            names[k["kanji"]].add(k["keyword"].lower())
            kanji_kw.append(k["keyword"].lower())
        for p in k.get("components", []):
            nm = (p.get("keyword") or p.get("meaning") or "").lower()
            if nm and p["part"] != "?":
                names[p["part"]].add(nm)
                comp.append(nm)
    return names, kanji_kw, comp


def has(text, name):
    # Learner keywords like "turn into" or "pinnacle/city walls": any slash alternative counts
    return any(alt.strip() and alt.strip() in text for alt in re.split(r"[/;,]", name))


def grade_mnemonic(card, text):
    payload = mnemonic_prompt.card_payload(card)
    text = mnemonic_prompt.tidy_mnemonic(clean_mnemonic_text(text or ""), payload)
    low = text.lower()
    m = {}
    problems = mnemonic_prompt.check_mnemonic(text, payload, "playful")
    m["app"] = float(len(text) >= batch_prompts.MIN_MNEMONIC_CHARS and not problems)
    names, kanji_kw, comp = names_for(payload)
    m["kw"] = sum(has(low, k) for k in kanji_kw) / len(kanji_kw) if kanji_kw else 1.0
    m["parts"] = sum(has(low, c) for c in comp) / len(comp) if comp else 1.0
    good = bad = 0
    for ch, nm in names.items():
        for got in re.findall(re.escape(ch) + r"\s*[（(]([^)）]{1,60})[)）]", text):
            g = got.lower()
            if any(has(g, n) or g in n for n in nm):
                good += 1
            else:
                bad += 1
    m["labels"] = good / (good + bad) if good + bad else 1.0
    story = section(text, "Synthesis Story") or section(text, "Story")
    alts = readings(card)
    hira_story, hira_text = kata_to_hira(story), kata_to_hira(text)
    kana = next((r for r in alts if r in hira_text), alts[0] if alts else "")
    m["sound"] = float(any(r in hira_story for r in alts)) if alts else 1.0
    # sound-alike: quoted or plain words right before "(kana)"
    english = 0.0
    hits = []
    if kana:
        hits = re.findall(r"([\"“'‘]?[A-Za-z][A-Za-z ,!?.'’\-]{1,60}?[\"”'’!?]?)\s*[（(]\s*" + re.escape(kana), kata_to_hira(text))
        if hits:
            tokens = re.findall(r"[A-Za-z][A-Za-z'’]*", hits[0].replace("’", "'"))
            tokens = tokens[-6:]
            rom = romaji(kana)
            joined = "".join(t.lower() for t in tokens)
            ok = [is_word(t) or (t[0].isupper() and len(t) > 2) for t in tokens]
            english = float(bool(tokens) and all(ok) and joined != rom)
    m["english"] = english if kana else 1.0
    # one sound-alike per reading: distinct phrases written before any of the readings
    phrases = set()
    for r in alts:
        for h in re.findall(r"[\"“'‘]([A-Za-z][^\"”'’]{0,50}?)[\"”'’]?\s*[（(]\s*" + re.escape(r) + r"\s*[)）]", kata_to_hira(text)):
            phrases.add(re.sub(r"[^a-z]", "", h.lower()))
    # "hen, nah" and "It's a hen, nah" are the same sound-alike: keep phrases not inside another
    distinct = [ph for ph in phrases if ph and not any(ph != o and ph in o for o in phrases)]
    m["one_alike"] = float(len(distinct) <= max(1, len([r for r in alts if r in hira_text]))) if alts else 1.0
    # every bracketed kana reading in the text is one of the card's readings (or part of one)
    written = [w for w in re.findall(r"[（(]\s*([ぁ-ゖァ-ヺー]{2,})\s*[)）]", text)]
    m["reading_ok"] = float(all(any(kata_to_hira(w) in r for r in alts) for w in written)) if alts else 1.0
    if hits and kana:
        tokens = " ".join(re.findall(r"[A-Za-z]+", hits[0])[-6:])
        m["sound_cov"] = sound_coverage(tokens, kana)
    else:
        m["sound_cov"] = 0.0 if kana else 1.0
    meaning_words = [w for w in re.findall(r"[a-z]+", mnemonic_prompt.plain(card.get("vocabDef", "")).lower())
                     if len(w) >= 3 and w not in STOP]
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", story.strip()) if s]
    tail = " ".join(sentences[-2:]).lower()
    m["meaning"] = float(any(w[:5] in tail for w in meaning_words)) if meaning_words else 1.0
    n_words = len(re.findall(r"[A-Za-z']+", story))
    m["length"] = float(40 <= n_words <= 100)  # research: too elaborate loses the meaning; no ideal length
    hook = section(text, "TL;DR Hook").lower()
    m["hook"] = (sum(has(hook, k) for k in kanji_kw) / len(kanji_kw)) if len(kanji_kw) >= 2 else 1.0
    # multi-kanji hooks name the kanji, not every part (0005: a hook listing every part read as a garbled list)
    kanji_chars = {k["kanji"] for k in payload.get("kanji", [])}
    if len(kanji_kw) >= 2:
        hook_parts = {c for c in mnemonic_prompt._ideographs(section(text, "TL;DR Hook")) if c not in kanji_chars}
        m["hook_clean"] = float(len(hook_parts) <= 1)
    else:
        m["hook_clean"] = 1.0
    # the "?" placeholder for unnamed parts must never reach the learner
    m["no_leak"] = float(not re.search(r"\(\s*\?\s*\)|\?\s*part|\(the \?|\? \(", text))
    m["acc"] = sum(m.values()) / len(m)
    m["story_words"] = n_words
    m["problems"] = "; ".join(problems)
    return m, text


def main():
    cards = {c["id"]: c for c in json.loads((HERE / "cards.json").read_text())}
    rows, per = [], defaultdict(lambda: defaultdict(list))
    for path in sorted((HERE / "results").glob("*/*/*.json")):
        r = json.loads(path.read_text())
        key = (r["variant"], r["model"])
        att = r["attempts"]
        final = att[-1]
        per[key]["requests"].append(len(att))
        per[key]["ok_req"].append(float(final.get("status") == 200 and bool(final.get("text"))))
        if final.get("status") == 200:
            per[key]["latency"].append(final["latency"])
            per[key]["out_tok"].append((final.get("usage") or {}).get("output") or 0)
        group = [c for c in cards.values() if c["chunk"] == r["chunk"]]
        objs = {}
        for o in batch_prompts.parse_reply(final.get("text") or ""):
            try:
                objs.setdefault(int(o.get("id")), o)
            except (TypeError, ValueError):
                pass
        checked = batch_prompts.check_results(group, final.get("text") or "", style="playful")
        for c in group:
            o = objs.get(c["id"])
            per[key]["returned"].append(float(o is not None and bool(o.get("mnemonic"))))
            if o is None or not o.get("mnemonic"):
                m = {k: 0.0 for k in ("app", "kw", "parts", "labels", "sound", "english", "one_alike", "reading_ok", "sound_cov", "meaning", "length", "hook", "hook_clean", "no_leak", "acc")}
                m.update(story_words=0, problems="missing")
                text = ""
            else:
                m, text = grade_mnemonic(c, o["mnemonic"])
            for k in ("app", "kw", "parts", "labels", "sound", "english", "one_alike", "reading_ok", "sound_cov", "meaning", "length", "hook", "hook_clean", "no_leak", "acc"):
                per[key][k].append(m[k])
                per[key][f"{k}_{c['chunk']}"].append(m[k])
            per[key]["story_words"].append(m["story_words"])
            if "sentence" in c["needs"]:
                per[key]["sentence_ok"].append(float(checked[c["id"]]["sentence"] is not None))
            rows.append({"variant": r["variant"], "model": r["model"], "chunk": c["chunk"], "id": c["id"],
                         "word": c["vocabKanji"], **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in m.items()},
                         "mnemonic": text})
    with open(HERE / "graded.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    def avg(xs):
        return f"{statistics.mean(xs):.2f}" if xs else "  - "
    cols = ["acc", "app", "kw", "parts", "labels", "sound", "english", "one_alike", "reading_ok", "sound_cov", "meaning", "length", "hook", "hook_clean", "no_leak"]
    print(f"{'variant':4} {'model':40} {'req ok':>6} {'med s':>6} {'out tok':>7} {'cards':>5} " +
          " ".join(f"{c:>7}" for c in cols) + f" {'acc A/B':>7} {'acc C':>6} {'words':>5} {'sent':>5}")
    summary = []
    for (variant, model), d in sorted(per.items(), key=lambda kv: -statistics.mean(kv[1]["acc"] or [0])):
        ab = d["acc_A"] + d["acc_B"]
        line = (f"{variant:4} {model:40} {avg(d['ok_req']):>6} "
                f"{(f'{statistics.median(d['latency']):.0f}' if d['latency'] else '-'):>6} "
                f"{(f'{statistics.median(d['out_tok']):.0f}' if d['out_tok'] else '-'):>7} {avg(d['returned']):>5} " +
                " ".join(f"{avg(d[c]):>7}" for c in cols) +
                f" {avg(ab):>7} {avg(d['acc_C']):>6} {(f'{statistics.median(d['story_words']):.0f}'):>5} {avg(d['sentence_ok']):>5}")
        print(line)
        summary.append({"variant": variant, "model": model, **{c: statistics.mean(d[c]) for c in cols if d[c]},
                        "acc_AB": statistics.mean(ab) if ab else None, "acc_C": statistics.mean(d["acc_C"]) if d["acc_C"] else None,
                        "req_ok": statistics.mean(d["ok_req"]), "median_latency": statistics.median(d["latency"]) if d["latency"] else None,
                        "sentence_ok": statistics.mean(d["sentence_ok"]) if d["sentence_ok"] else None})
    (HERE / "summary.json").write_text(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
