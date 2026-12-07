"""KANJIDIC2 meanings, splitting a word's reading over its kanji, and known-word anchors."""
import pytest

import kanjidic


def _split(word, furigana):
    return [(p["kanji"], p["reading"], p["type"], p.get("from")) for p in kanjidic.reading_parts(word, furigana)]


def test_meanings_for_kanji_outside_rtk():
    assert kanjidic.meaning("睫") == "eyelashes"
    assert kanjidic.meaning("毛") == "fur; hair; feather"  # the first three
    assert kanjidic.meaning("a") == ""


@pytest.mark.parametrize("word, furigana, expected", [
    # Plain on-readings, and the sound changes inside words
    ("製品", "製品[せいひん]", [("製", "せい", "on", None), ("品", "ひん", "on", None)]),
    ("結構", "結構[けっこう]", [("結", "けっ", "on", "けつ"), ("構", "こう", "on", None)]),
    ("出発", "出発[しゅっぱつ]＜する＞", [("出", "しゅっ", "on", "しゅつ"), ("発", "ぱつ", "on", "はつ")]),
    ("手紙", "手紙[てがみ]", [("手", "て", "kun", None), ("紙", "がみ", "kun", "かみ")]),
    ("人々", "人々[ひとびと]", [("人", "ひと", "kun", None), ("々", "びと", "kun", "ひと")]),
    # Kun-readings with okurigana outside the block, and several blocks
    ("腹が立つ", "腹[はら]が 立[た]つ", [("腹", "はら", "kun", None), ("立", "た", "kun", None)]),
    ("日焼け", "日焼[ひや]け(する)", [("日", "ひ", "kun", None), ("焼", "や", "kun", None)]),
    # Readings that belong to the word: as few kanji as possible are "special"
    ("今日", "今日[きょう]", [("今日", "きょう", "special", None)]),
    ("睫毛", "睫毛[まつげ]", [("睫", "まつ", "special", None), ("毛", "げ", "kun", "け")]),
    ("今日中", "今日中[きょうじゅう]", [("今日", "きょう", "special", None), ("中", "じゅう", "on", "ちゅう")]),
    # Kana in front of a block, and a card listing two forms of the word
    ("お茶", "お茶[ちゃ]", [("茶", "ちゃ", "on", None)]),
    ("介護士/介護士さん", "介護士[かいごし]・ 介護士[かいごし]さん",
     [("介", "かい", "on", None), ("護", "ご", "on", None), ("士", "し", "on", None)]),
])
def test_reading_parts(word, furigana, expected):
    assert _split(word, furigana) == expected


def test_nothing_to_split():
    assert kanjidic.reading_parts("さっき", "さっき") == []
    assert kanjidic.reading_parts("", "") == []


def test_word_reading():
    assert kanjidic.word_reading("結果[けっか]") == "けっか"
    assert kanjidic.word_reading(" 腹[はら]が 立[た]つ") == "はらがたつ"
    assert kanjidic.word_reading("許可[きょか]＜する＞") == "きょか"
    assert kanjidic.word_reading("介護士[かいごし]・ 介護士[かいごし]さん") == "かいごし"


def test_anchors_are_other_known_words_with_the_same_reading():
    index = kanjidic.build_anchor_index([
        ("結論", "結論[けつろん]"), ("結果", "結果[けっか]"), ("結ぶ", "結[むす]ぶ"),
        ("構造", "構造[こうぞう]"), ("結構", "結構[けっこう]"), ("留守番", "留守番[るすばん]"),
        ("今日", "今日[きょう]"),
    ])
    assert ("今", "きょ") not in index and not any(k[0] == "今日" for k in index)  # special readings don't carry over

    parts = kanjidic.with_anchors(kanjidic.reading_parts("結構", "結構[けっこう]"), index, "結構")
    # Said the same way first (けっ), then the same reading said differently; never the word itself
    assert parts[0]["known_words"] == ["結果 (けっか)", "結論 (けつろん)"]
    assert parts[1]["known_words"] == ["構造 (こうぞう)"]

    # Not a longer word built on the card's word: 留守番 says nothing new about 留守
    parts = kanjidic.with_anchors(kanjidic.reading_parts("留守", "留守[るす]"), index, "留守")
    assert all("known_words" not in p for p in parts)

    assert kanjidic.with_anchors(parts, None, "留守") == parts
