"""The one mnemonic prompt: the card screen (one card) and batch jobs (several) both use it.

What it asks for, and why (sources in docs/design/0005-mnemonic-prompt.md):
- The kanji's real components, from the IDS data in kanji_data, are given to the model.
  Asked to decompose from memory, models invent parts (揃 came back as 扌 + 比; it is 扌 + 前),
  and a story built on the wrong parts teaches the wrong shape.
- The learner's own RTK keywords and stories are used as they are: the mnemonic should
  match how they already review the kanji.
- One scene where the parts act on each other: interaction between items is what makes
  imagery mnemonics work; oddness helps only when it makes the scene distinctive.
- The reading's sound-alike goes inside that scene (the keyword method's two links: sound
  to image, image to meaning), and the scene ends on the meaning.
- No filler: learners lose the meaning in mnemonics that are too elaborate.
"""
import json
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import kanjidic
from kanji_data import IDS_PLACEHOLDERS, IDSTree, get_kanji_ids_tree

STORY_LIMIT = 800  # characters of a personal kanji story sent per kanji (RTK stories are rarely longer)
NOTES_LIMIT = 600  # characters of the card's existing notes
MAX_CONFUSABLES = 4

# Meanings for component forms that aren't kanji on their own, using Remembering the Kanji's
# primitive names (so stories match the learner's RTK vocabulary). Components that are
# kanji are looked up in the learner's kanji deck instead.
PRIMITIVE_MEANINGS = {
    "扌": "fingers", "亻": "person", "氵": "water", "刂": "saber", "忄": "state of mind",
    "艹": "flowers", "辶": "road", "宀": "house", "冖": "crown", "礻": "altar", "衤": "cloak",
    "犭": "pack of wild dogs", "灬": "oven-fire", "疒": "sickness", "冫": "ice", "彳": "going",
    "攵": "taskmaster", "殳": "missile", "夂": "walking legs", "罒": "eye", "亠": "top hat",
    "丷": "animal horns", "勹": "bound up", "彡": "shape", "儿": "human legs", "廴": "stretch",
    "癶": "teepee", "爫": "vulture", "耂": "old man", "糹": "thread", "訁": "say", "飠": "food",
    "釒": "metal", "⺼": "flesh", "乚": "fishhook", "丶": "drop", "歹": "bones", "⺮": "bamboo",
    "𥫗": "bamboo", "隹": "turkey", "帚": "broom", "丨": "walking stick", "⺊": "magic wand",
}
LEFT_RIGHT_PRIMITIVES = {"阝": ("pinnacle", "city walls")}  # same shape, different meaning by side

# Rare forms that are a common kanji drawn differently: the learner knows them by that kanji's keyword.
VARIANTS = {"⺝": "月", "𧾷": "足", "户": "戸", "戶": "戸", "每": "毎", "覀": "西", "⺌": "小", "𤴓": "疋"}
# Rare parts the IDS data doesn't break down any further.
SPLITS = {"𡉅": "士冖", "𫷄": "廿巾", "𭷔": "刀牛", "𧈡": "叉虫", "𭤨": "方𠂉",
          "𢼸": "山一几攵", "𪑛": "山一黒攵"}  # 微 and 黴 (微 with 黒 for 几)
# Sent in place of a rare part that has no name: the learner can't read its character.
UNNAMED_PART = "?"
# The full kanji a part form comes from: a story may say 竹 for ⺮.
FULL_FORMS = {"⺮": "竹", "𥫗": "竹", "扌": "手", "氵": "水", "忄": "心", "亻": "人", "刂": "刀", "礻": "示",
              "衤": "衣", "犭": "犬", "灬": "火", "糹": "糸", "訁": "言", "飠": "食", "釒": "金", "⺼": "肉"}

# Section lengths. Asked for several cards at once, models write each one shorter than
# they would alone, so the targets are explicit; minimalist stays short on purpose.
FULL_LENGTHS = {
    "hook": "1 sentence, 15-30 words",
    "story": "4-5 sentences, 60-90 words",
    "phonetic": "1 sentence",
}
MINIMAL_LENGTHS = {"hook": "1 short sentence", "story": "1-2 sentences, under 30 words", "phonetic": "1 short sentence"}


# The meaning-first format ("v2", docs/design/0006-meaning-first-mnemonics.md): the word's
# meaning built from its kanji, a cue per kanji from the learner's own RTK story, one short
# scene, and readings anchored to words that share them. Sound-alikes only where nothing
# else predicts the reading.
MEANING_FIRST = "meaning"
MEANING_FIRST_SECTIONS = ("🧩 Meaning", "🔑 Kanji", "🎬 Scene", "🔊 Reading")


def is_meaning_first(style: Optional[str]) -> bool:
    return (style or "").lower() in (MEANING_FIRST, "meaning-first", "meaning_first", "v2")


def mnemonic_style_parts(style: str) -> Tuple[str, str, str]:
    """(mission, story heading, story description) for a mnemonic style (playful by default)."""
    style = (style or "").lower()
    if is_meaning_first(style):
        return (
            "You are a Japanese vocabulary coach for an adult English speaker who learned the kanji with Heisig's "
            "Remembering the Kanji (RTK). Their cards show the word inside a Japanese sentence; they must recall its "
            "meaning and reading. What they forget most is what each kanji means, so the mnemonic rehearses the kanji "
            "meanings and builds the word from them, in the learner's own RTK keywords and stories.",
            "### 🧩 Meaning",
            "[The word's meaning built from its kanji keywords]",
        )
    if style in ["historical", "etymology", "etymological"]:
        return (
            "You are a Japanese etymologist and kanji historian. Explain each kanji through the genuine "
            "historical origin of its components (pictographs, how the character evolved), as a memorable "
            "account of WHY it means what it does.",
            "### 🏛️ Etymological Synthesis Story",
            "[How the components' real origins add up to the meaning]",
        )
    if style == "cinematic":
        return (
            "You are a cinematic visual storyteller. Turn each word into one high-stakes movie moment, rich "
            "in sensory detail (colour, light, sound, texture), in which the kanji's components are the cast.",
            "### 🎬 Cinematic Synthesis Scene",
            "[One sensory movie moment in which the components act on each other and produce the meaning]",
        )
    if style == "minimalist":
        return (
            "You are a minimalist memory coach. Give the shortest associations that still link each "
            "component to the meaning and the reading, with nothing extra.",
            "### ⚡ Rapid Mnemonic Link",
            "[Rapid component-to-meaning bridge, e.g. 亻 (person) + 木 (tree) = a person leaning on a tree: rest]",
        )
    return (
        "You are a Japanese mnemonics coach and Remembering the Kanji (RTK) expert. Combine the learner's "
        "RTK keywords and their own kanji stories into one memorable mnemonic for the target word.",
        "### 🧠 RTK Synthesis Story",
        "[One vivid scene in which the components act on each other and produce the meaning]",
    )


# ---- what the model is told -------------------------------------------------------------

def rules(style: str, tone: str, persona: str) -> str:
    """Everything about writing a good mnemonic: the same for one card or many."""
    if is_meaning_first(style):
        return meaning_first_rules(tone, persona)
    mission, story_header, story_desc = mnemonic_style_parts(style)
    lengths = MINIMAL_LENGTHS if (style or "").lower() == "minimalist" else FULL_LENGTHS
    return "\n".join([
        mission,
        f"Learner background: {persona}",
        f"Tone: {tone}",
        "",
        "## How to build a mnemonic that sticks",
        "1. Use the real parts. Each kanji lists its `components`: build only on those. Never invent, swap or "
        "add a component. A kanji with no components is a primitive itself: use its keyword directly.",
        "2. Use the learner's words. Where a kanji or component has a `keyword`, use exactly that word: it is the "
        "word the learner reviews the kanji by. Build on the learner's `story` when there is one instead of "
        "replacing it; where their story names a part differently, use their name for it. A part with neither "
        "keyword nor `meaning`, or shown as \"?\" (a rare shape the learner can't read): name it as the learner's "
        "story does, or by what the shape looks like, never by the meaning of some unrelated character it happens "
        "to resemble, and write no character for it. Never write 'Unknown'.",
        "3. Make the parts interact. The components must DO something to each other in one concrete, visual "
        "scene, and that action must produce the word's meaning. Parts sitting side by side in a list don't stick. "
        "Odd or exaggerated is welcome when it makes the scene distinctive, but a clear interaction matters more.",
        "4. Put the sound in the scene. Choose an English sound-alike for the reading (e.g. やすむ → 'yes, moo') and "
        "say it inside the story itself, so the reading and the meaning are one memory, not a separate gag. It must "
        "be real English words that sound like the reading, never just the romaji: every syllable belongs to an "
        "English word or name ('Hon, bye!' for はんばい, not 'han-bye'). After the sound-alike, give the reading in "
        "kana, as in 'yes, moo' (やすむ), never the word's kanji.",
        "5. Land on the meaning. The scene's last beat shows or says the word's actual English meaning.",
        "6. No filler. Every sentence must carry a component, the meaning or the reading. Write each kanji or "
        "component character next to its keyword, e.g. 扌 (fingers) + 前 (in front), and only next to its own "
        "keyword. Use no kanji other than those in `kanji`, `components` and `confusables`.",
        "7. Multi-kanji words: give each kanji its own parts, then join the kanji in the same scene.",
        "8. `existing_notes` are the learner's own notes on the card: use them for context (a nuance, a "
        "confusion they noted), don't copy them. Follow a `hint` from the learner when there is one.",
        "",
        "## Vocabulary cards: exactly these sections, in this order",
        f"### 🎯 TL;DR Hook\n[{lengths['hook']}: one image that joins the kanji into the meaning, with the reading's "
        "sound-alike. In a word of two or more kanji, use each kanji's keyword and leave their parts to the story; "
        "a one-kanji word uses its parts, e.g. for 休む: 'A 亻 (person) slumps against a 木 (tree) to rest, mumbling \"yes, moo\" "
        "(やすむ) like a sleepy cow.']",
        f"{story_header}\n{story_desc} [{lengths['story']}]",
        f"### 🔊 Phonetic Reading Link\n[{lengths['phonetic']}: the sound-alike and the moment in the story above where "
        "it is said; no new scene]",
        "### 🔍 Contrast & Disambiguation Hook\n[Only when `confusables` are listed: 1-3 sentences on the part, "
        "sound or nuance that tells this word apart from each one]",
        "",
        *GRAMMAR_SECTIONS,
    ])


GRAMMAR_SECTIONS = [
    "## Grammar cards (type \"grammar\"): exactly these sections",
    "A memory hook for the pattern: what it means, how it attaches, and the nuance that separates it from "
    "look-alike patterns. Don't decompose kanji.",
    "### 🎯 TL;DR Hook\n[1 sentence tying the pattern's sound or shape to its meaning]",
    "### 🎬 Scene\n[2-4 sentences, 40-80 words: a vivid scene that makes the meaning and nuance stick]",
    "### 🔧 Formation Cue\n[1 line, e.g. 'た-form + ばかり = the paint is still wet']",
    "### 🔍 Contrast & Disambiguation Hook\n[Only when `confusables` are listed: 1-3 sentences]",
    "",
    "Markdown with every ### heading exactly as above, each with its own content. No intro, no closing "
    "remarks, no 'Why this works' section.",
]


def meaning_first_rules(tone: str, persona: str) -> str:
    """The meaning-first format's rules: kanji meanings first, sound-alikes only where needed."""
    mission = mnemonic_style_parts(MEANING_FIRST)[0]
    return "\n".join([
        mission,
        f"Learner background: {persona}",
        f"Tone of the scene: {tone}",
        "",
        "## How to write it",
        "1. Use the learner's words. Each kanji's `keyword` is the word they review it by: use exactly that word. "
        "A kanji with a `meaning` and no `keyword` isn't in their RTK deck: use that meaning and mark it with * "
        "(睫 (eyelashes*)). Never call a kanji unknown, and never borrow the meaning of a look-alike.",
        "2. Use the real parts. A kanji's cue comes from the learner's `story` when there is one (keep their images; "
        "don't replace it with a new story), otherwise from its listed `components` acting on each other. Never "
        "invent, swap or add a component. A part shown as \"?\" is a rare shape: describe it by its look and write "
        "no character for it.",
        "3. Meaning first. Show how the kanji meanings add up to the word. When the word's meaning drifts from the "
        "literal sum (結構: tie + posture → well put together → \"fine; quite\"), name the step in a few words.",
        "4. Take the readings from `reading_parts`. They were worked out from a dictionary: keep their split and "
        "their type, and never call a reading irregular when its type says otherwise.",
        "   - \"on\": the kanji's Sino-Japanese reading, which comes back in other words. Anchor it with ONE other "
        "word that has the same kanji with the same reading: the first of `known_words` when listed (the learner "
        "already knows those), otherwise one common everyday word. Never the card's own word or a word containing "
        "it (not お留守 for 留守). If no common word shares the reading, write \"rare reading, mostly in this word\" "
        "instead. Write the anchor as word (kana). No sound-alike.",
        "   - \"kun\": the native Japanese word the kanji stands for. In a compound, name that word and its meaning "
        "(紙 がみ: かみ, paper, voiced). In a word of one kanji plus kana, where the reading is the word itself, add "
        "one short sound-alike as for \"special\", tied to the meaning.",
        "   - \"special\": a reading that belongs to this word only. This is where an English sound-alike earns its "
        "place: real English words or names covering every sound in order (けさ → \"Kay saw\", くや → \"coo, "
        "yeah\"), never syllables or romaji (not \"koo-yah\"), then the kana, tied to the scene or the meaning.",
        "   - `from` and `change` describe a sound change (けつ → けっ before こう, かみ → がみ): say it in a few words.",
        "5. Short. Every line carries a kanji meaning, the word's meaning or a reading. No filler.",
        "6. Write only kanji from `kanji`, `components`, `confusables` and the anchor words, each next to its own "
        "keyword or meaning.",
        "7. `existing_notes` are the learner's own notes on the card: use them for context, don't copy them. "
        "Follow a `hint` from the learner when there is one.",
        "",
        "## Vocabulary cards: exactly these sections, in this order",
        "### 🧩 Meaning\n[One line: each kanji as character (keyword) joined by +, then → the literal sense → the "
        "word's meaning, e.g. 自 (oneself) + 宅 (home) → one's own home. A one-kanji word: 話 (talk) + す → to talk.]",
        "### 🔑 Kanji\n[One bullet per kanji of the word, in order: \"- 結 **tie**: cue\". The cue is at most 12 "
        "words.]",
        "### 🎬 Scene\n[15-35 words: one concrete image in which the kanji, by keyword, act on each other, and that "
        "action produces the word's meaning. End on the meaning.]",
        "### 🔊 Reading\n[One bullet per entry of `reading_parts`, in order, e.g. \"- 結 けっ: on (けつ, cut short "
        "before こう), as in 結果 (けっか)\".]",
        "### 🔍 Contrast & Disambiguation Hook\n[Only when `confusables` are listed: 1-3 sentences on the kanji, "
        "sound or nuance that tells this word apart from each one]",
        "",
        *GRAMMAR_SECTIONS,
    ])


def single_card_instruction(style: str, tone: str, persona: str) -> str:
    return rules(style, tone, persona) + "\n\nReply with the mnemonic only."


# ---- what the model is given about a card -----------------------------------------------

def component_parts(kanji: str, _depth: int = 2) -> List[Tuple[str, Optional[str]]]:
    """A kanji's top-level components from its IDS, each with a meaning for shapes that
    aren't kanji on their own: 揃 → [("扌", "fingers"), ("前", None)]. Empty for primitives.

    A rare part the learner can't know by name is replaced by the common kanji it is a
    variant of (⺝ → 月), or by its own parts (売's 𡉅 → 士 + 冖), so every part can be
    named with a keyword."""
    tree = get_kanji_ids_tree(kanji)
    if tree.leaf is not None:
        return []
    parts: List[Tuple[str, Optional[str]]] = []
    for i, child in enumerate(tree.children):
        for char in _part_chars(child):
            if char == kanji or char in IDS_PLACEHOLDERS:
                continue
            meaning = PRIMITIVE_MEANINGS.get(char)
            if char in LEFT_RIGHT_PRIMITIVES and tree.op == "⿰":
                meaning = LEFT_RIGHT_PRIMITIVES[char][0 if i == 0 else 1]
            parts.extend(_nameable(char, meaning, _depth))
    return parts


def _nameable(char: str, meaning: Optional[str], depth: int) -> List[Tuple[str, Optional[str]]]:
    if meaning or _is_common(char):
        return [(char, meaning)]
    if char in VARIANTS:
        return [(VARIANTS[char], None)]
    if char in SPLITS:
        return [p for c in SPLITS[char] for p in _nameable(c, PRIMITIVE_MEANINGS.get(c), depth)]
    sub = component_parts(char, depth - 1) if depth > 0 else []
    if not sub or any(m is None and not _is_common(c) for c, m in sub):
        return [(char, None)]  # splitting it wouldn't give nameable parts either
    return sub


def _is_common(char: str) -> bool:
    """In JIS X 0208 (the ~6,000 kanji Japanese text uses): a character a kanji deck can have."""
    try:
        char.encode("shift_jis")
        return True
    except UnicodeEncodeError:
        return False


def _part_chars(node) -> List[str]:
    """A component as characters: itself, or (if Unicode has no single character for it)
    its own parts one level down."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, IDSTree) and node.leaf is not None:
        return [node.leaf] if node.leaf else []
    return [c if isinstance(c, str) else (c.leaf or c.to_string()) for c in node.children]


def component_chars(word: str) -> List[str]:
    """Every component character of the kanji in `word` (to look up the learner's keywords)."""
    chars = []
    for k in word or "":
        for part, _ in component_parts(k):
            if part not in chars:
                chars.append(part)
    return chars


def card_payload(card: Dict[str, Any]) -> Dict[str, Any]:
    """What the model sees for one card, for the card screen and batch jobs alike.

    `card` keys: vocabKanji, vocabFurigana, vocabDef, type ("vocab"/"grammar"), kanji (the
    learner's kanji-deck entries by character, components included where looked up), notes,
    hint, confusables."""
    out: Dict[str, Any] = {
        "word": card.get("vocabKanji", ""),
        "reading": plain(card.get("vocabFurigana", "")),
        "meaning": plain(card.get("vocabDef", ""))[:300],
    }
    grammar = card.get("type") == "grammar"
    if grammar:
        out["type"] = "grammar"
    else:
        details = card.get("kanji") or {}
        kanji = [_kanji_entry(k, details) for k in out["word"] if _is_kanji(k)]
        if kanji:
            out["kanji"] = kanji
        if card.get("readingParts"):  # meaning-first only: see kanjidic.reading_parts
            out["reading_parts"] = card["readingParts"]
    # Only the learner's own notes: a mnemonic generated earlier would be copied, mistakes included
    notes = plain(split_saved_mnemonics(card.get("notes", ""))[0])
    if notes:
        out["existing_notes"] = notes[:NOTES_LIMIT]
    if card.get("hint"):
        out["hint"] = plain(card["hint"])[:300]
    confusables = [_confusable(c) for c in (card.get("confusables") or [])[:MAX_CONFUSABLES]]
    if confusables:
        out["confusables"] = confusables
    return out


def _kanji_entry(k: str, details: Dict[str, Any]) -> Dict[str, Any]:
    entry: Dict[str, Any] = {"kanji": k}
    entry.update(_learner_words(details.get(k), with_story=True))
    if "keyword" not in entry and kanjidic.meaning(k):
        # Not in the learner's RTK deck (睫 in 睫毛): the dictionary meaning, so the model
        # doesn't guess one from the shape
        entry["meaning"] = kanjidic.meaning(k)
    parts = []
    for part, meaning in component_parts(k):
        p: Dict[str, Any] = {"part": part}
        p.update(_learner_words(details.get(part), with_story=False))
        if "keyword" not in p and meaning:
            p["meaning"] = meaning
        if len(p) == 1 and not _is_common(part):
            p["part"] = UNNAMED_PART  # its character would only be copied into the mnemonic
        parts.append(p)
    if parts:
        entry["components"] = parts
    return entry


def _learner_words(info: Optional[Dict[str, Any]], with_story: bool) -> Dict[str, str]:
    if not info or not info.get("found"):
        return {}
    keyword = plain(info.get("keyword") or "")
    if not keyword or keyword in ("Unknown", "Error", "None", "N/A"):
        return {}
    out = {"keyword": keyword}
    story = info.get("myStory") or info.get("koohiiStory1") or info.get("heisigStory")
    if with_story and story:
        out["story"] = plain(story)[:STORY_LIMIT]
    return out


def _confusable(c: Dict[str, Any]) -> Dict[str, str]:
    out = {"word": c.get("vocabKanji", ""), "reading": plain(c.get("vocabFurigana", "")),
           "meaning": plain(c.get("vocabDef", ""))[:120]}
    reasons = ", ".join(c.get("collisionReasons") or [])
    if reasons:
        out["why_confusable"] = reasons
    return out


# ---- checking what came back ------------------------------------------------------------

def check_mnemonic(text: str, payload: Dict[str, Any], style: str) -> List[str]:
    """What's wrong with a mnemonic, judged by what can be checked without a model: every
    section there with content, and no kanji that the card didn't give (an invented part).
    `payload` is card_payload's output for the card. Empty when nothing is wrong."""
    problems = []
    sections = _sections(text)
    meaning_first = is_meaning_first(style) and payload.get("type") != "grammar"
    if payload.get("type") == "grammar":
        wanted = ["TL;DR Hook", "Scene", "Formation Cue"]
    elif meaning_first:
        wanted = [s.split(" ", 1)[1] for s in MEANING_FIRST_SECTIONS]
    else:
        story_header = mnemonic_style_parts(style)[1].split(" ", 2)[-1]
        wanted = ["TL;DR Hook", story_header, "Phonetic Reading Link"]
    missing = [w for w in wanted if not any(w in heading and body for heading, body in sections)]
    if missing:
        problems.append("Missing or empty section(s): " + ", ".join(missing) + ".")
    if meaning_first:
        # Anchor words in the reading section may be any word; they are checked against the dictionary instead
        reading = "\n".join(body for heading, body in sections if "Reading" in heading)
        problems += (_anchor_problems(reading, payload) + _rare_reading_problems(reading, payload)
                     + _sound_alike_problems(reading))
        text = "".join(block for block in re.split(r"(?m)^(?=#{2,4} )", text)
                       if not (block.startswith("#") and "Reading" in block.split("\n", 1)[0]))
    given = set(_ideographs(json.dumps(payload, ensure_ascii=False)))
    for k in payload.get("word", ""):
        if _is_kanji(k):
            given |= _all_parts(k)
    given |= set(VARIANTS) | {FULL_FORMS[c] for c in given if c in FULL_FORMS}
    stray = [c for c in dict.fromkeys(_ideographs(text))
             if c not in given and unicodedata.normalize("NFKC", c) not in given]
    if stray:
        problems.append(f"It used kanji the card didn't give ({''.join(stray)}). Use only the listed kanji and "
                        "components, each next to its own keyword.")
    known = set(PRIMITIVE_MEANINGS) | set(FULL_FORMS) | set(LEFT_RIGHT_PRIMITIVES) | set(VARIANTS)
    rare = [c for c in dict.fromkeys(_ideographs(text)) if c not in stray and not _is_common(c) and c not in known]
    if rare:
        problems.append(f"It wrote rare characters the learner can't read ({''.join(rare)}). Describe those parts "
                        "in words instead.")
    return problems


_ANCHOR_WORD = re.compile(r"([㐀-鿿豈-﫿々]+[ぁ-ゖ]*)\s*[(（]\s*([ぁ-ゖー]+)\s*[)）]")


def _anchor_problems(reading_section: str, payload: Dict[str, Any]) -> List[str]:
    """Anchor words that read the card's kanji differently from this word: 留学 (りゅうがく)
    offered for the る of 留守 teaches the wrong reading. Words the dictionary can't split
    are let through."""
    wanted = {}
    for part in payload.get("reading_parts") or []:
        if part.get("type") in ("on", "kun") and len(part.get("kanji", "")) == 1:
            wanted.setdefault(part["kanji"], set()).add(part.get("from") or part["reading"])
    problems = []
    own = kanjidic.first_form(payload.get("word", ""))
    for word, reading in dict.fromkeys(_ANCHOR_WORD.findall(reading_section or "")):
        if own and own in word:
            problems.append(f"{word} ({reading}) is this card's own word: anchor a reading with a different word, "
                            "or say it is a rare reading.")
            continue
        for part in kanjidic.split_block(word, reading):
            expected = wanted.get(part["kanji"])
            if part["type"] == "special" or not expected:
                continue
            got = part.get("from") or part["reading"]
            if got not in expected:
                problems.append(f"{word} ({reading}) reads {part['kanji']} as {got}, but this word reads it "
                                f"{'/'.join(sorted(expected))}: anchor with a word that shares the reading.")
    return problems


# A reading-section bullet that calls its reading rare: "- 能 のう: rare reading, mostly in this word"
_RARE_READING_LINE = re.compile(r"(?m)^\s*[-*]\s*([㐀-鿿豈-﫿々])\s*([ぁ-ゖー]*)[^\n]*?\brare reading")
COMMON_KANJI_RANK = 2500  # KANJIDIC newspaper-frequency rank; the 2,500 most used kanji


def _rare_reading_problems(reading_section: str, payload: Dict[str, Any]) -> List[str]:
    """A common kanji's main on-reading called "rare" (能 のう, 更 こう). The model says that when
    the learner knows no word to anchor it with, but those readings come back in many words."""
    on_parts = {p["kanji"]: p.get("from") or p["reading"] for p in payload.get("reading_parts") or []
                if p.get("type") == "on" and len(p.get("kanji", "")) == 1}
    problems = []
    for k, _ in dict.fromkeys(_RARE_READING_LINE.findall(reading_section or "")):
        info = kanjidic.entry(k) or {}
        main = kanjidic.to_hiragana((info.get("on") or [""])[0].strip("-"))
        if k in on_parts and on_parts[k] == main and info.get("f") and info["f"] <= COMMON_KANJI_RANK:
            problems.append(f"{k} {main} is {k}'s main on-reading and comes back in many words, so it isn't rare: "
                            f"anchor it with one common everyday word that reads {k} as {main}.")
    return problems


# A sound-alike written as syllables: "koo-yah", "han-bye"
_SYLLABLE_SOUND_ALIKE = re.compile(r"[\"“]([^\"”]*\b[A-Za-z]{1,4}-[A-Za-z]{1,4}\b[^\"”]*)[\"”]")


def _sound_alike_problems(reading_section: str) -> List[str]:
    bad = [m for m in _SYLLABLE_SOUND_ALIKE.findall(reading_section or "")]
    if not bad:
        return []
    return [f"The sound-alike \"{bad[0]}\" is syllables, not English: use real English words or names that "
            "sound like the reading."]


def tidy_mnemonic(text: str, payload: Dict[str, Any]) -> str:
    """Drops a contrast section written for a card that listed no look-alikes (with nothing
    to contrast against, the model contrasts the word's own kanji with each other), and the
    "?" placeholder for a rare part where the model wrote it like a character."""
    # The placeholder for a rare part, copied as if it were its character: "sword (?)", "? (snare)"
    text = re.sub(r"\s*\(\?\)", "", text or "")
    text = re.sub(r"(?<![^\s(])\?\s*\(([A-Za-z][^)]*)\)", r"\1", text)
    if payload.get("confusables"):
        return text
    blocks = re.split(r"(?m)^(?=#{2,4} )", text)
    kept = [b for b in blocks if not (b.startswith("#") and "Contrast" in b.split("\n", 1)[0])]
    return "".join(kept).strip()


# Headings the app's mnemonics (this prompt and the older ones) start with.
_SAVED_MNEMONIC_START = re.compile(
    r"TL;DR(?:\s|&nbsp;|</?\w+[^>]*>)*Hook|🧩(?:\s|&nbsp;|</?\w+[^>]*>)*Meaning|RTK Synthesis|Etymological Synthesis|Cinematic Synthesis|"
    r"Rapid Mnemonic Link|Target Vocabulary|Vocabulary Breakdown|Here is your [^<\n]{0,80}mnemonic", re.I)
_BLOCK_START = re.compile(r"<(?:h[1-6]|p|div|li|ul|ol)\b[^>]*>|<br\s*/?>|<hr\s*/?>|\n", re.I)
_TRAILING_SEPARATORS = re.compile(r"(?:\s|&nbsp;|<br\s*/?>|<hr\s*/?>|<p>\s*</p>|<div>\s*</div>|-{3,}|<p>\s*-{3,}\s*</p>)+$", re.I)


def split_saved_mnemonics(notes: str) -> Tuple[str, str]:
    """(the learner's own notes, the generated mnemonic(s) after them) from a notes field.
    Mnemonics are appended to the notes, so everything from the first mnemonic heading
    on is generated; the text before it is kept. ("", "") parts when there is none."""
    notes = notes or ""
    found = _SAVED_MNEMONIC_START.search(notes)
    if not found:
        return notes, ""
    start = 0
    for m in _BLOCK_START.finditer(notes, 0, found.start()):
        start = m.end() if m.group(0).lower().startswith(("<br", "<hr", "\n")) else m.start()
    # A heading's markdown or emoji ("### 🎯 ", "## 1. ") before the marker belongs to it
    kept = _TRAILING_SEPARATORS.sub("", notes[:start])
    kept = re.sub(r"(?:<(?:h[1-6]|p|div|b|strong)[^>]*>\s*)+$", "", kept, flags=re.I)
    return _TRAILING_SEPARATORS.sub("", kept), notes[len(kept):].strip()


def has_meaning_first(notes: str) -> bool:
    """Whether the generated part of a notes field holds a meaning-first mnemonic."""
    return bool(re.search(r"🧩(?:\s|&nbsp;|</?\w+[^>]*>)*Meaning", split_saved_mnemonics(notes or "")[1]))


def _sections(text: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for block in re.split(r"(?m)^(?=#{2,4} )", text or ""):
        if block.startswith("#"):
            heading, _, body = block.partition("\n")
            out.append((heading, body.strip()))
    return out


def _all_parts(kanji: str) -> set:
    """Every part of a kanji at any depth (前 → 丷, 一, 月, 刂...): a story may go deeper than
    the top-level components, as long as the parts are really there."""
    seen: set = set()
    todo = [kanji]
    while todo:
        tree = get_kanji_ids_tree(todo.pop())
        stack = [tree]
        while stack:
            node = stack.pop()
            if isinstance(node, str):
                chars = [node]
            elif node.leaf is not None:
                chars = [node.leaf] if node.leaf else []
            else:
                stack.extend(node.children)
                continue
            for c in chars:
                if c not in seen and c not in IDS_PLACEHOLDERS:
                    seen.add(c)
                    todo.append(c)
    return seen


def _ideographs(text: str) -> List[str]:
    """Kanji and kanji parts (radical forms included) in `text`."""
    return [c for c in text if _is_kanji(c) or "⺀" <= c <= "⿟" or "𠀀" <= c <= "𯿿" or "𰀀" <= c <= "𲎯"]


def single_card_prompt(card: Dict[str, Any]) -> str:
    return "Card:\n" + json.dumps(card_payload(card), ensure_ascii=False, indent=1) + "\n\nWrite its mnemonic."


def _is_kanji(ch: str) -> bool:
    return "㐀" <= ch <= "鿿" or "豈" <= ch <= "﫿"

def plain(value: Optional[str]) -> str:
    """Field HTML to plain text for the prompt."""
    text = re.sub(r"<br\s*/?>", " ", str(value or ""), flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text.replace("&nbsp;", " ")).strip()
