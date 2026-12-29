"""Duplicate finder: words in one set of decks that you already have in another.

Matching the spelling is the easy part. The same spelling can be a different word (弾く is
ひく or はじく) or teach a new meaning (破る "to tear" / "to defeat"), and Tango decks split a
word into one card per meaning (引く[1] … 引く[6]). So every extra card is compared on its
own and sorted into one of three kinds: `same`, `meaning` or `reading`.

Nothing is deleted. An extra card is suspended and its note tagged, so it can be restored.
See docs/design/0007-duplicate-finder.md.
"""
import html
import itertools
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import kanjidic
from anki_client import word_forms

SUSPENDED_TAG = "dup::suspended"  # suspended here as a duplicate; Restore looks for it
KEEP_TAG = "dup::keep"  # looked at and kept, so it isn't offered again
KINDS = ("same", "meaning", "reading")
UPCOMING_SHARE = 0.9  # a deck with at least this share of new cards hasn't been started yet

_JAPANESE = re.compile(r"[぀-ヿ㐀-鿿々]")
_TAG = re.compile(r"<[^>]+>")
_BREAK = re.compile(r"<br\s*/?>|</div>|</p>|</li>", re.I)


# ---- readings ----------------------------------------------------------------------------

_FURIGANA_BLOCK = re.compile(r"([^\s\[\]]+)\[([^\]]*)\]")
_READING_SEPARATORS = re.compile(r"[・/／,、;；]")
_NOT_READING = re.compile(r"[＜<][^＞>]*[＞>]")  # ＜する＞, ＜な＞


def _is_kana(ch: str) -> bool:
    return "ぁ" <= ch <= "ゖ" or ch == "ー"


def _block_readings(base: str, reading: str) -> List[str]:
    """What a furigana block can read as: 摘[つま,つ] → つま, つ. Kana written before the kanji
    (お釣[つ]) isn't covered by the reading, so it is kept."""
    lead = re.match(r"[ぁ-ゖァ-ヶー]*", base).group(0)
    rest = base[len(lead):]
    lead = kanjidic.to_hiragana(lead)
    whole_word = not rest or re.search(r"[ぁ-ゖ]", rest)  # 打ち合わせ[うちあわせ]
    out = []
    for r in _READING_SEPARATORS.split(kanjidic.to_hiragana(reading)):
        r = r.strip()
        if r:
            out.append(r if whole_word or (lead and r.startswith(lead)) else lead + r)
    return out or [lead]


def readings(word: str, furigana: str) -> Set[str]:
    """Every reading a card gives its word, in hiragana. Empty when the card doesn't say
    (a kanji word with no furigana), which counts as "unknown", never as "different"."""
    text = html.unescape(furigana or "") or html.unescape(word or "")
    # A line break inside [...] separates two readings (開[あ<br>ひら]く), like a comma
    text = re.sub(r"\[[^\]]*\]", lambda m: _BREAK.sub(",", m.group(0)), text)
    text = _TAG.sub("", _BREAK.sub("・", text))
    text = _NOT_READING.sub("", text).translate(str.maketrans("（）［］", "()[]"))
    text = re.sub(r"\[\d+\]", "", text)  # homonym markers: 甘い[2]

    pieces: List[List[str]] = []
    pos = 0
    for m in _FURIGANA_BLOCK.finditer(text):
        pieces += [[text[pos:m.start()]], _block_readings(m.group(1), m.group(2))]
        pos = m.end()
    pieces.append([text[pos:]])

    found: Set[str] = set()
    for combo in itertools.islice(itertools.product(*pieces), 32):
        for alt in _READING_SEPARATORS.split(kanjidic.to_hiragana("".join(combo))):
            for form in (re.sub(r"\([^()]*\)", "", alt), alt):  # (お)みあい(する): with and without
                if any(kanjidic._is_kanji(c) for c in form):
                    continue
                kana = "".join(c for c in form if _is_kana(c))
                if kana:
                    found.add(kana)
    return found


def same_reading(a: Set[str], b: Set[str]) -> bool:
    return not a or not b or bool(a & b)


# ---- meanings ----------------------------------------------------------------------------

# Words that say nothing about the meaning on their own
_FILLER = frozenset("""
a an the to be is are was been being of or and in on at by for from with into as that this it its
one ones someone somebody something sb sth etc eg ie esp especially usually often used when who
what which very quite more most not no non do does did done have has had get gets got getting
become becoming make makes made making thing things person people act state way sort kind
n v adj adv noun verb adjective adverb intransitive transitive suru
""".split()) - {"on"}
# These change a verb's meaning ("turn" / "turn on"), so they never count as a spare word
_PARTICLES = frozenset("on up out down off over away back".split())
_GLOSS_SEPARATORS = re.compile(r"[;,/・。、；，\n|]|(?:^|\s)\(?\d+[.)]\s|\bor\b")
_SUFFIXES = ("ations", "ation", "ically", "ally", "ic", "ingly", "ings", "ing", "ments", "ment", "ness", "edly", "ies", "ied",
             "able", "ible", "ed", "es", "ly", "s", "e", "y")


def _stem(word: str) -> str:
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[:-len(suffix)]
            break
    return word[:-1] if len(word) > 4 and word[-1] == word[-2] else word  # stopp(ed) → stop


def glosses(definition: str) -> List[frozenset]:
    """A definition's separate meanings, each as its content words: "to tear; to rip (paper)"
    → {tear}, {rip}. A gloss with only filler words keeps them, so "to do" still compares."""
    text = _TAG.sub(" ", _BREAK.sub(";", html.unescape(definition or "")))
    text = re.sub(r"\([^()]*\)|（[^（）]*）|\[[^\]]*\]", " ", text).lower()
    out = []
    for part in _GLOSS_SEPARATORS.split(text):
        words = re.findall(r"[a-z]+", part.replace("'", "").replace("’", ""))
        content = [w for w in words if w not in _FILLER] or [w for w in words if w != "to"]
        if content:
            out.append(frozenset(w if w in _PARTICLES else _stem(w) for w in content))
    return out


def _gloss_known(gloss: frozenset, known: List[frozenset]) -> bool:
    """A gloss is known when one gloss of the other card says the same with at most one word
    more or less: "amount of money" / "money amount", "declining birthrate(s)"."""
    return any(gloss == k or ((gloss <= k or k <= gloss) and len(gloss ^ k) <= 1 and not (gloss ^ k) & _PARTICLES)
               for k in known)


def same_meaning(extra: str, known: str, numbered: bool = False) -> bool:
    """True when the card you have gives the extra card's first meaning, or at least half of
    them. A numbered card (道[2] "road (e.g. to victory), course, way") is one meaning picked
    out of several, and its first gloss is often the plain word's, so only the half counts.

    Strict on purpose: synonyms (response / answer) land in "check the meaning", where they
    cost one look. The other mistake would hide a meaning you haven't learned."""
    new, old = glosses(extra), glosses(known)
    if not new or not old:
        return False
    if not numbered and _gloss_known(new[0], old):
        return True
    return 2 * sum(_gloss_known(g, old) for g in new) >= len(new)


# ---- the scan ----------------------------------------------------------------------------

def is_vocab(note: Dict[str, Any]) -> bool:
    """Japanese vocabulary; a grammar card (〜ばかり) is no duplicate of the word ばかり."""
    return not note["isGrammar"] and bool(_JAPANESE.search(note["word"]))


def deck_summary(notes: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    decks: Dict[str, Dict[str, Any]] = {}
    for n in notes:
        d = decks.setdefault(n["deckName"], {"name": n["deckName"], "total": 0, "new": 0})
        d["total"] += 1
        d["new"] += n["status"] == "new"
    for d in decks.values():
        d["upcoming"] = d["new"] >= UPCOMING_SHARE * d["total"]
    return sorted(decks.values(), key=lambda d: d["name"])


_NUMBER = re.compile(r"\[\d+\]")


def compare(extra: Dict[str, Any], known: List[Dict[str, Any]]) -> str:
    numbered = bool(_NUMBER.search(extra["word"]))
    reading = readings(extra["word"], extra["furigana"])
    alike = [k for k in known if same_reading(reading, readings(k["word"], k["furigana"]))]
    if not alike:
        return "reading"
    return "same" if any(same_meaning(extra["definition"], k["definition"], numbered) for k in alike) else "meaning"


def _split_senses_need_a_look(items: List[Dict[str, Any]]) -> None:
    """滑る[2] and 滑る[3] both say "slip", but the deck split them because they differ, and only
    their sentences show how. The definition can't settle those, so they need a look."""
    groups: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = {}
    for i in items:
        word = i["extra"]["word"]
        if i["kind"] == "same" and _NUMBER.search(word):
            key = (i["extra"]["deckName"], _NUMBER.sub("", word), " ".join(i["extra"]["definition"].lower().split()))
            groups.setdefault(key, []).append(i)
    for group in groups.values():
        if len(group) > 1:
            for i in group:
                i["kind"] = "meaning"


def scan(notes: List[Dict[str, Any]], targets: Iterable[str], against: Iterable[str]) -> List[Dict[str, Any]]:
    """The cards in `targets` whose word is also on an active card in one of the `against` decks.

    A deck can be in both lists (N1 against N2 as well as your studied decks). The later deck's
    card is then the extra one, going by deck order in Anki. A card listed as `same` never
    counts as the one you keep, so suspending every `same` card leaves an active card of each word.
    """
    targets, against = set(targets), set(against)
    by_form: Dict[str, List[Dict[str, Any]]] = {}
    for n in notes:
        if n["deckName"] in against and not n["suspended"]:
            for form in word_forms(n["word"]):
                by_form.setdefault(form, []).append(n)

    items: List[Dict[str, Any]] = []
    extras: Set[int] = set()
    for n in sorted((n for n in notes if n["deckName"] in targets), key=lambda n: n["deckName"]):
        marked = SUSPENDED_TAG in n["tags"] and n["suspended"]
        if n["suspended"] and not marked:
            continue  # suspended for another reason; not ours to list
        known = {k["noteId"]: k for form in word_forms(n["word"]) for k in by_form.get(form, [])
                 if k["noteId"] not in extras
                 and (k["deckName"] < n["deckName"] or k["deckName"] not in targets)}
        if not known:
            if marked:  # its twin is gone or suspended now; keep it listed so it can be restored
                items.append({"kind": "same", "state": "suspended", "extra": n, "known": []})
            continue
        cards = sorted(known.values(), key=lambda k: k["deckName"])
        state = "suspended" if marked else "kept" if KEEP_TAG in n["tags"] else "open"
        kind = compare(n, cards)
        if state == "suspended" or (state == "open" and kind == "same"):
            extras.add(n["noteId"])
        items.append({"kind": kind, "state": state, "extra": n, "known": cards})
    _split_senses_need_a_look(items)
    items.sort(key=lambda i: (i["extra"]["deckName"], sorted(word_forms(i["extra"]["word"]))[0], i["extra"]["word"]))
    return items


# ---- API ---------------------------------------------------------------------------------

class DuplicateNotesRequest(BaseModel):
    noteIds: List[int] = Field(min_length=1, max_length=5000)


def _split_decks(value: Optional[str]) -> Optional[List[str]]:
    return None if value is None else [d for d in value.split("\n") if d]


def create_router(anki, to_http_error: Callable[[Exception], HTTPException]) -> APIRouter:
    router = APIRouter(prefix="/api/duplicates")

    @router.get("")
    def find(targets: Optional[str] = None, against: Optional[str] = None):
        """Duplicates in `targets` (newline-separated deck names; default: decks you haven't
        started) of words in `against` (default: every other deck)."""
        try:
            notes = [n for n in anki.notes_for_duplicates() if is_vocab(n)]
        except Exception as e:
            raise to_http_error(e)
        decks = deck_summary(notes)
        target_names = _split_decks(targets)
        if target_names is None:
            target_names = [d["name"] for d in decks if d["upcoming"]]
        against_names = _split_decks(against)
        if against_names is None:
            against_names = [d["name"] for d in decks if d["name"] not in target_names]
        return {"decks": decks, "targets": target_names, "against": against_names,
                "items": scan(notes, target_names, against_names)}

    def act(action: Callable[[List[int]], int], req: DuplicateNotesRequest) -> Dict[str, Any]:
        try:
            return {"success": True, "changed": action(list(dict.fromkeys(req.noteIds)))}
        except Exception as e:
            raise to_http_error(e)

    @router.post("/suspend")
    def suspend(req: DuplicateNotesRequest):
        """Suspends the notes' cards and tags them, so restore can undo it."""
        return act(lambda ids: anki.suspend_notes(ids, SUSPENDED_TAG), req)

    @router.post("/restore")
    def restore(req: DuplicateNotesRequest):
        """Undoes suspend, only for notes that still carry its tag."""
        return act(lambda ids: anki.unsuspend_notes(ids, SUSPENDED_TAG), req)

    @router.post("/keep")
    def keep(req: DuplicateNotesRequest):
        return act(lambda ids: anki.tag_notes(ids, KEEP_TAG), req)

    @router.post("/unkeep")
    def unkeep(req: DuplicateNotesRequest):
        return act(lambda ids: anki.untag_notes(ids, KEEP_TAG), req)

    return router
