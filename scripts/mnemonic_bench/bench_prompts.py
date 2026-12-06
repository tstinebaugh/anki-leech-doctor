"""Three prompt versions for the batch mnemonic benchmark. Output sections and lengths are the
same in all three, so differences come from how the instructions are given, not what is asked.

V1  the app's current batch prompt (batch_prompts.system_instruction + user_prompt), unchanged.
V2  plan-then-write: tighter rules, and each card's JSON carries a `plan` the model fills
    before the mnemonic (parts with their exact keywords, the sound-alike, the one action).
V3  V1 + two complete worked examples in the reply format + a checklist to run before replying.
"""
import json
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
import batch_prompts  # noqa: E402

STYLE = "playful"
TONE = "Absurd, vivid, funny, and memorable with clear phonetic reading puns"
PERSONAS = ["Motorcycle Riding, Track Days & Garage Mechanics", "Tokyo Street Food, Izakayas & Nightlife",
            "Witty & Absurd Tokyo Comedy", "Fitness, Weightlifting & Gym Life",
            "Software Engineering, Debugging & Tech Life"]


def _sentence_and_format(parts, jlpt_level, reply_format):
    """The sentence task and reply format from the app's prompt, with the reply format swapped."""
    full = batch_prompts.system_instruction(STYLE, TONE, "", jlpt_level, PERSONAS, parts)
    sentence = ""
    if "# EXAMPLE SENTENCE" in full:
        sentence = "# EXAMPLE SENTENCE" + full.split("# EXAMPLE SENTENCE", 1)[1].split("# REPLY FORMAT", 1)[0]
    return sentence.rstrip() + "\n\n# REPLY FORMAT\n" + reply_format


# ---- V1 ---------------------------------------------------------------------------------

def v1(cards, jlpt_level):
    """The app's prompt before V4 was adopted (the app now includes V4's block itself)."""
    parts = [p for p in batch_prompts.PARTS if any(p in c["needs"] for c in cards)]
    system = batch_prompts.system_instruction(STYLE, TONE, "", jlpt_level, PERSONAS, parts)
    if hasattr(batch_prompts, "worked_examples"):
        system = system.replace("\n\n" + batch_prompts.worked_examples(), "")
    return system, batch_prompts.user_prompt(cards)


# ---- V2: plan then write ----------------------------------------------------------------

V2_RULES = """You are a Japanese mnemonics coach and Remembering the Kanji (RTK) expert. You write Anki mnemonics for SEVERAL cards in one reply.
Tone: Absurd, vivid, funny, and memorable with clear phonetic reading puns

Each card lists what it `needs`: "mnemonic", "sentence" or both. Write only what it needs. Give every card full length; never shorten later cards.

# MNEMONIC: hard rules (a mnemonic that breaks one is rejected)
R1 Parts: use ONLY the `components` listed under each kanji. A kanji with no components is used whole, by its keyword.
R2 Names: name every kanji and component with EXACTLY its `keyword` (else its `meaning`), written as character + (name), e.g. 扌 (fingers). A part shown as "?" has no character: describe it in words (from the learner's `story` if it names it, else by its shape) and write no character for it.
R3 No other kanji: no kanji may appear except the card's own kanji and listed components.
R4 Action: the parts DO something to each other in ONE concrete scene, and that action produces the meaning. No lists of parts.
R5 Sound: an English sound-alike of the whole reading made of real English words or names (never romaji), said inside the scene, followed by the reading in kana: "yes, moo" (やすむ).
R6 Meaning: the scene's last sentence states the word's English meaning.
R7 Learner first: build on the learner's `story` for each kanji where there is one; don't replace it. `existing_notes` are context only.
R8 Multi-kanji words: each kanji gets its own parts in the story; the hook joins the kanji by their keywords only.
R9 No filler: every sentence carries a component, the meaning or the reading.

# MNEMONIC: plan first
For each card, fill `plan` BEFORE writing `mnemonic`:
- plan.parts: every [character, name] pair you will use, copied from the card (use "?" with your description for unnamed parts)
- plan.sound_alike: the English sound-alike and the kana, e.g. "yes, moo (やすむ)"; check every syllable is a real English word
- plan.action: one line: who does what to whom, and how that gives the meaning
Then write `mnemonic` from the plan, as markdown with exactly these sections:
### 🎯 TL;DR Hook
[1 sentence, 15-30 words: one image joining the kanji into the meaning, with the sound-alike]
### 🧠 RTK Synthesis Story
[4-5 sentences, 60-90 words: the scene from plan.action, ending on the meaning]
### 🔊 Phonetic Reading Link
[1 sentence: the sound-alike and where in the story it is said]
Grammar cards (type "grammar") instead use: ### 🎯 TL;DR Hook, ### 🎬 Scene (40-80 words), ### 🔧 Formation Cue (1 line); no kanji parts, plan.parts = [].
No other sections, no intro, no closing remarks."""

V2_FORMAT = """A JSON array, one object per card in the order given:
[{"id": <card id>, "plan": {"parts": [["扌", "fingers"]], "sound_alike": "", "action": ""}, "mnemonic": "<markdown>", "sentence": {"theme_used": "", "sent_kanji": "", "sent_furigana": "", "sent_eng": "", "rationale": ""}}]
Leave out `plan` and `mnemonic` for a card that doesn't need a mnemonic, and `sentence` for one that doesn't need a sentence. JSON only, no code fences."""


def v2(cards, jlpt_level):
    parts = [p for p in batch_prompts.PARTS if any(p in c["needs"] for c in cards)]
    system = V2_RULES + "\n\n" + _sentence_and_format(parts, jlpt_level, V2_FORMAT)
    return system, batch_prompts.user_prompt(cards)


# ---- V3: worked examples + checklist ----------------------------------------------------

EXAMPLE_IN = [
    {"id": 901, "needs": ["mnemonic"], "word": "話す", "reading": "話[はな]す", "meaning": "to talk; to speak",
     "kanji": [{"kanji": "話", "keyword": "talk", "story": "A tongue that keeps saying things: that's talk.",
                "components": [{"part": "言", "keyword": "say"}, {"part": "舌", "keyword": "tongue"}]}]},
    {"id": 902, "needs": ["mnemonic"], "word": "教室", "reading": "教室[きょうしつ]", "meaning": "classroom",
     "kanji": [{"kanji": "教", "keyword": "teach",
                "components": [{"part": "孝", "keyword": "filial piety"}, {"part": "攵", "meaning": "taskmaster"}]},
               {"kanji": "室", "keyword": "room",
                "components": [{"part": "宀", "meaning": "house"}, {"part": "?"}]}]},
]
EXAMPLE_OUT = [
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

V3_CHECKLIST = """
# WORKED EXAMPLES (illustrations only: never reuse their scenes or sound-alikes)
Input:
{examples_in}
Reply:
{examples_out}
Note how: every part is written as character + (exact keyword or meaning); the "?" part of 室 is described by its look ("an arrow-shaped doorway") with no character; the parts act on each other; the sound-alike is real English words followed by the kana; the story ends on the meaning; the hook of the two-kanji word joins the kanji by keyword only.

# BEFORE YOU REPLY, check every card and fix any that fails:
1. Every character in the mnemonic is the card's own kanji or one of its listed components, and each is followed by its own keyword/meaning in brackets, spelled exactly as given.
2. Every listed component of every kanji appears in the story.
3. No "?" and no character is written for unnamed parts.
4. The sound-alike is English words (not romaji) and is followed by the reading in kana.
5. The last sentence of the story states the English meaning.
6. The story is 60-90 words; the hook 15-30 words.
7. The three sections are present with their exact headings."""


def v3(cards, jlpt_level):
    system, user = v1(cards, jlpt_level)
    extra = V3_CHECKLIST.format(
        examples_in=json.dumps(EXAMPLE_IN, ensure_ascii=False, indent=1),
        examples_out=json.dumps(EXAMPLE_OUT, ensure_ascii=False, indent=1),
    )
    head, fmt = system.split("# REPLY FORMAT", 1)
    return head.rstrip() + "\n" + extra + "\n\n# REPLY FORMAT" + fmt, user


VARIANTS = {"v1": v1, "v2": v2, "v3": v3}


# ---- V4: V3 + what the V1-V3 results showed was weakest ---------------------------------
# Graded and hand-read results: parts sit side by side instead of acting on each other,
# sound-alikes cover only part of the reading, multi-kanji hooks list every part, and the
# "?" placeholder leaks ("the ? part").

V4_EMPHASIS = """
# WHAT MATTERS MOST (from reviewing earlier output)
- Cause and effect, not a list. Weak: "A woman and a child are there; everyone likes her." Strong: "The 女 (woman) scoops up the 子 (child) and hugs it so tightly that everyone watching melts: she is liked." One part DOES something to another, and that action is WHY the meaning happens.
- One sound-alike per reading, covering every mora in order (すかれる = su-ka-re-ru: "Scar, Ray, rue!" not "Sue, car"). Two to four ordinary English words. No hyphenated syllables, no romaji, no made-up spellings.
- A word of two or more kanji: the hook names only the word's kanji with their keywords, never their components.
- An unnamed part ("?") is described in words (its look, or the learner's story); never write "?" or "the ? part".
- Each sentence moves the scene forward; drop scenery that carries no part, sound or meaning."""


def v4(cards, jlpt_level):
    system, user = v3(cards, jlpt_level)
    head, fmt = system.split("# REPLY FORMAT", 1)
    checklist_extra = ("\n8. Multi-kanji words: the hook names only the word's kanji, no components."
                       "\n9. In the story, one part acts on another and that action causes the meaning.")
    return head.rstrip() + checklist_extra + "\n" + V4_EMPHASIS + "\n\n# REPLY FORMAT" + fmt, user


VARIANTS["v4"] = v4


# ---- Round 2 (written after the judge-calibration showed only rules + blind human review are
# trustworthy; each tests one research idea, all on top of V4) ------------------------------

def _with_section(system, text, checklist_extra=""):
    head, fmt = system.split("# REPLY FORMAT", 1)
    return head.rstrip() + checklist_extra + "\n" + text + "\n\n# REPLY FORMAT" + fmt


# V5 lean: fewer words to read at review time; one image (concision / "nothing to wade through").
V5_LEAN = """
# LENGTH OVERRIDE
Shorter beats longer here: a learner rereads this story at every lapse. Story 3-4 sentences, 40-60 words; hook 12-25 words. Cut every detail that is not a part, the sound-alike or the meaning: no setting, no onlookers, no aftermath."""


def v5(cards, jlpt_level):
    system, user = v4(cards, jlpt_level)
    system = system.replace("The story is 60-90 words; the hook 15-30 words.", "The story is 40-60 words; the hook 12-25 words.")
    return _with_section(system, V5_LEAN), user


# V6 keyword method proper: the sound-alike is a picturable thing that acts in the scene
# (Atkinson & Raugh: the keyword image must INTERACT with the meaning, not be a caption).
V6_SOUND_THING = """
# THE SOUND-ALIKE IS A THING IN THE SCENE
Make the sound-alike something you can SEE: a person, object or creature named by English words that sound like the reading, and make it act in the scene or be acted on, so the action that produces the meaning involves it. A shouted catchphrase is the weakest form; use it only when no picturable sound-alike exists.
Weak: someone yells "Has, zoos!" while taking something off. Strong: you peel off your suffocating HAZmat SUit (はずす) the moment you step 外 (outside): to take off.
Weak: a crowd chants "Oh, go roo!" at a feast. Strong: a 大 (large) 者 (someone), a hungry ogre (おごる), slams gold on the table and pays for everyone: to treat."""


def v6(cards, jlpt_level):
    system, user = v4(cards, jlpt_level)
    extra = "\n10. The sound-alike is something seen in the scene that acts or is acted on, not only a line someone shouts."
    return _with_section(system, V6_SOUND_THING, extra), user


# V7 the learner's own voice: two of the learner's saved mnemonics as style anchors
# (Lee et al. 2025: grounding generation in the learner's own mnemonics). Words excluded from tests.
LEARNER_EXAMPLES = """外す (はずす, to take off): Step 外 (outside) and immediately take off your suffocating HAZmat SUit (はずす)! That evening air borders on magical once you step 外 (outside) the contaminated research bunker, but you can't feel a breeze until you rip the whole suit off your body and chuck it into the decontamination bin.
奢る (おごる, to treat someone): A 大 (large) 者 (someone), a giant green ogre (おごる), stomps into the restaurant, grabs the menu and pays the whole bill with gold coins to treat you and your friends."""
V7_VOICE = f"""
# THIS LEARNER'S OWN MNEMONICS (the style that works for them; match it, never reuse these words or scenes)
{LEARNER_EXAMPLES}
What they share: the sound-alike is a vivid English thing (a hazmat suit, an ogre) that does the meaning; pop-culture and everyday objects; short and punchy."""


def v7(cards, jlpt_level):
    system, user = v4(cards, jlpt_level)
    return _with_section(system, V7_VOICE), user


VARIANTS.update({"v5": v5, "v6": v6, "v7": v7})
LEARNER_EXAMPLE_WORDS = {"外す", "奢る"}
