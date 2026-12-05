"""One Gemini request for several cards: the prompt, and checking each card's answer.

Gemini's free tier limits requests per day, not cards, so a batch job (batch_jobs.py) asks
for 5-15 cards at once. Every card is checked on its own: a card whose mnemonic or sentence
is missing or badly formatted goes back in the queue (with what was wrong, so the next
request can fix it), and the rest of the chunk is kept.
"""
import json
from typing import Any, Dict, List

from furigana import clean_sentence_pair
import mnemonic_prompt
from gemini_client import clean_mnemonic_text, keep_target_bold, validate_persona_sentence

PARTS = ("mnemonic", "sentence")
MODES = {"both": PARTS, "mnemonic": ("mnemonic",), "sentence": ("sentence",)}
MIN_MNEMONIC_CHARS = 40

# Output tokens per part per card (a full playful mnemonic with emoji headings runs 250-400),
# plus headroom for thinking, which counts towards the same limit.
TOKENS_PER_PART = {"mnemonic": 1200, "sentence": 350}
THINKING_HEADROOM = 8192  # mnemonics are asked for with high thinking (gemini_client.THINK_HARDER_TASKS)
MAX_OUTPUT_TOKENS = 32768


def output_token_limit(cards: List[Dict[str, Any]]) -> int:
    needed = sum(TOKENS_PER_PART[p] for c in cards for p in c["needs"])
    return min(MAX_OUTPUT_TOKENS, THINKING_HEADROOM + needed)


def system_instruction(
    style: str, tone: str, persona: str, jlpt_level: str, personas: List[str], parts: List[str]
) -> str:
    """The card screen's mnemonic rules (mnemonic_prompt), plus the sentence task and the
    several-cards JSON reply around them."""
    general = not jlpt_level or jlpt_level.lower() == "general"
    level = "natural everyday conversational Japanese" if general else (
        f"JLPT {jlpt_level}: no grammar or kanji above JLPT {jlpt_level} in the surrounding words"
    )
    sections = [
        "You write Anki flashcard material for a Japanese learner, for SEVERAL cards in one reply.",
        "",
        "Each card lists what it `needs`: \"mnemonic\", \"sentence\" or both. Write only what a card needs.",
        "Cards with a `fix` field were answered before and failed checks: correct exactly those problems.",
        "Write every card as fully as if it were the only card in this request: never shorten a card to fit "
        "more in, and give the last card as much detail as the first.",
    ]
    if "mnemonic" in parts:
        sections += ["", "# MNEMONIC", mnemonic_prompt.rules(style, tone, persona)]
    else:
        sections += [f"Learner background: {persona}"]
    if "sentence" in parts:
        persona_list = "\n".join(f"- {p}" for p in personas) or "- Everyday life in Tokyo"
        sections += [
            "",
            "# EXAMPLE SENTENCE",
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
        "# REPLY FORMAT",
        "A JSON array with one object per card, in the order given:",
        '[{"id": <card id>, "mnemonic": "<markdown>", "sentence": {"theme_used": "", "sent_kanji": "", '
        '"sent_furigana": "", "sent_eng": "", "rationale": ""}}]',
        "Leave out the keys a card does not need. JSON only, no code fences.",
    ]
    return "\n".join(sections)


def card_payload(card: Dict[str, Any]) -> Dict[str, Any]:
    """What the model sees for one card: the card screen's card details (mnemonic_prompt),
    plus what batch requests need: the id, the parts to write and the current sentence."""
    shared = mnemonic_prompt.card_payload(card)
    out: Dict[str, Any] = {"id": card["id"], "needs": list(card["needs"]), **shared}
    if "mnemonic" not in card["needs"]:
        for key in ("kanji", "existing_notes", "confusables"):  # only matter for mnemonics
            out.pop(key, None)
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


def check_results(cards: List[Dict[str, Any]], raw: str, style: str = "playful") -> Dict[int, Dict[str, Any]]:
    """{card id: {"mnemonic": str|None, "sentence": dict|None, "errors": [...]}} for every card
    asked about. A part is set only when it passed the same checks as the single-card buttons.
    A mnemonic that fails mnemonic_prompt.check_mnemonic is still kept on a card's last try
    (`final`), so there is something to review."""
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
            payload = mnemonic_prompt.card_payload(card)
            text = mnemonic_prompt.tidy_mnemonic(clean_mnemonic_text(str(obj.get("mnemonic") or "")), payload)
            problems = mnemonic_prompt.check_mnemonic(text, payload, style)
            if len(text) < MIN_MNEMONIC_CHARS:
                result["errors"].append("The mnemonic was missing or too short.")
            elif problems and not card.get("final"):
                result["errors"] += [f"Mnemonic: {p}" for p in problems]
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


_plain = mnemonic_prompt.plain
