"""The shared mnemonic prompt: real kanji components, the learner's keywords, one set of rules."""
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import batch_prompts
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
