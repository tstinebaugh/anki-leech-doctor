"""Batch jobs: the multi-card prompt and its checks, the background runner, and the API."""
import json
import time
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import batch_prompts
import kanjidic
import mnemonic_prompt
from batch_jobs import BatchRunner, BatchStore, apply_items, create_router, describe_item, needed_parts
from db import BatchItem, Database, GeminiCall, utcnow
from gemini_client import GeminiClient, GeminiQuotaError

GOOD_SENTENCE = {
    "theme_used": "💻 Software",
    "sent_kanji": "テストの<b>最中</b>に寝た。",
    "sent_furigana": "テストの<b> 最中[さいちゅう]</b>に 寝[ね]た。",
    "sent_eng": "I fell asleep in the middle of the test.",
    "rationale": "Relatable.",
}
MNEMONIC = ("### 🎯 TL;DR Hook\n最 (utmost) + 中 (inside) = right in the middle, sigh-CHUU!\n\n"
            "### 🧠 RTK Synthesis Story\nA story.\n\n### 🔊 Phonetic Reading Link\n'Sigh, chew' (さいちゅう).")


def _card(card_id, needs=("mnemonic", "sentence"), word="最中"):
    return {"id": card_id, "needs": list(needs), "vocabKanji": word, "vocabFurigana": "さいちゅう", "vocabDef": "middle of"}


# ---- prompt and checks ---------------------------------------------------------------------

def test_check_results_keeps_good_cards_and_explains_bad_ones():
    cards = [_card(1), _card(2), _card(3)]
    # Readings left in sent_kanji are fixed in code; a missing bold target needs the model again
    bad_sentence = dict(GOOD_SENTENCE, sent_kanji="テストの最中に寝た。", sent_furigana="テストの 最中[さいちゅう]に 寝[ね]た。")
    reply = json.dumps([
        {"id": 1, "mnemonic": MNEMONIC, "sentence": GOOD_SENTENCE},
        {"id": 2, "mnemonic": MNEMONIC, "sentence": bad_sentence},
    ], ensure_ascii=False)

    results = batch_prompts.check_results(cards, reply)

    assert results[1]["errors"] == [] and results[1]["mnemonic"].startswith("### 🎯")
    assert results[1]["sentence"]["sentKanji"] == "テストの<b>最中</b>に寝た。"
    assert results[2]["mnemonic"] and results[2]["sentence"] is None
    assert any("bold" in e for e in results[2]["errors"])
    assert results[3]["errors"] == ["The reply had no entry for this card."]


def test_check_results_salvages_complete_cards_from_a_cut_off_reply():
    cards = [_card(1, ["sentence"]), _card(2, ["sentence"])]
    full = json.dumps([{"id": 1, "sentence": GOOD_SENTENCE}, {"id": 2, "sentence": GOOD_SENTENCE}], ensure_ascii=False)
    cut = full[: full.index('"id": 2') + 20]  # second object never finished

    results = batch_prompts.check_results(cards, cut)

    assert results[1]["sentence"] is not None
    assert results[2]["errors"] == ["The reply had no entry for this card."]


def test_prompt_sends_only_what_each_card_needs_and_previous_problems():
    card = dict(_card(7, ["sentence"]), sentKanji="<b>最中</b>です", fix="Sentence: missing bold",
                kanji={"最": {"found": True, "keyword": "utmost", "myStory": "x" * 1000}})
    payload = json.loads(batch_prompts.user_prompt([card]).split("\n", 1)[1])[0]
    assert payload["needs"] == ["sentence"]
    assert payload["current_sentence"] == "最中です"
    assert payload["fix"] == "Sentence: missing bold"
    assert "kanji" not in payload  # stories only matter for mnemonics

    card["needs"] = ["mnemonic"]
    card["notes"] = "Not <b>最初</b>!"
    payload = json.loads(batch_prompts.user_prompt([card]).split("\n", 1)[1])[0]
    assert payload["kanji"][0]["keyword"] == "utmost"
    assert len(payload["kanji"][0]["story"]) == mnemonic_prompt.STORY_LIMIT
    assert [p["part"] for p in payload["kanji"][0]["components"]] == [p for p, _ in mnemonic_prompt.component_parts("最")]
    assert payload["existing_notes"] == "Not 最初!"
    assert "current_sentence" not in payload


def test_batch_mnemonics_use_the_card_screen_rules():
    rules = mnemonic_prompt.rules("playful", "funny", "learner")
    with_mnemonic = batch_prompts.system_instruction("playful", "funny", "learner", "N2", [], ["mnemonic", "sentence"])
    assert rules in with_mnemonic
    assert "as if it were the only card" in with_mnemonic
    assert rules not in batch_prompts.system_instruction("playful", "funny", "learner", "N2", ["Gym"], ["sentence"])


def test_output_limit_grows_with_the_chunk_and_is_capped():
    small = batch_prompts.output_token_limit([_card(1)])
    big = batch_prompts.output_token_limit([_card(i) for i in range(100)])
    assert 4096 < small < big == batch_prompts.MAX_OUTPUT_TOKENS


@pytest.mark.anyio
async def test_generate_batch_makes_one_json_request_labelled_batch():
    client = GeminiClient()
    client.config["apiKey"] = "fake-api-key"
    reply = json.dumps([{"id": 1, "mnemonic": MNEMONIC, "sentence": GOOD_SENTENCE},
                        {"id": 2, "mnemonic": MNEMONIC, "sentence": GOOD_SENTENCE}], ensure_ascii=False)
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": reply}]}}]}
    with patch("httpx.AsyncClient.post", return_value=resp) as post:
        results = await client.generate_batch([_card(1), _card(2)], personas=["Motorcycles"])
    assert post.call_count == 1
    payload = post.call_args.kwargs["json"]
    assert payload["generationConfig"]["responseMimeType"] == "application/json"
    assert payload["generationConfig"]["maxOutputTokens"] == batch_prompts.output_token_limit([_card(1), _card(2)])
    assert "Motorcycles" in payload["systemInstruction"]["parts"][0]["text"]
    assert all(r["errors"] == [] for r in results.values())


# ---- runner --------------------------------------------------------------------------------

@pytest.fixture
def database(tmp_path):
    d = Database(f"sqlite:///{tmp_path / 'batch.db'}")
    d.migrate()
    return d


class FakeGemini:
    def __init__(self, reply=None):
        self.config = {"batchDailyBudget": 100}
        self.jlpt_level, self.mnemonic_style, self.mnemonic_tone = "N3", "playful", "funny"
        self.calls = []
        self.reply = reply or (lambda cards: {c["id"]: {"mnemonic": MNEMONIC if "mnemonic" in c["needs"] else None,
                                                        "sentence": {"sentKanji": "s", "sentFurigana": "s", "sentEng": "e"}
                                                        if "sentence" in c["needs"] else None, "errors": []}
                                              for c in cards})

    async def generate_batch(self, cards, **settings):
        self.calls.append((cards, settings))
        result = self.reply(cards)
        if isinstance(result, Exception):
            raise result
        return result

    def save_config(self, cfg):
        self.config.update(cfg)


def _note(note_id, word="最中", tags=()):
    return {"noteId": note_id, "cardId": note_id * 10, "deckName": "Tango N2", "tags": list(tags), "isGrammar": False,
            "vocabKanji": word, "vocabFurigana": "さいちゅう", "vocabDef": "middle", "sentKanji": "", "sentFurigana": "",
            "sentEng": "", "notes": "old notes", "kanjiChars": [k for k in word if "一" <= k <= "龯"]}


def _anki(notes):
    anki = MagicMock()
    anki.notes_for_batch.return_value = notes
    anki.read_note_roles.return_value = {"notes": "old notes"}
    return anki


def _runner(database, gemini, anki, lookup=None):
    return BatchRunner(lambda: BatchStore(database), gemini, anki, kanji_lookup=lookup)


def _job(runner, mode="both", apply_mode="review", chunk=8, skip_done=True):
    job_id = runner.store.create_job("N2", 'deck:"Tango N2"', mode, apply_mode, chunk, {"personas": ["Gym"], "skipDone": skip_done})
    return job_id


async def _step(runner, job_id):
    await runner.step(runner.store.job(job_id))


def _items(runner, job_id):
    return runner.store.items(job_id, None, 0, 100)


@pytest.mark.anyio
async def test_parts_missing_from_an_older_job_are_looked_up_before_asking(database):
    gemini = FakeGemini()
    looked_up = []

    def lookup(chars):
        looked_up.append(list(chars))
        return {k: {"kanji": k, "found": True, "keyword": "kw-" + k} for k in chars}

    runner = _runner(database, gemini, _anki([]), lookup=lookup)
    job_id = _job(runner, mode="mnemonic")
    note = {**_note(1, word="販売"), "needs": ["mnemonic"],
            "kanjiDetails": {"販": {"found": True, "keyword": "marketing"}}}  # loaded before parts were looked up
    runner.store.add_items(job_id, [note])
    runner.store.update_job(job_id, status="running")

    await _step(runner, job_id)
    await _step(runner, job_id)  # a second request needs no second lookup

    assert looked_up == [["儿", "冖", "反", "士", "売", "貝", "販"]]  # all again: saved by an older lookup
    sent = gemini.calls[0][0][0]["kanji"]
    assert sent["貝"]["keyword"] == "kw-貝" and sent["販"]["keyword"] == "kw-販"
    assert json.loads(runner.store.item(_items(runner, job_id)[0].id).card)["kanjiDetails"]["士"]["keyword"] == "kw-士"


@pytest.mark.anyio
async def test_loading_skips_done_parts_and_looks_up_kanji_once(database):
    notes = [_note(1), _note(2, tags=["ai::sentence"]), _note(3, tags=["ai::mnemonic", "ai::sentence"])]
    lookup = MagicMock(return_value={"最": {"found": True, "keyword": "utmost"}})
    runner = _runner(database, FakeGemini(), _anki(notes), lookup)
    job_id = _job(runner)

    await _step(runner, job_id)

    items = _items(runner, job_id)
    assert [i.note_id for i in items] == [1, 2]  # note 3 has both parts already
    assert json.loads(items[1].card)["needs"] == ["mnemonic"]
    assert json.loads(items[0].card)["kanjiDetails"] == {"最": {"found": True, "keyword": "utmost"}}
    lookup.assert_called_once_with(sorted({"最", "中", *mnemonic_prompt.component_chars("最中")}))
    assert runner.store.job(job_id).status == "running"


@pytest.mark.anyio
async def test_one_request_per_chunk_then_done(database):
    gemini = FakeGemini()
    runner = _runner(database, gemini, _anki([_note(i) for i in range(1, 6)]))
    job_id = _job(runner, chunk=3)
    await _step(runner, job_id)  # load

    await _step(runner, job_id)
    await _step(runner, job_id)
    assert [len(c) for c, _ in gemini.calls] == [3, 2]
    assert gemini.calls[0][1]["personas"] == ["Gym"]
    assert {i.status for i in _items(runner, job_id)} == {"ready"}

    await _step(runner, job_id)
    job = runner.store.job(job_id)
    assert job.status == "done" and job.requests == 2


@pytest.mark.anyio
async def test_failed_part_is_retried_alone_with_the_problem_then_gives_up(database):
    def reply(cards):
        return {c["id"]: {"mnemonic": MNEMONIC if "mnemonic" in c["needs"] else None, "sentence": None,
                          "errors": ["Sentence: missing bold"] if "sentence" in c["needs"] else []} for c in cards}

    gemini = FakeGemini(reply)
    runner = _runner(database, gemini, _anki([_note(1)]))
    job_id = _job(runner)
    await _step(runner, job_id)

    await _step(runner, job_id)
    item = _items(runner, job_id)[0]
    assert item.status == "pending" and item.mnemonic and item.attempts == 1

    await _step(runner, job_id)
    second = gemini.calls[1][0][0]
    assert second["needs"] == ["sentence"] and second["fix"] == "Sentence: missing bold"

    await _step(runner, job_id)
    assert _items(runner, job_id)[0].status == "failed"


@pytest.mark.anyio
async def test_out_of_quota_waits_until_the_reset(database):
    available = time.time() + 3600
    runner = _runner(database, FakeGemini(lambda cards: GeminiQuotaError("out", available_at=available)), _anki([_note(1)]))
    job_id = _job(runner)
    await _step(runner, job_id)

    await _step(runner, job_id)

    job = runner.store.job(job_id)
    assert job.status == "waiting"
    assert abs(job.resume_at.timestamp() - available) < 1
    assert runner.store.next_due_job(utcnow()) is None
    assert runner.store.next_due_job(utcnow() + timedelta(hours=2)).id == job_id


@pytest.mark.anyio
async def test_daily_budget_stops_batch_requests(database):
    gemini = FakeGemini()
    gemini.config["batchDailyBudget"] = 1
    runner = _runner(database, gemini, _anki([_note(1)]))
    job_id = _job(runner)
    await _step(runner, job_id)
    database.record_call(model="gemini-3-flash-preview", task="batch", outcome="ok", http_status=200, latency_ms=5)
    database.record_call(model="openai:llama", task="batch", outcome="ok", http_status=200, latency_ms=5)

    await _step(runner, job_id)

    assert gemini.calls == []
    job = runner.store.job(job_id)
    assert job.status == "waiting" and "budget" in job.last_error


@pytest.mark.anyio
async def test_auto_mode_writes_to_anki_and_tags_the_note(database):
    anki = _anki([_note(1)])
    runner = _runner(database, FakeGemini(), anki)
    job_id = _job(runner, apply_mode="auto")
    await _step(runner, job_id)

    await _step(runner, job_id)

    assert _items(runner, job_id)[0].status == "applied"
    note_id, values = anki.update_note_by_role.call_args.args
    assert note_id == 1
    assert values["notes"].startswith("old notes\n\n---\n\n### 🎯")
    assert values["sentKanji"] == "s" and values["sentAudio"] == ""
    anki.add_note_tags.assert_called_once_with(1, "ai::mnemonic ai::sentence")


@pytest.mark.anyio
async def test_auto_mode_keeps_results_for_review_when_anki_refuses(database):
    anki = _anki([_note(1)])
    anki.update_note_by_role.side_effect = RuntimeError("Anki closed")
    runner = _runner(database, FakeGemini(), anki)
    job_id = _job(runner, apply_mode="auto")
    await _step(runner, job_id)

    await _step(runner, job_id)

    assert _items(runner, job_id)[0].status == "ready"
    assert "Anki closed" in runner.store.job(job_id).last_error


@pytest.mark.anyio
async def test_a_failed_request_halves_the_chunk(database):
    gemini = FakeGemini(lambda cards: RuntimeError("bad JSON"))
    runner = _runner(database, gemini, _anki([_note(i) for i in range(1, 9)]))
    job_id = _job(runner, chunk=8)
    await _step(runner, job_id)

    await _step(runner, job_id)
    runner.store.update_job(job_id, resume_at=None)
    await _step(runner, job_id)

    assert [len(c) for c, _ in gemini.calls] == [8, 4]
    assert all(i.attempts >= 1 for i in _items(runner, job_id)[:4])


def test_apply_with_edits_saves_what_was_written(database):
    store = BatchStore(database)
    job_id = store.create_job("j", "q", "both", "review", 8, {})
    store.add_items(job_id, [_note(1)])
    item = store.items(job_id, None, 0, 1)[0]
    store.update_item(item.id, status="ready", mnemonic=MNEMONIC)
    anki = _anki([])

    applied, errors = apply_items(store, anki, [item.id], {"mnemonic": "### 🎯 TL;DR Hook\nedited"})

    assert applied == [item.id] and errors == []
    assert store.item(item.id).mnemonic == "### 🎯 TL;DR Hook\nedited"
    assert anki.update_note_by_role.call_args.args[1]["notes"].endswith("edited")
    anki.add_note_tags.assert_called_once_with(1, "ai::mnemonic")


def test_a_replace_job_swaps_the_old_mnemonic_and_keeps_the_learners_notes(database):
    store = BatchStore(database)
    old = "<p>JLPT Tango N3 item 0279</p><hr><h3>🎯 TL;DR Hook</h3><p>贅 (swamp) + 沢 (swamp)</p>"
    job_id = store.create_job("j", "q", "mnemonic", "review", 8, {"replaceMnemonic": True})
    store.add_items(job_id, [{**_note(1, word="贅沢"), "notes": old}])
    item = store.items(job_id, None, 0, 1)[0]
    store.update_item(item.id, status="ready", mnemonic=MNEMONIC)
    anki = _anki([])
    anki.read_note_roles.return_value = {"notes": old}

    assert describe_item(store.item(item.id), replace=True)["replacesMnemonic"].startswith("<hr><h3>🎯 TL;DR Hook")
    applied, errors = apply_items(store, anki, [item.id])

    assert applied == [item.id] and errors == []
    written = anki.update_note_by_role.call_args.args[1]["notes"]
    assert written.startswith("<p>JLPT Tango N3 item 0279</p>") and "swamp" not in written
    assert written.endswith(MNEMONIC.strip())


# ---- API -----------------------------------------------------------------------------------

@pytest.fixture
def api(database):
    gemini = FakeGemini()
    anki = _anki([_note(1), _note(2)])
    runner = _runner(database, gemini, anki)
    app = FastAPI()
    app.include_router(create_router(runner))
    return TestClient(app), runner, anki


def test_api_create_list_review_and_act(api):
    client, runner, anki = api
    res = client.post("/api/batch/jobs", json={"query": 'deck:"Tango N2"', "personas": ["Gym"], "chunkSize": 99})
    assert res.status_code == 200
    job_id = res.json()["id"]
    assert runner.store.job(job_id).chunk_size == 20  # capped

    import anyio
    anyio.run(_step, runner, job_id)
    anyio.run(_step, runner, job_id)

    overview = client.get("/api/batch/overview").json()
    job = overview["jobs"][0]
    assert job["counts"]["ready"] == 2 and job["total"] == 2
    assert overview["budget"]["limit"] == 100

    items = client.get(f"/api/batch/jobs/{job_id}/items", params={"status": "ready"}).json()["items"]
    assert items[0]["mnemonic"] == MNEMONIC and items[0]["sentence"]["sentEng"] == "e"

    assert client.post(f"/api/batch/items/{items[0]['id']}/skip").status_code == 200
    res = client.post(f"/api/batch/jobs/{job_id}/apply-ready")
    assert res.json() == {"applied": 1, "errors": [], "failed": 0}
    assert client.post(f"/api/batch/items/{items[1]['id']}/apply", json={}).status_code == 409  # already written

    assert client.post(f"/api/batch/jobs/{job_id}/action", json={"action": "pause"}).status_code == 200
    assert client.post(f"/api/batch/jobs/{job_id}/action", json={"action": "explode"}).status_code == 400
    assert client.post("/api/batch/settings", json={"dailyBudget": 40}).json() == {"dailyBudget": 40}

    assert client.delete(f"/api/batch/jobs/{job_id}").status_code == 200
    assert client.get("/api/batch/overview").json()["jobs"] == []
    with runner.store.db.Session() as s:
        assert s.query(BatchItem).count() == 0


def test_api_rejects_bad_jobs(api):
    client, runner, _ = api
    replace = client.post("/api/batch/jobs", json={"query": "x", "mode": "mnemonic", "replaceMnemonic": True}).json()["id"]
    assert json.loads(runner.store.job(replace).settings)["replaceMnemonic"] is True
    sentences = client.post("/api/batch/jobs", json={"query": "x", "mode": "sentence", "replaceMnemonic": True}).json()["id"]
    assert json.loads(runner.store.job(sentences).settings)["replaceMnemonic"] is False
    assert client.post("/api/batch/jobs", json={"query": " "}).status_code == 400
    assert client.post("/api/batch/jobs", json={"query": "x", "mode": "poems"}).status_code == 400
    assert client.post("/api/batch/jobs", json={"query": "x", "applyMode": "yolo"}).status_code == 400
    assert client.get("/api/batch/jobs/999/items").status_code == 404


def test_api_regenerate_puts_an_item_back_in_the_queue(api, database):
    client, runner, _ = api
    job_id = runner.store.create_job("j", "q", "both", "review", 8, {})
    runner.store.add_items(job_id, [_note(1)])
    item = runner.store.items(job_id, None, 0, 1)[0]
    runner.store.update_item(item.id, status="ready", mnemonic=MNEMONIC)
    runner.store.update_job(job_id, status="done")

    assert client.post(f"/api/batch/items/{item.id}/regenerate").status_code == 200

    item = runner.store.item(item.id)
    assert item.status == "pending" and item.mnemonic is None
    assert runner.store.job(job_id).status == "running"


def test_batch_requests_today_counts_only_answered_gemini_batch_calls(database):
    store = BatchStore(database)
    database.record_call(model="gemini-x", task="batch", outcome="ok", http_status=200, latency_ms=1)
    database.record_call(model="gemini-x", task="batch", outcome="quota", http_status=429, latency_ms=1)
    database.record_call(model="gemini-x", task="mnemonic", outcome="ok", http_status=200, latency_ms=1)
    database.record_call(model="openai:m", task="batch", outcome="ok", http_status=200, latency_ms=1)
    database.record_call(model="gemini-x", task="batch", outcome="ok", http_status=200, latency_ms=1,
                         started_at=utcnow() - timedelta(days=2))
    assert store.batch_requests_today() == 1
    with database.Session() as s:
        assert s.query(GeminiCall).count() == 5


def test_api_regenerate_all_ready_keeps_what_isnt_redone(api):
    client, runner, _ = api
    store = runner.store
    job_id = store.create_job("j", "q", "both", "review", 8, {})
    store.add_items(job_id, [_note(1), _note(2), _note(3)])
    ready, ready2, written = store.items(job_id, None, 0, 3)
    sentence = json.dumps({"sentKanji": "s", "sentFurigana": "s", "sentEng": "e"})
    for it in (ready, ready2):
        store.update_item(it.id, status="ready", mnemonic=MNEMONIC, sentence=sentence)
    store.update_item(written.id, status="applied", mnemonic=MNEMONIC, sentence=sentence)
    store.update_job(job_id, status="done")

    res = client.post(f"/api/batch/jobs/{job_id}/regenerate-ready", json={"parts": ["mnemonic"]})

    assert res.json() == {"queued": 2}
    item = store.item(ready.id)
    assert (item.status, item.mnemonic, item.sentence) == ("pending", None, sentence)
    from batch_jobs import item_needs
    assert item_needs(item, "both") == ["mnemonic"]  # only the mnemonic is asked for again
    assert store.item(written.id).status == "applied"  # already in Anki: untouched
    assert store.job(job_id).status == "running"

    assert client.post(f"/api/batch/jobs/{job_id}/regenerate-ready", json={"parts": ["poem"]}).status_code == 400
    store.update_job(job_id, status="cancelled")
    assert client.post(f"/api/batch/jobs/{job_id}/regenerate-ready", json={}).status_code == 409


def test_notes_with_a_saved_mnemonic_are_skipped():
    saved = "My own note<br><br>### 🎯 TL;DR Hook<br>A hook.<br>### 🧠 RTK Synthesis Story<br>A story."
    # Older versions tagged ai-mnemonic-reviewed, not ai::mnemonic: the saved text is what counts
    assert needed_parts("both", ["ai-mnemonic-reviewed"], True, saved) == ["sentence"]
    assert needed_parts("both", [], True, "My own note only") == ["mnemonic", "sentence"]
    assert needed_parts("both", [], False, saved) == ["mnemonic", "sentence"]  # not skipping done parts
    assert needed_parts("mnemonic", [], True, saved, replace=True) == ["mnemonic"]  # a replace job redoes it


@pytest.mark.parametrize("style, parts, has_examples", [
    ("playful", ["mnemonic"], True),
    ("playful", ["mnemonic", "sentence"], True),
    ("playful", ["sentence"], False),  # nothing to illustrate
    ("cinematic", ["mnemonic"], False),  # the examples use the RTK style's own sections
    ("minimalist", ["mnemonic"], False),
    ("historical", ["mnemonic"], False),
    ("meaning", ["mnemonic"], True),  # its own examples, below
])
def test_worked_examples_only_for_rtk_mnemonics(style, parts, has_examples):
    system = batch_prompts.system_instruction(style, "tone", "", "N3", [], parts)
    assert ("# WORKED EXAMPLES" in system) is has_examples
    assert system.count("# WORKED EXAMPLES") <= 1
    if has_examples and style == "meaning":
        assert batch_prompts.meaning_first_examples() in system and "# WHAT MATTERS MOST" not in system
    elif has_examples:  # before the reply format, after everything the examples illustrate
        assert system.index("# MNEMONIC") < system.index("# WORKED EXAMPLES") < system.index("# REPLY FORMAT")
        assert "9. In the story, one part acts on another" in system
        assert "# WHAT MATTERS MOST" in system


def test_worked_examples_follow_the_rules_they_teach():
    # The example replies must pass the same check every generated mnemonic must pass
    for card, reply in zip(batch_prompts._EXAMPLE_CARDS, batch_prompts._EXAMPLE_REPLY):
        assert "### 🧠 RTK Synthesis Story" in reply["mnemonic"]
        assert set(card) >= {"id", "needs", "word", "reading", "meaning", "kanji"}
        story = reply["mnemonic"].split("### 🧠 RTK Synthesis Story")[1].split("###")[0]
        assert 60 <= len(story.split()) <= 90


def test_meaning_first_examples_follow_the_rules_they_teach():
    for card, reply in zip(batch_prompts._MEANING_FIRST_CARDS, batch_prompts._MEANING_FIRST_REPLY):
        payload = {k: v for k, v in card.items() if k not in ("id", "needs")}
        assert mnemonic_prompt.check_mnemonic(reply["mnemonic"], payload, "meaning") == []
        # The example reading splits are what the app itself would send
        split = kanjidic.reading_parts(card["word"], card["reading"])
        assert [{k: v for k, v in p.items() if k != "known_words"} for p in card["reading_parts"]] == split
        scene = reply["mnemonic"].split("### 🎬 Scene")[1].split("###")[0]
        assert 15 <= len(scene.split()) <= 35


V2_TAG = "ai::mnemonic::v2"


def test_a_meaning_first_job_backfills_or_upgrades_by_its_own_tag():
    v1_saved = "<h3>🎯 TL;DR Hook</h3><p>Hook</p>"
    v2_saved = "<h3>🧩 Meaning</h3><p>結 (tie)</p>"
    need = lambda tags, notes="", replace=False: needed_parts("mnemonic", tags, True, notes, replace, "meaning")  # noqa: E731
    # Adding below (no replace): any mnemonic already there counts as done
    assert need(["ai::mnemonic"]) == [] and need([V2_TAG]) == [] and need([], v1_saved) == []
    assert need([]) == ["mnemonic"]
    # Replacing: only a mnemonic in its own format is done, so older ones are upgraded
    assert need(["ai::mnemonic"], v1_saved, replace=True) == ["mnemonic"]
    assert need([], v1_saved, replace=True) == ["mnemonic"]
    assert need([V2_TAG], replace=True) == [] and need([], v2_saved, replace=True) == []
    # An older-style job that replaces redoes meaning-first notes the same way
    assert needed_parts("mnemonic", [V2_TAG], True, v2_saved, True, "playful") == ["mnemonic"]
    assert needed_parts("mnemonic", ["ai::mnemonic"], True, "", True, "playful") == []


def test_meaning_first_results_are_tagged_v2_and_replacing_drops_the_old_tag(database):
    store = BatchStore(database)
    anki = _anki([])
    for replace, removed in ((False, False), (True, True)):
        anki.reset_mock()
        job_id = store.create_job("j", "q", "mnemonic", "review", 8, {"mnemonicStyle": "meaning", "replaceMnemonic": replace})
        store.add_items(job_id, [_note(1)])
        item = store.items(job_id, None, 0, 1)[0]
        store.update_item(item.id, status="ready", mnemonic="### 🧩 Meaning\nx")

        assert apply_items(store, anki, [item.id]) == ([item.id], [])

        anki.add_note_tags.assert_called_once_with(1, V2_TAG)
        assert anki.remove_note_tags.called is removed
        if removed:  # before the new tag goes on
            anki.remove_note_tags.assert_called_once_with(1, f"ai::mnemonic {V2_TAG}")
            calls = [c[0] for c in anki.method_calls if c[0] in ("remove_note_tags", "add_note_tags")]
            assert calls == ["remove_note_tags", "add_note_tags"]


@pytest.mark.anyio
async def test_a_meaning_first_job_sends_reading_parts_anchored_to_known_words(database):
    gemini = FakeGemini()
    gemini.config["kanjiDeckName"] = "RTK"
    anki = _anki([_note(1, word="結構")])
    anki.notes_for_batch.return_value[0]["vocabFurigana"] = "結構[けっこう]"
    anki.vocab_readings.return_value = [("結果", "結果[けっか]"), ("構造", "構造[こうぞう]")]
    runner = _runner(database, gemini, anki)
    job_id = runner.store.create_job("N2", "q", "mnemonic", "review", 8, {"mnemonicStyle": "meaning", "skipDone": True})
    await _step(runner, job_id)  # load

    await _step(runner, job_id)
    await _step(runner, job_id)  # the known-word index is built once, not per request

    parts = gemini.calls[0][0][0]["readingParts"]
    assert [(p["kanji"], p["reading"], p.get("known_words")) for p in parts] == [
        ("結", "けっ", ["結果 (けっか)"]), ("構", "こう", ["構造 (こうぞう)"])]
    anki.vocab_readings.assert_called_once()
    assert '-"deck:RTK"' in anki.vocab_readings.call_args.args[0]
    assert gemini.calls[0][1]["mnemonic_style"] == "meaning"


@pytest.mark.anyio
async def test_older_style_jobs_send_no_reading_parts(database):
    gemini = FakeGemini()
    anki = _anki([_note(1, word="結構")])
    runner = _runner(database, gemini, anki)
    job_id = _job(runner, mode="mnemonic")
    await _step(runner, job_id)
    await _step(runner, job_id)
    assert "readingParts" not in gemini.calls[0][0][0]
    anki.vocab_readings.assert_not_called()
