"""Duplicate finder: readings, meanings, which card is the extra one, and the API."""
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import duplicates
from anki_client import AnkiClient
from app import http_error
from duplicates import KEEP_TAG, SUSPENDED_TAG, readings, same_meaning, scan


@pytest.mark.parametrize("word,furigana,expected", [
    ("弾く", "弾[はじ]く", {"はじく"}),
    ("受け取る", "受[う]け 取[と]る", {"うけとる"}),
    ("開く", "開[あ<br>ひら]く", {"あく", "ひらく"}),
    ("抱く", "抱[いだ,だ]く", {"いだく", "だく"}),
    ("お釣り", "お釣[つ]り", {"おつり"}),
    ("打ち合わせ", "打ち合わせ[うちあわせ]", {"うちあわせ"}),
    ("見合い", "（お） 見合[みあ]い＜する＞", {"みあい", "おみあい"}),
    ("甘い[2]", "甘[あま]い", {"あまい"}),
    ("サングラス", "", {"さんぐらす"}),
    ("口が重い", "口が重い", set()),  # no reading given: unknown
])
def test_readings(word, furigana, expected):
    assert readings(word, furigana) == expected


@pytest.mark.parametrize("extra,known,expected", [
    ("receive", "to receive", True),
    ("declining birthrate", "declining birthrates", True),
    ("amount of money", "amount of money, sum", True),
    ("to be palatable; to suit one's taste.", "<div>to suit one's taste</div>", True),
    ("guarantee, warranty, security", "guarantee", True),
    ("depressed", "to get depressed", True),
    ("right or wrong", "Definitely", False),
    ("to defeat; to beat", "to tear; to rip", False),
    ("turn on", "to turn", False),
    ("response", "answer, fill out", False),  # a synonym: worth a look, never bulk-suspended
    ("", "to receive", False),
    ("receive", "", False),
])
def test_same_meaning(extra, known, expected):
    assert same_meaning(extra, known) is expected


def test_a_numbered_card_needs_more_than_its_first_gloss():
    figurative = "road (e.g. to victory), course, route, way"
    assert same_meaning(figurative, "Road")
    assert not same_meaning(figurative, "Road", numbered=True)


def note(note_id, word, deck, definition="to receive", furigana="", **over):
    return {"noteId": note_id, "deckName": deck, "tags": [], "isGrammar": False, "word": word, "furigana": furigana,
            "definition": definition, "sentence": "", "sentenceEng": "", "suspended": False, "status": "new", **over}


def result(items):
    return {i["extra"]["noteId"]: (i["kind"], i["state"], [k["noteId"] for k in i["known"]]) for i in items}


def test_scan_sorts_each_extra_card_on_its_own():
    notes = [
        note(1, "引く", "N5", "Pull", "引[ひ]く"),
        note(2, "引く[1]", "N1", "pull", "引[ひ]く"),
        note(3, "引く[2]", "N1", "subtract", "引[ひ]く"),
        note(4, "弾く", "N5", "Play (Instrument)", "弾[ひ]く"),
        note(5, "弾く", "N1", "repel", "弾[はじ]く"),
        note(6, "新語", "N1"),
    ]
    assert result(scan(notes, ["N1"], ["N5"])) == {
        2: ("same", "open", [1]), 3: ("meaning", "open", [1]), 5: ("reading", "open", [4])}


def test_numbered_cards_with_one_definition_need_a_look():
    notes = [note(1, "滑る", "N4", "to slip"), note(2, "滑る[2]", "N1", "slip"), note(3, "滑る[3]", "N1", "slip")]
    assert {k: v[0] for k, v in result(scan(notes, ["N1"], ["N4"])).items()} == {2: "meaning", 3: "meaning"}


def test_suspending_every_same_card_leaves_one_of_each_word():
    """With decks in both rows the later deck's card is the extra; the earlier one stays."""
    both = ["4. N2", "5. N1"]
    notes = [note(1, "築く", "4. N2"), note(2, "築く", "5. N1"),
             note(3, "製品", "1. N5"), note(4, "製品", "4. N2"), note(5, "製品", "5. N1")]
    assert result(scan(notes, both, ["1. N5", *both])) == {
        2: ("same", "open", [1]), 4: ("same", "open", [3]), 5: ("same", "open", [3])}


def test_a_new_meaning_in_an_earlier_deck_counts_as_one_you_have():
    notes = [note(1, "破る", "2. N4", "to tear"), note(2, "破る", "4. N2", "to defeat"), note(3, "破る", "5. N1", "to defeat")]
    assert result(scan(notes, ["4. N2", "5. N1"], ["2. N4", "4. N2"])) == {
        2: ("meaning", "open", [1]), 3: ("same", "open", [1, 2])}


def test_a_suspended_card_is_not_one_you_have():
    notes = [note(1, "製品", "N5", suspended=True), note(2, "製品", "N2")]
    assert scan(notes, ["N2"], ["N5"]) == []


def test_kept_and_suspended_cards_stay_listed():
    notes = [
        note(1, "製品", "N5"), note(2, "製品", "N2", tags=[KEEP_TAG]),
        note(3, "犯罪", "N5"), note(4, "犯罪", "N2", tags=[SUSPENDED_TAG], suspended=True),
        note(5, "砂漠", "N5"), note(6, "砂漠", "N2", suspended=True),  # suspended by hand: not ours
        note(7, "尻尾", "N2", tags=[SUSPENDED_TAG], suspended=True),  # its twin is gone
        note(8, "過去", "N5"), note(9, "過去", "N2", tags=[SUSPENDED_TAG]),  # unsuspended in Anki since
    ]
    assert {k: v[1:] for k, v in result(scan(notes, ["N2"], ["N5"])).items()} == {
        2: ("kept", [1]), 4: ("suspended", [3]), 7: ("suspended", []), 9: ("open", [8])}


class FakeAnki:
    """AnkiConnect answering for a small collection; one card per note, card id = note id * 10."""

    def __init__(self, notes):
        self.notes = {n["noteId"]: n for n in notes}
        self.suspended = set()

    def __call__(self, action, **p):
        if action == "multi":
            return [self(a["action"], **a["params"]) for a in p["actions"]]
        if action == "findNotes":
            if p["query"].startswith("nid:"):
                ids, tag = p["query"][4:].split(" tag:")
                return [int(i) for i in ids.split(",") if tag in self.notes[int(i)]["tags"]]
            return list(self.notes)
        if action == "findCards":
            q = p["query"]
            if q.startswith("nid:"):
                return [int(i) * 10 for i in q[4:].split(",")]
            return {"is:new": [n * 10 for n in self.notes if n > 1], "is:suspended": list(self.suspended),
                    "prop:ivl>=21": [10]}[q]
        if action == "notesInfo":
            return [{"noteId": n, "cards": [n * 10], "tags": list(self.notes[n]["tags"]), "fields": {
                "VocabKanji": {"value": self.notes[n]["word"]}, "VocabFurigana": {"value": self.notes[n]["furigana"]},
                "VocabDef": {"value": self.notes[n]["definition"]}}} for n in p["notes"]]
        if action == "getDecks":
            decks = {}
            for c in p["cards"]:
                decks.setdefault(self.notes[c // 10]["deckName"], []).append(c)
            return decks
        if action in ("addTags", "removeTags"):
            for n in p["notes"]:
                tags = set(self.notes[n]["tags"])
                self.notes[n]["tags"] = sorted(tags | {p["tags"]} if action == "addTags" else tags - {p["tags"]})
            return None
        if action == "suspend":
            self.suspended |= set(p["cards"])
            return True
        if action == "unsuspend":
            self.suspended -= set(p["cards"])
            return True
        raise AssertionError(action)


@pytest.fixture
def api():
    anki = AnkiClient()
    fake = FakeAnki([note(1, "製品", "N5", "product"), note(2, "製品", "N2", "product"),
                     note(3, "犯罪", "N2", "crime"), note(4, "ばかり", "Grammar::N2"), note(5, "salamat", "Filipino")])
    app = FastAPI()
    app.include_router(duplicates.create_router(anki, http_error))
    with patch.object(anki, "invoke", side_effect=fake):
        yield TestClient(app), fake


def test_api_defaults_to_decks_not_started(api):
    client, _ = api
    data = client.get("/api/duplicates").json()
    assert [d["name"] for d in data["decks"]] == ["N2", "N5"]  # no grammar, nothing but Japanese
    assert (data["targets"], data["against"]) == (["N2"], ["N5"])
    assert [(i["extra"]["noteId"], i["kind"], i["known"][0]["status"]) for i in data["items"]] == [(2, "same", "mature")]
    assert client.get("/api/duplicates", params={"targets": "", "against": "N5"}).json()["items"] == []


def test_api_suspend_and_restore(api):
    client, fake = api
    assert client.post("/api/duplicates/suspend", json={"noteIds": [2]}).json() == {"success": True, "changed": 1}
    assert fake.suspended == {20} and fake.notes[2]["tags"] == [SUSPENDED_TAG]
    assert client.get("/api/duplicates", params={"targets": "N2", "against": "N5"}).json()["items"][0]["state"] == "suspended"
    fake.suspended.add(30)  # suspended by hand, so Restore must leave it alone
    assert client.post("/api/duplicates/restore", json={"noteIds": [2, 3]}).json()["changed"] == 1
    assert fake.suspended == {30} and fake.notes[2]["tags"] == []


def test_api_keep_and_unkeep(api):
    client, fake = api
    client.post("/api/duplicates/keep", json={"noteIds": [2]})
    assert client.get("/api/duplicates").json()["items"][0]["state"] == "kept" and not fake.suspended
    client.post("/api/duplicates/unkeep", json={"noteIds": [2]})
    assert client.get("/api/duplicates").json()["items"][0]["state"] == "open"
    assert client.post("/api/duplicates/keep", json={"noteIds": []}).status_code == 422
