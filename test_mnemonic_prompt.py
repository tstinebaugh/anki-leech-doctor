"""The shared mnemonic prompt: real kanji components, the learner's keywords, one set of rules."""
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import batch_prompts
import kanjidic
import mnemonic_prompt
from gemini_client import GeminiClient


def test_components_come_from_the_ids_data_not_the_model():
    assert mnemonic_prompt.component_parts("揃") == [("扌", "fingers"), ("前", None)]
    assert mnemonic_prompt.component_parts("日") == []  # a primitive itself
    # The same shape means different things on each side
    assert mnemonic_prompt.component_parts("陽")[0] == ("阝", "pinnacle")
    assert mnemonic_prompt.component_parts("部")[-1] == ("阝", "city walls")
    assert mnemonic_prompt.component_chars("揃う") == ["扌", "前"]


def test_rare_parts_become_parts_the_learner_can_name():
    # 売 is ⿱𡉅儿 in the data; 𡉅 is no kanji anyone has a keyword for
    assert mnemonic_prompt.component_parts("売") == [("士", None), ("冖", "crown"), ("儿", "human legs")]
    assert mnemonic_prompt.component_parts("路")[0] == ("足", None)  # 𧾷 is 足 drawn on the left
    assert mnemonic_prompt.component_parts("部")[:2] == [("立", None), ("口", None)]  # 咅 split
    # Kept whole when splitting wouldn't give nameable parts either
    assert mnemonic_prompt.component_parts("青")[0] == ("龶", None)


GOOD = ("### 🎯 TL;DR Hook\n扌 (fingers) line up 前 (in front).\n\n### 🧠 RTK Synthesis Story\nA story about 前 and 丷."
        "\n\n### 🔊 Phonetic Reading Link\n'So, row!' (そろう).")


def test_check_passes_a_complete_mnemonic_on_the_real_parts():
    payload = mnemonic_prompt.card_payload({"vocabKanji": "揃う", "vocabDef": "be complete", "kanji": {}})
    # 丷 is inside 前: going deeper than the listed parts is fine
    assert mnemonic_prompt.check_mnemonic(GOOD, payload, "playful") == []


def test_check_flags_invented_parts_and_missing_sections():
    payload = mnemonic_prompt.card_payload({"vocabKanji": "揃う", "vocabDef": "be complete", "kanji": {}})
    problems = mnemonic_prompt.check_mnemonic(GOOD.replace("前 (in front)", "比 (compare)"), payload, "playful")
    assert problems == ["It used kanji the card didn't give (比). Use only the listed kanji and components, "
                        "each next to its own keyword."]
    no_story = GOOD.replace("A story about 前 and 丷.", "")
    assert mnemonic_prompt.check_mnemonic(no_story, payload, "playful") == [
        "Missing or empty section(s): RTK Synthesis Story."]
    assert "Formation Cue" in mnemonic_prompt.check_mnemonic(GOOD, {"word": "〜ばかり", "type": "grammar"}, "playful")[0]


def test_a_contrast_section_without_look_alikes_is_dropped():
    contrast = GOOD + "\n\n### 🔍 Contrast & Disambiguation Hook\n扌 is about fingers, 前 is about the front."
    assert mnemonic_prompt.tidy_mnemonic(contrast, {"word": "揃う"}) == GOOD
    with_look_alikes = {"word": "揃う", "confusables": [{"word": "整う"}]}
    assert mnemonic_prompt.tidy_mnemonic(contrast, with_look_alikes) == contrast


def test_batch_asks_again_for_a_mnemonic_that_fails_the_check_and_keeps_the_last_try():
    bad = GOOD.replace("前 (in front)", "比 (compare)")
    card = {"id": 1, "needs": ["mnemonic"], "vocabKanji": "揃う", "vocabDef": "be complete"}
    reply = json.dumps([{"id": 1, "mnemonic": bad}], ensure_ascii=False)

    first = batch_prompts.check_results([card], reply)[1]
    assert first["mnemonic"] is None and first["errors"][0].startswith("Mnemonic: It used kanji")
    last = batch_prompts.check_results([{**card, "final": True}], reply)[1]
    assert last["mnemonic"] == bad and last["errors"] == []


def test_card_payload_prefers_the_learners_keywords():
    card = {
        "vocabKanji": "揃う", "vocabFurigana": "揃[そろ]う", "vocabDef": "to be complete; to be gathered",
        "kanji": {
            "揃": {"found": True, "keyword": "be in order", "myStory": "s" * 2000},
            "前": {"found": True, "keyword": "in front", "myStory": "not sent for a component"},
            "扌": {"found": False},
        },
        "notes": "Not <b>集まる</b>", "hint": "make it about motorcycles",
        "confusables": [{"vocabKanji": "整う", "vocabFurigana": "ととのう", "vocabDef": "to be in order",
                         "collisionReasons": ["Semantic overlap"]}] * 9,
    }
    payload = mnemonic_prompt.card_payload(card)

    entry = payload["kanji"][0]
    assert entry["kanji"] == "揃" and entry["keyword"] == "be in order"
    assert len(entry["story"]) == mnemonic_prompt.STORY_LIMIT
    assert entry["components"] == [{"part": "扌", "meaning": "fingers"}, {"part": "前", "keyword": "in front"}]
    assert payload["existing_notes"] == "Not 集まる"
    assert payload["hint"] == "make it about motorcycles"
    assert len(payload["confusables"]) == mnemonic_prompt.MAX_CONFUSABLES
    assert payload["confusables"][0]["why_confusable"] == "Semantic overlap"


def test_grammar_cards_get_no_kanji_breakdown():
    payload = mnemonic_prompt.card_payload({"vocabKanji": "〜たばかり", "vocabDef": "just did", "type": "grammar",
                                            "kanji": {"〜": {}}})
    assert payload["type"] == "grammar" and "kanji" not in payload


def test_lengths_follow_the_style():
    playful = mnemonic_prompt.rules("playful", "funny", "learner")
    for length in mnemonic_prompt.FULL_LENGTHS.values():
        assert length in playful
    minimal = mnemonic_prompt.rules("minimalist", "funny", "learner")
    assert mnemonic_prompt.MINIMAL_LENGTHS["story"] in minimal
    assert mnemonic_prompt.FULL_LENGTHS["story"] not in minimal


def test_card_screen_and_batch_send_the_same_rules_and_card_details():
    rules = mnemonic_prompt.rules("cinematic", "dry", "an engineer")
    assert rules in mnemonic_prompt.single_card_instruction("cinematic", "dry", "an engineer")
    assert rules in batch_prompts.system_instruction("cinematic", "dry", "an engineer", "N2", [], ["mnemonic"])

    card = {"vocabKanji": "揃う", "vocabFurigana": "そろう", "vocabDef": "be complete", "kanji": {}, "notes": "n"}
    single = json.loads(mnemonic_prompt.single_card_prompt(card).split("\n", 1)[1].rsplit("\n\n", 1)[0])
    batch = batch_prompts.card_payload({**card, "id": 1, "needs": ["mnemonic"]})
    assert {k: v for k, v in batch.items() if k not in ("id", "needs")} == single


@pytest.mark.anyio
async def test_generate_mnemonic_sends_the_shared_prompt():
    client = GeminiClient()
    client.config["apiKey"] = "fake-api-key"
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": "### 🎯 TL;DR Hook\nHook."}]}}]}
    with patch("httpx.AsyncClient.post", return_value=resp) as post:
        result = await client.generate_mnemonic("揃う", "そろう", "be complete", {"前": {"found": True, "keyword": "in front"}},
                                                mnemonic_style="playful", tone="dry")
    payload = post.call_args.kwargs["json"]
    assert mnemonic_prompt.rules("playful", "dry", client.persona) in payload["systemInstruction"]["parts"][0]["text"]
    assert '"keyword": "in front"' in payload["contents"][0]["parts"][0]["text"]
    assert result["mnemonic"].startswith("### 🎯 TL;DR Hook")


@pytest.mark.anyio
async def test_card_screen_asks_once_more_when_the_check_fails():
    client = GeminiClient()
    client.config["apiKey"] = "fake-api-key"
    replies = [GOOD.replace("前 (in front)", "比 (compare)"), GOOD]
    resp = MagicMock(status_code=200)
    resp.json.side_effect = lambda: {"candidates": [{"content": {"parts": [{"text": replies.pop(0)}]}}]}
    with patch("httpx.AsyncClient.post", return_value=resp) as post:
        result = await client.generate_mnemonic("揃う", "そろう", "be complete", {}, mnemonic_style="playful")
    assert post.call_count == 2
    retry = post.call_args.kwargs["json"]["contents"]
    assert retry[-1]["role"] == "user" and "比" in retry[-1]["parts"][0]["text"]
    assert result["mnemonic"] == GOOD


def test_endpoint_looks_up_keywords_for_the_components(monkeypatch):
    from fastapi.testclient import TestClient
    import app as app_module

    looked_up = []

    def stories(chars):
        looked_up.extend(chars)
        return {"前": {"found": True, "keyword": "in front"}}

    monkeypatch.setattr(app_module, "_kanji_stories", stories)
    gen = AsyncMock(return_value={"vocab": "揃う", "mnemonic": "m", "style": "playful"})
    monkeypatch.setattr(app_module.gemini, "generate_mnemonic", gen)
    body = {"vocabKanji": "揃う", "vocabFurigana": "そろう", "vocabDef": "be complete",
            "kanjiDetails": {"揃": {"found": True, "keyword": "be in order"}}, "confusableCards": []}

    assert TestClient(app_module.app).post("/api/generate-mnemonic", json=body).status_code == 200
    assert looked_up == ["扌", "前"]
    sent = gen.call_args.kwargs["kanji_details"]
    assert sent["前"]["keyword"] == "in front" and sent["揃"]["keyword"] == "be in order"


def test_kanji_lookup_ignores_cards_about_another_kanji():
    from anki_client import AnkiClient

    def card(kanji, keyword):
        return {"fields": {"kanji": {"value": kanji}, "keyword": {"value": keyword}}}

    def invoke(action, **params):
        if action == "findCards":
            # No card for 宀 itself; a plain search finds 窓, which mentions it
            return [] if '"kanji:' in params["query"] else [7]
        return [card("窓", "window")]

    anki = AnkiClient()
    with patch.object(anki, "invoke", side_effect=invoke):
        details = anki.get_kanji_details(["宀"], deck_name="Kanji")
    assert details["宀"]["found"] is False
    # So the part keeps its primitive name instead of "window"
    entry = mnemonic_prompt.card_payload({"vocabKanji": "字", "kanji": details})["kanji"][0]
    assert entry["components"][0] == {"part": "宀", "meaning": "house"}


def test_kanji_lookup_accepts_a_card_listing_variant_forms():
    from anki_client import AnkiClient

    card = {"fields": {"kanji": {"value": "剥・剝"}, "keyword": {"value": "peel off"}}}
    anki = AnkiClient()
    with patch.object(anki, "invoke", side_effect=lambda action, **p: [3] if action == "findCards" else [card]):
        assert anki.get_kanji_details(["剥"], deck_name="Kanji")["剥"]["keyword"] == "peel off"


def test_saved_mnemonics_are_split_from_the_learners_own_notes():
    split = mnemonic_prompt.split_saved_mnemonics
    html = "<p>JLPT Tango N3 item 0602<br>used as 優れている</p><hr><h3>🎯 TL;DR Hook</h3><p>Hook</p>"
    assert split(html) == ("<p>JLPT Tango N3 item 0602<br>used as 優れている</p>", "<hr><h3>🎯 TL;DR Hook</h3><p>Hook</p>")
    # Same paragraph, after a line break
    inline = "<p>JLPT Tango N4 item 0490<br><br>🎯 TL;DR Hook<br></p><p>Hook</p>"
    assert split(inline)[0] == "<p>JLPT Tango N4 item 0490"
    # Older formats: markdown, a bold TL;DR, numbered story headings
    md = "JLPT Tango N4 item 0519\n\n---\n\n### 1. The RTK Synthesis Story: Scandal\nStory"
    assert split(md) == ("JLPT Tango N4 item 0519", "---\n\n### 1. The RTK Synthesis Story: Scandal\nStory")
    assert split("item 0823\n\n---&nbsp;<div>🎯 <b>TL;DR</b> Hook\nHook</div>")[0] == "item 0823"
    assert split("<p>Just my own note.</p>") == ("<p>Just my own note.</p>", "")
    assert split("<h3>🎯 TL;DR Hook</h3><p>Hook</p>") == ("", "<h3>🎯 TL;DR Hook</h3><p>Hook</p>")


def test_the_model_sees_only_the_learners_own_notes_not_old_mnemonics():
    notes = "<p>JLPT Tango N3 item 0084</p><hr><h3>🎯 TL;DR Hook</h3><p>embrace (抱 (embrace)) extremedamn</p>"
    payload = mnemonic_prompt.card_payload({"vocabKanji": "抱く", "notes": notes, "kanji": {}})
    assert payload["existing_notes"] == "JLPT Tango N3 item 0084"


def test_check_flags_rare_characters_the_learner_cannot_read():
    payload = mnemonic_prompt.card_payload({"vocabKanji": "解く", "kanji": {}})
    text = GOOD.replace("扌 (fingers)", "𭷔 (dagger)")
    problems = mnemonic_prompt.check_mnemonic(text, {**payload, "kanji": [{"kanji": "解", "components": [{"part": "𭷔"}]}]},
                                              "playful")
    assert any("can't read (𭷔)" in p for p in problems)


def test_a_rare_part_with_no_name_is_sent_without_its_character():
    # 成 is 戊 + 𠃌; nobody has a keyword for 𠃌, and the model would copy it
    payload = mnemonic_prompt.card_payload({"vocabKanji": "成", "kanji": {}})
    assert payload["kanji"][0]["components"] == [{"part": "戊"}, {"part": "?"}]
    assert "𠃌" not in json.dumps(payload, ensure_ascii=False)
    # 黴 is 微 with 黒 for 几
    assert [p for p, _ in mnemonic_prompt.component_parts("黴")] == ["彳", "山", "一", "黒", "攵"]


def test_a_copied_placeholder_is_removed_but_real_questions_stay():
    tidy = mnemonic_prompt.tidy_mnemonic
    assert tidy("A bath for your ? (snare) and a sharp sword (?) here.", {}) == "A bath for your snare and a sharp sword here."
    assert tidy('You ask "full, sat, oh?" (ふるさと). Really? (本当)', {}) == 'You ask "full, sat, oh?" (ふるさと). Really? (本当)'


# ---- meaning-first ("v2") --------------------------------------------------------------------

V2 = ("### 🧩 Meaning\n結 (tie) + 構 (posture) → tied into shape → fine; quite\n\n"
      "### 🔑 Kanji\n- 結 **tie**: Spider-Man ties the wedding car\n- 構 **posture**: a tree with good posture\n\n"
      "### 🎬 Scene\nYou 結 (tie) your 構 (posture) straight and the host beams: quite fine.\n\n"
      "### 🔊 Reading\n- 結 けっ: on (けつ, cut short), as in 結婚 (けっこん)\n- 構 こう: on, as in 構造 (こうぞう)")


def _v2_payload(word="結構", furigana="結構[けっこう]"):
    return mnemonic_prompt.card_payload({"vocabKanji": word, "vocabFurigana": furigana, "vocabDef": "fine",
                                         "kanji": {}, "readingParts": kanjidic.reading_parts(word, furigana)})


def test_kanji_outside_the_rtk_deck_get_their_dictionary_meaning():
    payload = mnemonic_prompt.card_payload({"vocabKanji": "睫毛", "kanji": {"毛": {"found": True, "keyword": "fur"}}})
    assert payload["kanji"][0] == {"kanji": "睫", "meaning": "eyelashes", "components": [{"part": "目"}, {"part": "?"}]}
    assert payload["kanji"][1]["keyword"] == "fur" and "meaning" not in payload["kanji"][1]  # the learner's word wins


def test_meaning_first_has_its_own_rules_and_sections():
    assert mnemonic_prompt.is_meaning_first("meaning") and not mnemonic_prompt.is_meaning_first("playful")
    rules = mnemonic_prompt.rules("meaning", "dry", "an engineer")
    for heading in mnemonic_prompt.MEANING_FIRST_SECTIONS:
        assert f"### {heading}" in rules
    assert "TL;DR Hook\n[" not in rules.split("## Grammar cards")[0]  # vocab cards: no hook
    assert "### 🔧 Formation Cue" in rules  # grammar cards keep their sections
    # Reading parts reach the model only when the caller worked them out
    assert "reading_parts" not in mnemonic_prompt.card_payload({"vocabKanji": "結構", "kanji": {}})
    assert _v2_payload()["reading_parts"][0]["reading"] == "けっ"


def test_meaning_first_check():
    payload = _v2_payload()
    assert mnemonic_prompt.check_mnemonic(V2, payload, "meaning") == []
    # Anchor words may use kanji the card didn't give; the rest of the mnemonic may not
    assert any("didn't give (婚)" in p for p in mnemonic_prompt.check_mnemonic(
        V2.replace("Spider-Man", "結婚 Spider-Man"), payload, "meaning"))
    missing = mnemonic_prompt.check_mnemonic(V2.split("### 🎬 Scene")[0], payload, "meaning")
    assert missing == ["Missing or empty section(s): Scene, Reading."]


@pytest.mark.parametrize("anchor, problem", [
    ("留学 (りゅうがく)", "reads 留 as りゅう"),        # another reading of the same kanji
    ("お留守 (おるす)", "this card's own word"),          # the word itself
])
def test_meaning_first_check_rejects_bad_anchors(anchor, problem):
    payload = _v2_payload("留守", "留守[るす]")
    text = ("### 🧩 Meaning\n留 (detain) + 守 (guard) → away\n\n### 🔑 Kanji\n- 留 **detain**: x\n- 守 **guard**: y\n\n"
            "### 🎬 Scene\nYou 留 (detain) the 守 (guard): away from home.\n\n"
            f"### 🔊 Reading\n- 留 る: on, as in {anchor}\n- 守 す: on, rare reading, mostly in this word")
    assert any(problem in p for p in mnemonic_prompt.check_mnemonic(text, payload, "meaning"))


def test_meaning_first_check_rejects_syllable_sound_alikes():
    payload = _v2_payload("今朝", "今朝[けさ]")
    text = ("### 🧩 Meaning\n今 (now) + 朝 (morning) → this morning\n\n### 🔑 Kanji\n- 今 **now**: x\n- 朝 **morning**: y\n\n"
            "### 🎬 Scene\nThe 朝 (morning) is 今 (now): this morning.\n\n### 🔊 Reading\n- 今朝 けさ: special: \"{}\" (けさ)")
    assert mnemonic_prompt.check_mnemonic(text.replace("{}", "Kay saw"), payload, "meaning") == []
    assert any("syllables" in p for p in mnemonic_prompt.check_mnemonic(text.replace("{}", "keh-sah"), payload, "meaning"))


def test_meaning_first_mnemonics_are_recognised_in_saved_notes():
    notes = "<p>My note</p><hr><h3>🧩 Meaning</h3><p>結 (tie) + 構 (posture)</p>"
    assert mnemonic_prompt.split_saved_mnemonics(notes) == ("<p>My note</p>", "<hr><h3>🧩 Meaning</h3><p>結 (tie) + 構 (posture)</p>")
    assert mnemonic_prompt.has_meaning_first(notes)
    assert not mnemonic_prompt.has_meaning_first("<h3>🎯 TL;DR Hook</h3><p>Hook</p>")
    assert not mnemonic_prompt.has_meaning_first("<p>Meaning: my own note</p>")


@pytest.mark.anyio
async def test_card_screen_meaning_first_sends_the_reading_split():
    client = GeminiClient()
    client.config["apiKey"] = "fake-api-key"
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": V2}]}}]}
    with patch("httpx.AsyncClient.post", return_value=resp) as post:
        result = await client.generate_mnemonic("結構", "結構[けっこう]", "fine", {}, mnemonic_style="meaning")
    payload = post.call_args.kwargs["json"]
    assert "### 🧩 Meaning" in payload["systemInstruction"]["parts"][0]["text"]
    sent = json.loads(payload["contents"][0]["parts"][0]["text"].split("\n", 1)[1].rsplit("\n\n", 1)[0])
    assert [p["reading"] for p in sent["reading_parts"]] == ["けっ", "こう"]
    assert post.call_count == 1 and result["mnemonic"] == V2


def test_meaning_first_check_rejects_a_common_reading_called_rare():
    payload = _v2_payload("機能", "機能[きのう]")
    text = ("### 🧩 Meaning\n機 (mechanism) + 能 (ability) → what a mechanism can do → function\n\n"
            "### 🔑 Kanji\n- 機 **mechanism**: x\n- 能 **ability**: y\n\n"
            "### 🎬 Scene\nThe 機 (mechanism) shows its 能 (ability): a function.\n\n"
            "### 🔊 Reading\n- 機 き: on, as in 機械 (きかい)\n- 能 のう: {}")
    problems = mnemonic_prompt.check_mnemonic(text.format("rare reading, mostly in this word"), payload, "meaning")
    assert problems == ["能 のう is 能's main on-reading and comes back in many words, so it isn't rare: "
                        "anchor it with one common everyday word that reads 能 as のう."]
    assert mnemonic_prompt.check_mnemonic(text.format("on, as in 能力 (のうりょく)"), payload, "meaning") == []
