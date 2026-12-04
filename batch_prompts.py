"""One Gemini request for several cards: the prompt, and checking each card's answer.

Gemini's free tier limits requests per day, not cards, so a batch job (batch_jobs.py) asks
for 5-15 cards at once. Every card is checked on its own: a card whose mnemonic or sentence
is missing or badly formatted goes back in the queue (with what was wrong, so the next
request can fix it), and the rest of the chunk is kept.
"""
import json
import re
from typing import Any, Dict, List, Optional

from furigana import clean_sentence_pair
from gemini_client import clean_mnemonic_text, keep_target_bold, mnemonic_style_parts, validate_persona_sentence

PARTS = ("mnemonic", "sentence")
MODES = {"both": PARTS, "mnemonic": ("mnemonic",), "sentence": ("sentence",)}
STORY_LIMIT = 800  # characters of a personal kanji story sent per kanji (RTK stories are rarely longer)
NOTES_LIMIT = 600  # characters of the card's existing notes sent for a mnemonic
MIN_MNEMONIC_CHARS = 40

# Output tokens per part per card (a full playful mnemonic with emoji headings runs 250-400),
# plus headroom for thinking, which counts towards the same limit.
TOKENS_PER_PART = {"mnemonic": 1200, "sentence": 350}

# Asked for several cards at once, models write each card shorter than they would on its own:
# a median story of 30 words, against 72 (middle half 62-81) and a 26-word hook for mnemonics
# made one at a time in gemini_client. Asked for 60-100 words they still wrote ~47, so the
# targets aim above the single-card numbers, with a floor. Minimalist stays short.
FULL_LENGTHS = {
    "hook": "1 sentence, 20-30 words",
    "story": "4-6 sentences, 80-110 words, never under 70",
    "phonetic": "1-2 sentences, 15-30 words",
}
MINIMAL_LENGTHS = {"hook": "1 short sentence", "story": "1-2 sentences, under 30 words", "phonetic": "1 short sentence"}
THINKING_HEADROOM = 4096
MAX_OUTPUT_TOKENS = 32768


def output_token_limit(cards: List[Dict[str, Any]]) -> int:
    needed = sum(TOKENS_PER_PART[p] for c in cards for p in c["needs"])
    return min(MAX_OUTPUT_TOKENS, THINKING_HEADROOM + needed)


def system_instruction(
    style: str, tone: str, persona: str, jlpt_level: str, personas: List[str], parts: List[str]
) -> str:
    general = not jlpt_level or jlpt_level.lower() == "general"
    level = "natural everyday conversational Japanese" if general else (
        f"JLPT {jlpt_level}: no grammar or kanji above JLPT {jlpt_level} in the surrounding words"
    )
    mission, story_header, story_desc = mnemonic_style_parts(style)
    lengths = MINIMAL_LENGTHS if (style or "").lower() == "minimalist" else FULL_LENGTHS
    sections = [
        "You write Anki flashcard material for a Japanese learner, for SEVERAL cards in one reply.",
        f"Learner background: {persona}",
        "",
        "Each card lists what it `needs`: \"mnemonic\", \"sentence\" or both. Write only what a card needs.",
        "Cards with a `fix` field were answered before and failed checks: correct exactly those problems.",
        "Write every card as fully as if it were the only card in this request: never shorten a card to fit "
        "more in, and give the last card as much detail as the first.",
    ]
    if "mnemonic" in parts:
        sections += [
            "",
            "## MNEMONIC (vocabulary cards)",
            mission,
            "Rules:",
            "- Kanji the learner has a story for: build on their keyword and story. Kanji without one: decompose "
            "into standard radicals/primitives on the fly (never write 'Unknown').",
            "- Always write the kanji character next to its keyword, e.g. 魔 (witch) + 邪 (wicked).",
            "- `existing_notes` are the learner's own notes on the card: use them for context (a nuance, a "
            "confusion they noted), but don't copy them.",
            "- No intro or outro lines, no 'Why this works' section.",
            f"- Tone: {tone}",
            "Markdown, exactly these sections in this order:",
            f"### 🎯 TL;DR Hook\n[{lengths['hook']}: kanji + keywords, reading pun, meaning]",
            f"{story_header}\n{story_desc} [{lengths['story']}]",
            f"### 🔊 Phonetic Reading Link\n[{lengths['phonetic']}: English sound-alike pun connecting the kana "
            "reading to the scene]",
            "",
            "## MNEMONIC (grammar cards, type \"grammar\")",
            "A memory hook for the grammar pattern; do not decompose kanji. Sections:",
            "### 🎯 TL;DR Hook\n[1 sentence]\n### 🎬 Scene\n[2-4 sentences, 40-80 words]\n### 🔧 Formation Cue\n[1 line]",
        ]
    if "sentence" in parts:
        persona_list = "\n".join(f"- {p}" for p in personas) or "- Everyday life in Tokyo"
        sections += [
            "",
            "## EXAMPLE SENTENCE",
            f"Difficulty: {level}. Short and punchy (12-25 characters), no rare kanji around the target word.",
            "Pick whichever interest below gives the most natural, vivid, memorable scene for that word:",
            persona_list,
            "Fields:",
            "- theme_used: the interest you picked, with an emoji",
            "- sent_kanji: the sentence with NO readings at all (no [..], no ruby), target word wrapped in <b>..</b>",
            "- sent_furigana: the same sentence with a [reading] after EVERY kanji word and a space before each "
            "kanji block, target inside <b>..</b>, e.g. ' 来週[らいしゅう]の<b> 会議[かいぎ]</b>に 出[で]ます。'",
            "- sent_eng: natural English translation",
            "- rationale: one sentence on why this scene makes the word stick",
            "Grammar cards: use the pattern naturally and bold the whole conjugated chunk (no 〜 symbol).",
        ]
    sections += [
        "",
        "## REPLY FORMAT",
        "A JSON array with one object per card, in the order given:",
        '[{"id": <card id>, "mnemonic": "<markdown>", "sentence": {"theme_used": "", "sent_kanji": "", '
        '"sent_furigana": "", "sent_eng": "", "rationale": ""}}]',
        "Leave out the keys a card does not need. JSON only, no code fences.",
    ]
    return "\n".join(sections)


def card_payload(card: Dict[str, Any]) -> Dict[str, Any]:
    """What the model sees for one card: only the fields that help, trimmed."""
    out: Dict[str, Any] = {
        "id": card["id"],
        "needs": list(card["needs"]),
        "word": card.get("vocabKanji", ""),
        "reading": _plain(card.get("vocabFurigana", "")),
        "meaning": _plain(card.get("vocabDef", ""))[:300],
    }
    if card.get("type") == "grammar":
        out["type"] = "grammar"
    if "mnemonic" in card["needs"]:
        kanji = []
        for k, info in (card.get("kanji") or {}).items():
            entry = {"kanji": k}
            if info and info.get("found") and info.get("keyword"):
                entry["keyword"] = _plain(info["keyword"])
                story = info.get("myStory") or info.get("koohiiStory1") or info.get("heisigStory")
                if story:
                    entry["story"] = _plain(story)[:STORY_LIMIT]
            kanji.append(entry)
        if kanji:
            out["kanji"] = kanji
        notes = _plain(card.get("notes", ""))
        if notes:
            out["existing_notes"] = notes[:NOTES_LIMIT]
    if "sentence" in card["needs"] and card.get("sentKanji"):
        out["current_sentence"] = _plain(card["sentKanji"])[:200]
    if card.get("fix"):
        out["fix"] = card["fix"]
    return out


def user_prompt(cards: List[Dict[str, Any]]) -> str:
    payload = [card_payload(c) for c in cards]
    return f"Cards ({len(payload)}):\n" + json.dumps(payload, ensure_ascii=False, indent=1)


def parse_reply(raw: str) -> List[Dict[str, Any]]:
    """The card objects in a reply. A reply cut off mid-way (output limit reached) still
    yields every object that was complete, so one long card doesn't lose the whole chunk."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return _salvage_objects(text)
    if isinstance(data, dict):
        for key in ("cards", "results", "items"):
            if isinstance(data.get(key), list):
                return [d for d in data[key] if isinstance(d, dict)]
        return [data]
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def _salvage_objects(text: str) -> List[Dict[str, Any]]:
    start = text.find("[")
    if start < 0:
        return []
    decoder = json.JSONDecoder()
    objects, pos = [], start + 1
    while pos < len(text):
        while pos < len(text) and text[pos] in " \t\r\n,":
            pos += 1
        if pos >= len(text) or text[pos] == "]":
            break
        try:
            obj, pos = decoder.raw_decode(text, pos)
        except json.JSONDecodeError:
            break
        if isinstance(obj, dict):
            objects.append(obj)
    return objects


def check_results(cards: List[Dict[str, Any]], raw: str) -> Dict[int, Dict[str, Any]]:
    """{card id: {"mnemonic": str|None, "sentence": dict|None, "errors": [...]}} for every card
    asked about. A part is set only when it passed the same checks as the single-card buttons."""
    by_id: Dict[int, Dict[str, Any]] = {}
    for obj in parse_reply(raw):
        try:
            by_id.setdefault(int(obj.get("id")), obj)
        except (TypeError, ValueError):
            continue

    results: Dict[int, Dict[str, Any]] = {}
    for card in cards:
        obj = by_id.get(card["id"])
        result: Dict[str, Any] = {"mnemonic": None, "sentence": None, "errors": []}
        results[card["id"]] = result
        if obj is None:
            result["errors"].append("The reply had no entry for this card.")
            continue
        if "mnemonic" in card["needs"]:
            text = clean_mnemonic_text(str(obj.get("mnemonic") or ""))
            if len(text) < MIN_MNEMONIC_CHARS:
                result["errors"].append("The mnemonic was missing or too short.")
            else:
                result["mnemonic"] = text
        if "sentence" in card["needs"]:
            sentence, errors = _check_sentence(obj.get("sentence"), card)
            result["sentence"] = sentence
            result["errors"] += errors
    return results


def _check_sentence(value: Any, card: Dict[str, Any]) -> tuple:
    if not isinstance(value, dict):
        return None, ["The example sentence was missing."]
    is_grammar = card.get("type") == "grammar"
    word = card.get("vocabKanji", "")
    furigana = str(value.get("sent_furigana", "") or "")
    if not is_grammar:
        furigana = keep_target_bold(furigana, word)
    parsed = dict(value)
    parsed["sent_kanji"], parsed["sent_furigana"] = clean_sentence_pair(str(value.get("sent_kanji", "") or ""), furigana)
    ok, errors = validate_persona_sentence(parsed, word, is_grammar=is_grammar)
    if not ok:
        return None, [f"Sentence: {e}" for e in errors]
    english = str(parsed.get("sent_eng", "") or "").strip()
    if not english:
        return None, ["Sentence: the English translation (sent_eng) was empty."]
    return {
        "themeUsed": str(parsed.get("theme_used", "") or "").strip(),
        "sentKanji": parsed["sent_kanji"],
        "sentFurigana": parsed["sent_furigana"],
        "sentEng": english,
        "rationale": str(parsed.get("rationale", "") or "").strip(),
    }, []


def _plain(value: Optional[str]) -> str:
    """Field HTML to plain text for the prompt."""
    text = re.sub(r"<br\s*/?>", " ", str(value or ""), flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text.replace("&nbsp;", " ")).strip()
