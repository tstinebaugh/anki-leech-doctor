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
    assert mnemonic_prompt.component_parts("部")[1] == ("阝", "city walls")
    assert mnemonic_prompt.component_chars("揃う") == ["扌", "前"]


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
