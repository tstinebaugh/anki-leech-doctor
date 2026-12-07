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
    if "mnemonic" in parts and _uses_rtk_sections(style):
        sections += ["", worked_examples()]
    elif "mnemonic" in parts and mnemonic_prompt.is_meaning_first(style):
        sections += ["", meaning_first_examples()]
    sections += [
        "",
        "# REPLY FORMAT",
        "A JSON array with one object per card, in the order given:",
        '[{"id": <card id>, "mnemonic": "<markdown>", "sentence": {"theme_used": "", "sent_kanji": "", '
        '"sent_furigana": "", "sent_eng": "", "rationale": ""}}]',
        "Leave out the keys a card does not need. JSON only, no code fences.",
    ]
    return "\n".join(sections)


# Worked examples, a checklist to run before replying, and what mattered most in reviewed
# output: prompt "V4" in docs/research/2026-12-06-mnemonic-model-prompt-benchmark.md. On 56
# held-out cards it raised Flash-Lite's rule score from 0.87 to 0.95. The examples use the RTK
# style's sections, so other styles (which have their own headings and lengths) go without.
_EXAMPLE_CARDS = [
    {"id": 901, "needs": ["mnemonic"], "word": "話す", "reading": "話[はな]す", "meaning": "to talk; to speak",
     "kanji": [{"kanji": "話", "keyword": "talk", "story": "A tongue that keeps saying things: that's talk.",
                "components": [{"part": "言", "keyword": "say"}, {"part": "舌", "keyword": "tongue"}]}]},
    {"id": 902, "needs": ["mnemonic"], "word": "教室", "reading": "教室[きょうしつ]", "meaning": "classroom",
     "kanji": [{"kanji": "教", "keyword": "teach",
                "components": [{"part": "孝", "keyword": "filial piety"}, {"part": "攵", "meaning": "taskmaster"}]},
               {"kanji": "室", "keyword": "room",
                "components": [{"part": "宀", "meaning": "house"}, {"part": "?"}]}]},
]
_EXAMPLE_REPLY = [
    {"id": 901, "mnemonic": (
        "### 🎯 TL;DR Hook\nA giant 舌 (tongue) licks every word you 言 (say) until your friend shouts "
        "\"Hannah, sue!\" (はなす) and you can finally talk.\n\n"
        "### 🧠 RTK Synthesis Story\nHannah opens her mouth to 言 (say) hello, but her huge 舌 (tongue) flops out "
        "first and wraps around each word before it escapes. Her lawyer friend slams the table and yells "
        "\"Hannah, sue!\" (はなす), so she sues her own tongue. The judge orders the 舌 (tongue) to let go of the "
        "words it grabbed. Freed at last, the words pour out and Hannah can 話 (talk): to talk, to speak.\n\n"
        "### 🔊 Phonetic Reading Link\n\"Hannah, sue!\" (はなす) is the lawyer's shout that makes the tongue release her words.")},
    {"id": 902, "mnemonic": (
        "### 🎯 TL;DR Hook\nThe 教 (teach) taskmaster shoves you into a 室 (room) and barks \"Cue! Oh, she sits!\" "
        "(きょうしつ): you're in the classroom.\n\n"
        "### 🧠 RTK Synthesis Story\nA son full of 孝 (filial piety) bows politely, and a 攵 (taskmaster) cracks "
        "a whip over his head until he will 教 (teach). The taskmaster marches him under the roof of a 宀 (house) "
        "and through an arrow-shaped doorway into one 室 (room) with a single empty chair. On cue the taskmaster "
        "yells \"Cue! Oh, she sits!\" (きょうしつ) and a pupil drops into the chair. The lesson starts: this room "
        "is a classroom.\n\n"
        "### 🔊 Phonetic Reading Link\n\"Cue! Oh, she sits!\" (きょうしつ) is the taskmaster's cue as the pupil takes the chair.")},
]
_CHECKLIST = """# BEFORE YOU REPLY, check every card and fix any that fails:
1. Every character in the mnemonic is the card's own kanji or one of its listed components, and each is followed by its own keyword/meaning in brackets, spelled exactly as given.
2. Every listed component of every kanji appears in the story.
3. No "?" and no character is written for unnamed parts.
4. The sound-alike is English words (not romaji) and is followed by the reading in kana.
5. The last sentence of the story states the English meaning.
6. The story is 60-90 words; the hook 15-30 words.
7. The three sections are present with their exact headings.
8. Multi-kanji words: the hook names only the word's kanji, no components.
9. In the story, one part acts on another and that action causes the meaning."""
_EMPHASIS = """# WHAT MATTERS MOST (from reviewing earlier output)
- Cause and effect, not a list. Weak: "A woman and a child are there; everyone likes her." Strong: "The 女 (woman) scoops up the 子 (child) and hugs it so tightly that everyone watching melts: she is liked." One part DOES something to another, and that action is WHY the meaning happens.
- One sound-alike per reading, covering every mora in order (すかれる = su-ka-re-ru: "Scar, Ray, rue!" not "Sue, car"). Two to four ordinary English words. No hyphenated syllables, no romaji, no made-up spellings.
- A word of two or more kanji: the hook names only the word's kanji with their keywords, never their components.
- An unnamed part ("?") is described in words (its look, or the learner's story); never write "?" or "the ? part".
- Each sentence moves the scene forward; drop scenery that carries no part, sound or meaning."""


def _uses_rtk_sections(style: str) -> bool:
    return mnemonic_prompt.mnemonic_style_parts(style)[1] == "### 🧠 RTK Synthesis Story"


def worked_examples() -> str:
    return "\n".join([
        "# WORKED EXAMPLES (illustrations only: never reuse their scenes or sound-alikes)",
        "Input:",
        json.dumps(_EXAMPLE_CARDS, ensure_ascii=False, indent=1),
        "Reply:",
        json.dumps(_EXAMPLE_REPLY, ensure_ascii=False, indent=1),
        "Note how: every part is written as character + (exact keyword or meaning); the \"?\" part of 室 is "
        "described by its look (\"an arrow-shaped doorway\") with no character; the parts act on each other; the "
        "sound-alike is real English words followed by the kana; the story ends on the meaning; the hook of the "
        "two-kanji word joins the kanji by keyword only.",
        "",
        _CHECKLIST,
        "",
        _EMPHASIS,
    ])


# The meaning-first format's examples: one word whose readings are regular (anchored to known
# words, with their sound changes), one whose reading is special to the word. Neither is in
# the benchmark's card sets.
_MEANING_FIRST_CARDS = [
    {"id": 903, "needs": ["mnemonic"], "word": "出発", "reading": "出発[しゅっぱつ]", "meaning": "departure",
     "kanji": [{"kanji": "出", "keyword": "exit",
                "story": "Two mountains stacked on top of each other: to exit the valley you climb over both.",
                "components": [{"part": "?"}, {"part": "?"}]},
               {"kanji": "発", "keyword": "discharge",
                "components": [{"part": "癶", "meaning": "teepee"}, {"part": "一", "keyword": "one"}, {"part": "?"}]}],
     "reading_parts": [
         {"kanji": "出", "reading": "しゅっ", "type": "on", "from": "しゅつ", "change": "small っ",
          "known_words": ["出席 (しゅっせき)", "出張 (しゅっちょう)"]},
         {"kanji": "発", "reading": "ぱつ", "type": "on", "from": "はつ", "change": "p-sound",
          "known_words": ["発音 (はつおん)"]}]},
    {"id": 904, "needs": ["mnemonic"], "word": "今朝", "reading": "今朝[けさ]", "meaning": "this morning",
     "kanji": [{"kanji": "今", "keyword": "now", "story": "A person under a roof holding up one finger: wait, now!",
                "components": [{"part": "人", "keyword": "person"}, {"part": "一", "keyword": "one"}, {"part": "?"}]},
               {"kanji": "朝", "keyword": "morning",
                "story": "The sun rises through the mist while the moon is still in the sky: morning.",
                "components": [{"part": "?"}, {"part": "月", "keyword": "month"}]}],
     "reading_parts": [{"kanji": "今朝", "reading": "けさ", "type": "special"}]},
]
_MEANING_FIRST_REPLY = [
    {"id": 903, "mnemonic": (
        "### 🧩 Meaning\n出 (exit) + 発 (discharge) → exit with a bang → departure\n\n"
        "### 🔑 Kanji\n- 出 **exit**: climb over the two stacked mountains to exit the valley\n"
        "- 発 **discharge**: a slingshot under the 癶 (teepee) fires 一 (one) shot\n\n"
        "### 🎬 Scene\nYou 出 (exit) the station gate as the starter's pistol lets off its 発 (discharge) behind "
        "you, and the whole platform surges after you: departure.\n\n"
        "### 🔊 Reading\n- 出 しゅっ: on (しゅつ, cut short before ぱ), as in 出席 (しゅっせき)\n"
        "- 発 ぱつ: on (はつ, turned to p after っ), as in 発音 (はつおん)")},
    {"id": 904, "mnemonic": (
        "### 🧩 Meaning\n今 (now) + 朝 (morning) → the morning that is now → this morning\n\n"
        "### 🔑 Kanji\n- 今 **now**: a person under a roof holds up one finger: now!\n"
        "- 朝 **morning**: the sun climbs through mist while the moon is still up\n\n"
        "### 🎬 Scene\nThe 朝 (morning) moon is still fading when your alarm shouts 今 (now!): it's happening "
        "this very morning.\n\n"
        "### 🔊 Reading\n- 今朝 けさ: special to this word: \"Kay saw\" (けさ) the moon fade this morning")},
]
_MEANING_FIRST_CHECKLIST = """# BEFORE YOU REPLY, check every card and fix any that fails:
1. The sections 🧩 Meaning, 🔑 Kanji, 🎬 Scene and 🔊 Reading are there, in that order, with those exact headings.
2. The Meaning line names every kanji of the word with its exact keyword (or its meaning plus * when it has no keyword), then shows the step to the word's meaning.
3. One 🔑 bullet per kanji, the cue at most 12 words, built on the learner's story when there is one.
4. One 🔊 bullet per `reading_parts` entry, with the same split and type. "on" parts: one anchor word with the same kanji and reading (the first of `known_words` when listed), no sound-alike. "special" parts: an English sound-alike of real words, then the kana.
5. The Scene is 15-35 words and its last words state the word's meaning.
6. No "?" and no character for unnamed parts; kanji only from the card, its components, confusables and the anchor words."""


def meaning_first_examples() -> str:
    return "\n".join([
        "# WORKED EXAMPLES (illustrations only: never reuse their scenes, cues or sound-alikes)",
        "Input:",
        json.dumps(_MEANING_FIRST_CARDS, ensure_ascii=False, indent=1),
        "Reply:",
        json.dumps(_MEANING_FIRST_REPLY, ensure_ascii=False, indent=1),
        "Note how: the Meaning line is built from the keywords; 出's cue compresses the learner's own story instead of "
        "using its unnamed parts; 発 has no story, so its cue uses its components; the on-readings are anchored to the "
        "first known word and their sound changes are named; only the special reading けさ gets a sound-alike.",
        "",
        _MEANING_FIRST_CHECKLIST,
    ])


def card_payload(card: Dict[str, Any]) -> Dict[str, Any]:
    """What the model sees for one card: the card screen's card details (mnemonic_prompt),
    plus what batch requests need: the id, the parts to write and the current sentence."""
    shared = mnemonic_prompt.card_payload(card)
    out: Dict[str, Any] = {"id": card["id"], "needs": list(card["needs"]), **shared}
    if "mnemonic" not in card["needs"]:
        for key in ("kanji", "existing_notes", "confusables", "reading_parts"):  # only matter for mnemonics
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
