"""Kanji meanings and readings from KANJIDIC2 (kanjidic_data.json, CC BY-SA 4.0; see
DATA_SOURCES.md), and splitting a word's reading over its kanji.

Two uses:
- a meaning for kanji that aren't in the learner's RTK deck (睫 in 睫毛 had none, so the
  model guessed "eye");
- telling which part of a word's reading each kanji gives, and whether that reading is the
  kanji's on-reading, its kun-reading, or special to this word. Models get this wrong
  (one called the はら of 腹が立つ irregular), and code can check it against the dictionary.
"""
import json
import os
import re
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kanjidic_data.json")
MAX_MEANINGS = 3

# Sound changes inside words. Rendaku voices the first sound of a non-initial part
# (かみ → がみ); after ん or っ a は-row sound can become p (ほ → ぽ).
_VOICED = dict(zip("かきくけこさしすせそたちつてとはひふへほ", "がぎぐげござじずぜぞだぢづでどばびぶべぼ"))
_VOICED.update({"ち": "じ", "つ": "ず"})  # spelling variants: 鼻血 はなぢ/はなじ
_EXTRA_VOICED = {"ち": "ぢ", "つ": "づ"}
_P_SOUND = dict(zip("はひふへほ", "ぱぴぷぺぽ"))
_SMALL_TSU_FROM = "つちくき"  # 結 けつ → けっ in 結構, 学 がく → がっ in 学校


@lru_cache(maxsize=1)
def _data() -> Dict[str, Dict]:
    try:
        with open(_PATH, encoding="utf-8") as f:
            return json.load(f).get("kanji", {})
    except (OSError, ValueError):
        return {}


def entry(kanji: str) -> Optional[Dict]:
    return _data().get(kanji)


def meaning(kanji: str) -> str:
    """The kanji's first few English meanings ("fur; hair; feather"), or ""."""
    info = entry(kanji) or {}
    return "; ".join(info.get("m", [])[:MAX_MEANINGS])


def to_hiragana(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def _is_kanji(ch: str) -> bool:
    return "㐀" <= ch <= "鿿" or "豈" <= ch <= "﫿" or ch in "々〆ヶ"


# ---- one kanji's possible readings -------------------------------------------------------

def _base_readings(kanji: str) -> List[Tuple[str, str]]:
    """(reading in hiragana, "on"/"kun") as the dictionary lists them. A kun-reading's
    okurigana (the part after '.') is dropped: in 立[た]つ the kanji gives only た."""
    info = entry(kanji) or {}
    out: List[Tuple[str, str]] = []
    for r in info.get("on", []):
        out.append((to_hiragana(r.strip("-")), "on"))
    for r in info.get("kun", []):
        r = r.strip("-")
        stem, _, okuri = r.partition(".")
        out.append((stem, "kun"))
        if okuri:
            out.append((stem + okuri, "kun"))  # a block can cover the okurigana too: 結ぶ[むすぶ]
    seen, unique = set(), []
    for reading, kind in out:
        if reading and (reading, kind) not in seen:
            seen.add((reading, kind))
            unique.append((reading, kind))
    return unique


def _variants(reading: str, initial: bool, final: bool) -> List[Tuple[str, str]]:
    """(form, sound change) for a reading inside a word: as listed, voiced, p-sound, or with
    its last sound swallowed by a small っ."""
    forms = [(reading, "")]
    if not initial:
        first = reading[0]
        if first in _VOICED:
            forms.append((_VOICED[first] + reading[1:], "voiced"))
        if first in _EXTRA_VOICED:
            forms.append((_EXTRA_VOICED[first] + reading[1:], "voiced"))
        if first in _P_SOUND:
            forms.append((_P_SOUND[first] + reading[1:], "p-sound"))
    if not final and len(reading) >= 2:
        for form, change in list(forms):
            if form[-1] in _SMALL_TSU_FROM:
                forms.append((form[:-1] + "っ", (change + ", " if change else "") + "small っ"))
    return forms


# ---- splitting a word's reading ----------------------------------------------------------

def _align(chars: str, reading: str, first_index: int, word_len: int) -> Optional[List[Dict]]:
    """Every character of `chars` given its share of `reading`, each kanji by one of its
    dictionary readings (sound changes allowed) and each kana by itself. None if impossible."""
    @lru_cache(maxsize=None)
    def go(i: int, j: int) -> Optional[Tuple]:
        if i == len(chars):
            return () if j == len(reading) else None
        ch = chars[i]
        if not _is_kanji(ch):
            kana = to_hiragana(ch)
            if reading.startswith(kana, j):
                rest = go(i + 1, j + len(kana))
                return None if rest is None else rest  # kana in a block aren't reported
            return None
        source = chars[i - 1] if ch == "々" and i else ch
        index = first_index + i
        options = []
        for base, kind in _base_readings(source):
            for form, change in _variants(base, initial=index == 0, final=index == word_len - 1):
                if reading.startswith(form, j):
                    options.append((form, kind, base, change))
        # Plain readings first, then the longest: 結構 is けっ+こう, not a guess at something odder
        options.sort(key=lambda o: (bool(o[3]), -len(o[0])))
        for form, kind, base, change in options:
            rest = go(i + 1, j + len(form))
            if rest is not None:
                part = {"kanji": ch, "reading": form, "type": kind}
                if change:
                    part["from"] = base
                    part["change"] = change
                return (part,) + rest
        return None

    found = go(0, 0)
    return list(found) if found is not None else None


def split_block(base: str, reading: str, first_index: int = 0, word_len: int = 0) -> List[Dict]:
    """The reading of one furigana block (base 結構, reading けっこう) split over its kanji.

    Kanji whose share can't be explained by the dictionary form one "special" part (a reading
    that belongs to the word, like 今日 きょう), kept as small as possible: in 睫毛 (まつげ)
    only 睫 is special, since げ is 毛 (け) voiced."""
    reading = to_hiragana(reading)
    word_len = word_len or len(base)
    whole = _align(base, reading, first_index, word_len)
    if whole is not None:
        return whole
    kanji_at = [i for i, c in enumerate(base) if _is_kanji(c)]
    best = None
    for a in range(len(kanji_at)):
        for b in range(a, len(kanji_at)):
            if best is not None and b - a >= best[0]:
                break
            start, end = kanji_at[a], kanji_at[b] + 1
            for x in range(len(reading) + 1):
                left = _align(base[:start], reading[:x], first_index, word_len)
                if left is None:
                    continue
                for y in range(len(reading), x, -1):
                    right = _align(base[end:], reading[y:], first_index + end, word_len)
                    if right is None:
                        continue
                    special = {"kanji": base[start:end], "reading": reading[x:y], "type": "special"}
                    best = (b - a, left + [special] + right)
                    break
                if best is not None and best[0] == b - a:
                    break
    if best is not None:
        return best[1]
    return [{"kanji": "".join(c for c in base if _is_kanji(c)), "reading": reading, "type": "special"}]


_BLOCK = re.compile(r"([^\s>\[\]・/、,]+?)\[([^\]]+)\]")


def reading_parts(word: str, furigana: str) -> List[Dict]:
    """Each kanji's share of the word's reading, from the card's furigana
    (結構[けっこう], 腹[はら]が 立[た]つ). Only the first form of the word is used when the card
    lists several (介護士[かいごし]・ 介護士[かいごし]さん). Empty when there is nothing to split."""
    text = re.sub(r"<[^>]+>", "", furigana or "")
    text = re.split(r"[・/／]", text, maxsplit=1)[0]
    parts: List[Dict] = []
    for m in _BLOCK.finditer(text):
        base, reading = m.group(1), m.group(2).strip()
        # Kana written in front of the block without a space ('お茶[ちゃ]') aren't in its reading
        base = re.sub(r"^[^㐀-鿿豈-﫿々〆ヶ0-9０-９]+", "", base)
        if not base or not any(_is_kanji(c) for c in base):
            continue
        index = word.find(base)
        parts += split_block(base, reading, max(0, index), len(word) if index >= 0 else len(base))
    return parts


# ---- words the learner already knows, as anchors for readings ------------------------------

MAX_ANCHORS = 2


def first_form(text: str) -> str:
    """The first of several forms a card lists ('介護士/介護士さん', '介護士[かいごし]・ ...')."""
    return re.split(r"[・/／]", re.sub(r"<[^>]+>", "", text or ""), maxsplit=1)[0].strip()


def word_reading(furigana: str) -> str:
    """The whole word in kana, from its furigana: '結果[けっか]' → けっか, '立[た]つ' → たつ."""
    text = first_form(furigana)
    text = re.sub(r"[＜<(（][^＞>)）]*[＞>)）]", "", text)  # ＜する＞, (する)
    text = _BLOCK.sub(lambda m: m.group(2), text)
    return "".join(c for c in to_hiragana(text) if "ぁ" <= c <= "ゖ" or c == "ー")


AnchorIndex = Dict[Tuple[str, str], List[Tuple[str, str, str]]]


def build_anchor_index(words) -> AnchorIndex:
    """{(kanji, reading): [(word, word in kana, reading as said in that word)]} from
    (word, furigana) pairs, e.g. the learner's mature cards. Special readings are left out:
    they don't carry over to other words."""
    index: AnchorIndex = {}
    for word, furigana in words:
        word = first_form(word)
        kana = word_reading(furigana)
        if not word or not kana or len(word) > 6:
            continue
        for part in reading_parts(word, furigana):
            if part["type"] == "special" or len(part["kanji"]) != 1:
                continue
            key = (part["kanji"], part.get("from") or part["reading"])
            entry = (word, kana, part["reading"])
            if entry not in index.setdefault(key, []):
                index[key].append(entry)
    return index


def with_anchors(parts: List[Dict], index: Optional[AnchorIndex], word: str) -> List[Dict]:
    """`parts` with up to two `known_words` each: other words from `index` with the same kanji
    and reading, said the same way first (けっ in 結構 → 結果 (けっか) before 結論 (けつろん))."""
    if not index:
        return parts
    word = first_form(word)
    out = []
    for part in parts:
        part = dict(part)
        if part["type"] in ("on", "kun") and len(part["kanji"]) == 1:
            # Not the word itself or a longer word built on it (留守番 for 留守): a different context anchors better
            found = [e for e in index.get((part["kanji"], part.get("from") or part["reading"]), []) if word not in e[0]]
            found.sort(key=lambda e: (e[2] != part["reading"], len(e[0]), e[0]))
            if found:
                part["known_words"] = [f"{w} ({k})" for w, k, _ in found[:MAX_ANCHORS]]
        out.append(part)
    return out
