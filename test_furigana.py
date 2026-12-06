"""Anki bracket-furigana cleanup. Expected outputs follow Anki's furigana filter: a reading
covers everything back to the previous space or '>', and that one space is consumed."""
import re

import pytest

from furigana import ANKI_BLOCK, clean_sentence_pair, kanji_without_reading, normalize_furigana, to_plain

CASES = [
    # already correct: untouched
    ("来週[らいしゅう]の 社員[しゃいん] 旅行[りょこう]に<b> 参加[さんか]</b>します。",
     "来週[らいしゅう]の 社員[しゃいん] 旅行[りょこう]に<b> 参加[さんか]</b>します。"),
    ("父[ちち]が 他界[たかい]し、<b>肉親[にくしん]</b>は 兄[あに]だけになった。",
     "父[ちち]が 他界[たかい]し、<b>肉親[にくしん]</b>は 兄[あに]だけになった。"),
    ("振[ふ]る 舞[ま]う", "振[ふ]る 舞[ま]う"),
    # missing space: kana or punctuation would join the reading
    ("日本[にほん]の社員[しゃいん]", "日本[にほん]の 社員[しゃいん]"),
    ("彼[かれ]は「本[ほん]」と言[い]った。", "彼[かれ]は「 本[ほん]」と 言[い]った。"),
    ("洗[あら]い物[もの]", "洗[あら]い 物[もの]"),
    # visible spaces removed
    ("友達[ともだち] が 出来[でき]る。", "友達[ともだち]が 出来[でき]る。"),
    ("終[お]わったら、 <b>洗[あら]い 物[もの]</b>をする。", "終[お]わったら、<b>洗[あら]い 物[もの]</b>をする。"),
    ("に <b> 参加[さんか]</b>", "に<b> 参加[さんか]</b>"),
    # space between kanji and bracket, spaces inside brackets, full-width brackets, nbsp
    ("社員 [しゃいん]", "社員[しゃいん]"),
    ("絶[ぜっ ]対[たい]", "絶[ぜっ] 対[たい]"),  # one space between blocks; Anki consumes it
    ("会社［かいしゃ］に 行[い]く", "会社[かいしゃ]に 行[い]く"),
    ("じゃん&nbsp;拳[けん]", "じゃん 拳[けん]"),
    # okurigana inside the block moves after it
    ("飲む[のむ]のが", "飲[の]むのが"),
    ("新しい[あたらしい] 仲間[なかま]", "新[あたら]しい 仲間[なかま]"),
    ("繰り返す[くりかえす]", "繰り返[くりかえ]す"),
    # kana inside a word's reading stays together
    ("振る舞[ふるま]う", "振る舞[ふるま]う"),
    ("引っ越[ひっこ]す", "引っ越[ひっこ]す"),
    # kana written both before the block and in its reading
    ("お茶[おちゃ]を 飲[の]む", "お 茶[ちゃ]を 飲[の]む"),
    ("これはご飯[ごはん]だ", "これはご 飯[はん]だ"),
    ("やり遂[やりと]げる", "やり 遂[と]げる"),
    ("まだ駄目[だめ]", "まだ 駄目[だめ]"),  # not a duplicate: only a space is needed
    # numbers are part of the word
    ("5日[いつか]", "5日[いつか]"),
    ("台風10号[たいふうじゅうごう]が", "台風10号[たいふうじゅうごう]が"),
    ("このカメラは 500,000[ごじゅうまん] 円[えん]です。", "このカメラは 500,000[ごじゅうまん] 円[えん]です。"),
    ("<b>2、3日[にさんにち]</b>", "<b>2、3日[にさんにち]</b>"),
    # readings with alternatives keep their own spacing and tags
    ("利益[りえき, りやく]が", "利益[りえき, りやく]が"),
    ("が 寂[さび<br>さみ]しい", "が 寂[さび<br>さみ]しい"),
    # spaces between ASCII words are real
    ("Wi-Fi password を 入力[にゅうりょく]して", "Wi-Fi passwordを 入力[にゅうりょく]して"),
    ("", ""),
]


@pytest.mark.parametrize("raw,expected", CASES)
def test_normalize_furigana(raw, expected):
    assert normalize_furigana(raw) == expected


@pytest.mark.parametrize("raw,expected", CASES)
def test_normalize_is_idempotent(raw, expected):
    assert normalize_furigana(expected) == expected


def test_missing_reading_is_left_for_validation():
    # The space is fixed, but a kanji with no reading can't be invented
    assert normalize_furigana("毎日の社員[しゃいん]") == "毎日の 社員[しゃいん]"
    assert kanji_without_reading("毎日の社員[しゃいん]") == "日毎"
    assert kanji_without_reading("振る舞[ふるま]う") == ""
    assert kanji_without_reading("大雨の 時[とき]は") == "大雨"


def test_plain_text_and_pair_cleanup():
    assert to_plain("山道[やまみち]で<b> 避難[ひなん]</b>した。") == "山道で<b>避難</b>した。"
    # The plain sentence is rebuilt from the furigana one, dropping stray readings
    kanji, furi = clean_sentence_pair("山道で避難[ひなん]した。", "山道[やまみち]で 避難[ひなん]した。")
    assert (kanji, furi) == ("山道で避難した。", "山道[やまみち]で 避難[ひなん]した。")
    # Without a furigana sentence, readings are just stripped from the plain one
    assert clean_sentence_pair("山道で 避難[ひなん]した。", "") == ("山道で避難した。", "")


def test_validator_accepts_kana_inside_a_reading_block():
    from gemini_client import validate_persona_sentence
    ok, errors = validate_persona_sentence(
        {"sent_kanji": "彼は<b>振る舞い</b>が上手だ。", "sent_furigana": " 彼[かれ]は<b> 振る舞[ふるま]い</b>が 上手[じょうず]だ。"},
        "振る舞い",
    )
    assert ok, errors


@pytest.mark.anyio
async def test_persona_sentence_spacing_is_fixed_without_a_retry():
    from unittest.mock import patch
    import json
    from gemini_client import GeminiClient

    g = GeminiClient()
    sloppy = {
        "theme_used": "Riding", "sent_kanji": "山道で<b>避難</b>した。",
        "sent_furigana": "山道[やまみち] で<b>避難[ひなん]</b> した。", "sent_eng": "Took refuge.", "rationale": "",
    }
    with patch.object(g, "_call_gemini", return_value=json.dumps(sloppy, ensure_ascii=False)) as call:
        res = await g.generate_personalized_sentence(vocab_kanji="避難", vocab_furigana="ひなん", vocab_def="evacuation")
    assert call.call_count == 1
    assert res["sentFurigana"] == "山道[やまみち]で<b>避難[ひなん]</b>した。"
    assert res["sentKanji"] == "山道で<b>避難</b>した。"


def test_furigana_fields_are_cleaned_when_written_to_anki():
    from unittest.mock import patch
    from anki_client import AnkiClient

    client = AnkiClient()
    info = [{"fields": {"SentKanji": {}, "SentFurigana": {}, "Notes": {}}}]
    with patch.object(client, "invoke", side_effect=[info, None]) as invoke:
        written = client.update_note_by_role(1, {"sentFurigana": "友達[ともだち] が 出来[でき]る", "sentKanji": "友達 が"})
    assert written["SentFurigana"] == "友達[ともだち]が 出来[でき]る"
    assert written["SentKanji"] == "友達 が"  # plain fields are left alone
    assert invoke.call_args_list[1].kwargs["note"]["fields"]["SentFurigana"] == "友達[ともだち]が 出来[でき]る"


def test_extra_bold_words_are_unbolded():
    from gemini_client import keep_target_bold
    raw = "カフェで<b> 猫[ねこ]</b>が<b> 王様[おうさま]</b>のように<b> 振る舞[ふるま]う</b>。"
    assert keep_target_bold(raw, "振る舞う") == "カフェで 猫[ねこ]が 王様[おうさま]のように<b> 振る舞[ふるま]う</b>。"
    # One bold span, or none containing the target: leave it for validation
    assert keep_target_bold("<b> 猫[ねこ]</b>", "犬") == "<b> 猫[ねこ]</b>"
    assert keep_target_bold("<b>ばかり</b>と<b>だけ</b>", "〜ばかり") == "<b>ばかり</b>とだけ"


def test_reading_after_bold_moves_inside():
    # Anki stops a reading's base at '>', so '<b>接近</b>[せっきん]' would show the reading as text
    assert normalize_furigana("コーナーに<b>接近</b>[せっきん]する。") == "コーナーに<b>接近[せっきん]</b>する。"
    assert normalize_furigana("<b>接近</b> [せっきん]") == "<b>接近[せっきん]</b>"
    assert normalize_furigana("<b> 猫[ねこ]</b>が") == "<b> 猫[ねこ]</b>が"  # already right: unchanged


@pytest.mark.parametrize("raw, fixed", [
    ("東京[とうきょう]大学[だいがく]", "東京[とうきょう] 大学[だいがく]"),
    ("7[しち]人[にん]", "7[しち] 人[にん]"),
    # a space before <b> would show on the card; it goes inside the tag, right before the base
    ("友達[ともだち] <b>接近</b>[せっきん]した", "友達[ともだち]<b> 接近[せっきん]</b>した"),
    ("毎日[まいにち]<b>勉強[べんきょう]</b>する", "毎日[まいにち]<b> 勉強[べんきょう]</b>する"),
    ("<b>猫[ねこ]</b>王様[おうさま]", "<b>猫[ねこ]</b> 王様[おうさま]"),
    ("<b>家族[かぞく]</b>は 7[しち]人[にん]です。", "<b>家族[かぞく]</b>は 7[しち] 人[にん]です。"),
])
def test_blocks_after_blocks_get_one_space(raw, fixed):
    assert normalize_furigana(raw) == fixed
    # Anki consumes that space: every reading sits over the same characters, and no gap shows
    def anki(s):
        return re.sub(r"<[^>]+>", "", ANKI_BLOCK.sub(r"{\1|\2}", s))
    assert anki(fixed) == anki(fixed.replace("] ", "]").replace("<b> ", "<b>"))


@pytest.mark.parametrize("raw, target, bold", [
    ("ボールが<b>当</b>[あ]たって、", "当たる[2]", "<b>当[あ]たって</b>"),  # conjugated: the deck bolds it whole
    ("ボールが<b>当</b>[あ]たると 危[あぶ]ない", "当たる", "<b>当[あ]たる</b>"),  # particle stays out
    ("みんなに<b>好</b>[す]かれる 人[ひと]", "好かれる", "<b>好[す]かれる</b>"),
    ("学校[がっこう]に<b>馴染</b>[なじ]んできた", "馴染む", "<b>馴染[なじ]んできた</b>"),  # godan: む -> ん
    ("紙[かみ]で<b>包</b>[つつ]んで", "包む", "<b>包[つつ]んで</b>"),  # te-form で is not the particle
    ("駅[えき]から<b>出</b>[で]ます", "出る", "<b>出[で]ます</b>"),  # ichidan: る drops
    ("この 店[みせ]は<b>高</b>[たか]いです", "高い", "<b>高[たか]い</b>"),  # polite です stays out
    ("<b>変</b>[へん]なファッション", "変な", "<b>変[へん]な</b>"),
    ("ラックは<b>頑丈</b>[がんじょう]だ", "頑丈", "<b>頑丈[がんじょう]</b>"),  # no okurigana: nothing joins
    ("魚[さかな]が<b>焦[こ]げ</b>てしまった", "焦げる", "<b>焦[こ]げ</b>"),  # reading already inside: left alone
])
def test_misplaced_reading_is_repaired_with_its_okurigana(raw, target, bold):
    from gemini_client import keep_target_bold, validate_persona_sentence
    from furigana import clean_sentence_pair
    kanji, furigana = clean_sentence_pair("", keep_target_bold(raw, target))
    assert re.search(r"<b>.*?</b>", furigana).group(0).replace(" ", "") == bold
    ok, errors = validate_persona_sentence({"sent_kanji": kanji, "sent_furigana": furigana}, re.sub(r"\[\d+\]", "", target))
    assert ok, errors
