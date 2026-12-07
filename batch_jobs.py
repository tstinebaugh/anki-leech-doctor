"""Background batch jobs: mnemonics and example sentences for many notes, several per request.

A job is an Anki search plus settings. The runner (one asyncio task in the server) loads
the matching notes once, then asks Gemini for `chunk_size` notes per request until every
note is done, the daily batch budget is spent, or every model is out of quota. Then it
waits for the quota reset (midnight Pacific) and carries on by itself. Jobs and results
live in SQLite (db.BatchJob / db.BatchItem), so a restart loses nothing.

Results either wait for review on the Batch screen ("review") or are written to Anki as
they arrive ("auto"). Written notes get the tag ai::mnemonic and/or ai::sentence, which
new jobs use to skip notes that are already done. Meaning-first mnemonics (the "v2" format)
are tagged ai::mnemonic::v2 instead, so the two formats can be compared and old notes
upgraded: a job that replaces mnemonics redoes every note not yet in its own format.
"""
import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select

import kanjidic
import mnemonic_prompt
import model_catalog
from config_defaults import DEFAULT_CONFIG
from batch_prompts import MODES
from db import BatchItem, BatchJob, Database, GeminiCall, utcnow
from gemini_client import GeminiBusyError, GeminiQuotaError, quota_day_start, seconds_until_quota_reset

logger = logging.getLogger(__name__)

PART_TAGS = {"mnemonic": "ai::mnemonic", "sentence": "ai::sentence"}
MNEMONIC_V2_TAG = "ai::mnemonic::v2"
# Words the learner knows well, used to anchor a meaning-first mnemonic's readings
ANCHOR_QUERY = "prop:ivl>=21 -is:suspended -tag:leech"
ANCHOR_REFRESH = 6 * 3600   # seconds before the known-word index is built again
DEFAULT_CHUNK_SIZE = 8
MAX_CHUNK_SIZE = 20
MAX_ATTEMPTS = 3            # requests a note may take part in before it is marked failed
# Bumped when kanji lookups change (parts split differently, wrong cards rejected): cards a
# job saved with an older lookup are looked up again before their next request.
KANJI_LOOKUP_VERSION = 2
MAX_NOTES_PER_JOB = 5000
DEFAULT_DAILY_BUDGET = DEFAULT_CONFIG["batchDailyBudget"]
PAUSE_BETWEEN_REQUESTS = 4.0  # seconds; the free tier also limits requests per minute
ANKI_RETRY_DELAY = 120      # seconds before trying again when Anki isn't reachable
FAILURE_PAUSE_AFTER = 4     # consecutive failed requests before a job pauses itself
IDLE_WAKE = 300             # seconds the runner sleeps when nothing is due

ACTIVE = ("queued", "running", "waiting")
ITEM_STATUSES = ("pending", "ready", "applied", "failed", "skipped")


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


class BatchStore:
    """Database access for jobs and items."""

    def __init__(self, database: Database):
        self.db = database

    # ---- jobs --------------------------------------------------------------------------

    def create_job(self, name: str, query: str, mode: str, apply_mode: str, chunk_size: int, settings: Dict) -> int:
        now = utcnow()
        with self.db.Session.begin() as s:
            job = BatchJob(
                name=name, query=query, mode=mode, apply_mode=apply_mode, chunk_size=chunk_size,
                settings=json.dumps(settings, ensure_ascii=False), status="queued", requests=0,
                created_at=now, updated_at=now,
            )
            s.add(job)
            s.flush()
            return job.id

    def job(self, job_id: int) -> Optional[BatchJob]:
        with self.db.Session() as s:
            return s.get(BatchJob, job_id)

    def update_job(self, job_id: int, **fields) -> None:
        fields["updated_at"] = utcnow()
        if fields.get("last_error"):
            fields["last_error"] = str(fields["last_error"])[:1000]
        with self.db.Session.begin() as s:
            job = s.get(BatchJob, job_id)
            if job:
                for k, v in fields.items():
                    setattr(job, k, v)

    def delete_job(self, job_id: int) -> None:
        with self.db.Session.begin() as s:
            s.execute(delete(BatchItem).where(BatchItem.job_id == job_id))
            s.execute(delete(BatchJob).where(BatchJob.id == job_id))

    def jobs(self) -> List[BatchJob]:
        with self.db.Session() as s:
            return list(s.execute(select(BatchJob).order_by(BatchJob.id.desc())).scalars())

    def next_due_job(self, now: datetime) -> Optional[BatchJob]:
        """The oldest active job whose wait (quota, busy models, Anki offline) is over."""
        with self.db.Session() as s:
            return s.execute(
                select(BatchJob)
                .where(BatchJob.status.in_(ACTIVE), (BatchJob.resume_at.is_(None)) | (BatchJob.resume_at <= now))
                .order_by(BatchJob.id)
                .limit(1)
            ).scalar_one_or_none()

    def next_wake(self) -> Optional[datetime]:
        with self.db.Session() as s:
            return s.execute(select(func.min(BatchJob.resume_at)).where(BatchJob.status.in_(ACTIVE))).scalar()

    def counts(self) -> Dict[int, Dict[str, int]]:
        """Items per status for every job: {job id: {"pending": 3, "ready": 5, ...}}."""
        with self.db.Session() as s:
            rows = s.execute(select(BatchItem.job_id, BatchItem.status, func.count()).group_by(BatchItem.job_id, BatchItem.status))
            out: Dict[int, Dict[str, int]] = {}
            for job_id, status, n in rows:
                out.setdefault(job_id, {st: 0 for st in ITEM_STATUSES})[status] = n
            return out

    # ---- items -------------------------------------------------------------------------

    def notes_in_active_jobs(self) -> set:
        """Notes another job will still write: pending or awaiting review."""
        with self.db.Session() as s:
            return set(s.execute(
                select(BatchItem.note_id)
                .join(BatchJob, BatchJob.id == BatchItem.job_id)
                .where(BatchItem.status.in_(("pending", "ready")), BatchJob.status.not_in(("cancelled",)))
            ).scalars())

    def add_items(self, job_id: int, items: List[Dict[str, Any]]) -> None:
        with self.db.Session.begin() as s:
            for it in items:
                s.add(BatchItem(
                    job_id=job_id, note_id=it["noteId"], card_id=it.get("cardId"), vocab=it["vocabKanji"][:200],
                    status="pending", card=json.dumps(it, ensure_ascii=False), attempts=0,
                ))

    def pending(self, job_id: int, limit: int) -> List[BatchItem]:
        with self.db.Session() as s:
            return list(s.execute(
                select(BatchItem)
                .where(BatchItem.job_id == job_id, BatchItem.status == "pending")
                .order_by(BatchItem.id)
                .limit(limit)
            ).scalars())

    def item(self, item_id: int) -> Optional[BatchItem]:
        with self.db.Session() as s:
            return s.get(BatchItem, item_id)

    def items(self, job_id: int, status: Optional[str], offset: int, limit: int) -> List[BatchItem]:
        query = select(BatchItem).where(BatchItem.job_id == job_id)
        if status:
            query = query.where(BatchItem.status == status)
        with self.db.Session() as s:
            return list(s.execute(query.order_by(BatchItem.id).offset(offset).limit(limit)).scalars())

    def update_item(self, item_id: int, **fields) -> None:
        if fields.get("error"):
            fields["error"] = str(fields["error"])[:2000]
        with self.db.Session.begin() as s:
            item = s.get(BatchItem, item_id)
            if item:
                for k, v in fields.items():
                    setattr(item, k, v)

    def reset_items(self, job_id: int, statuses: tuple) -> int:
        """Puts failed (or other) items back in the queue with fresh attempts."""
        with self.db.Session.begin() as s:
            items = s.execute(
                select(BatchItem).where(BatchItem.job_id == job_id, BatchItem.status.in_(statuses))
            ).scalars().all()
            for it in items:
                it.status, it.attempts, it.error = "pending", 0, None
            return len(items)

    def regenerate_ready(self, job_id: int, parts: List[str]) -> int:
        """Puts every result waiting for review back in the queue, dropping `parts` of it
        (the parts kept, e.g. a sentence when only mnemonics are redone, aren't asked for again)."""
        with self.db.Session.begin() as s:
            items = s.execute(
                select(BatchItem).where(BatchItem.job_id == job_id, BatchItem.status == "ready")
            ).scalars().all()
            for it in items:
                if "mnemonic" in parts:
                    it.mnemonic = None
                if "sentence" in parts:
                    it.sentence = None
                it.status, it.attempts, it.error, it.generated_at = "pending", 0, None, None
            return len(items)

    def ready_ids(self, job_id: int) -> List[int]:
        with self.db.Session() as s:
            return list(s.execute(
                select(BatchItem.id).where(BatchItem.job_id == job_id, BatchItem.status == "ready").order_by(BatchItem.id)
            ).scalars())

    # ---- quota -------------------------------------------------------------------------

    def batch_requests_today(self) -> int:
        """Gemini requests batch jobs used this quota day (answered ones are what Google counts).
        The OpenAI-compatible fallback provider has its own limits and isn't counted."""
        with self.db.Session() as s:
            return s.execute(
                select(func.count()).where(
                    GeminiCall.task == "batch",
                    GeminiCall.http_status == 200,
                    GeminiCall.started_at >= quota_day_start(),
                    GeminiCall.model.not_like(f"{model_catalog.PROVIDER_PREFIX}%"),
                )
            ).scalar() or 0


def mnemonic_tag(style: Optional[str]) -> str:
    """The tag a note gets for a mnemonic in this style: one per format."""
    return MNEMONIC_V2_TAG if mnemonic_prompt.is_meaning_first(style) else PART_TAGS["mnemonic"]


def _has_mnemonic_tag(lower_tags: set) -> bool:
    return any(t == PART_TAGS["mnemonic"] or t.startswith(PART_TAGS["mnemonic"] + "::") for t in lower_tags)


def needed_parts(mode: str, tags: List[str], skip_done: bool, notes: str = "", replace: bool = False,
                 style: Optional[str] = None) -> List[str]:
    """The parts a note still needs. With skip_done, a part is done when the note has its tag,
    and a mnemonic also when one is already saved in the notes (saved from the card screen or
    by older versions, which tagged ai-mnemonic-reviewed instead): a job would add a second.
    A job that replaces mnemonics redoes every note whose mnemonic isn't in the job's own
    format yet (its tag, or for meaning-first also its heading): that is how old notes are upgraded."""
    lower = {t.lower() for t in tags}

    def done(part: str) -> bool:
        if part == "sentence":
            return PART_TAGS["sentence"] in lower
        if replace:
            return mnemonic_tag(style) in lower or (
                mnemonic_prompt.is_meaning_first(style) and mnemonic_prompt.has_meaning_first(notes))
        return _has_mnemonic_tag(lower) or bool(mnemonic_prompt.split_saved_mnemonics(notes or "")[1].strip())

    return [p for p in MODES[mode] if not (skip_done and done(p))]


def job_style(job: Optional[BatchJob]) -> Optional[str]:
    return json.loads(job.settings or "{}").get("mnemonicStyle") if job else None


def item_needs(item: BatchItem, mode: str) -> List[str]:
    """Parts this item still lacks (a retry asks only for what failed last time)."""
    card = json.loads(item.card or "{}")
    wanted = card.get("needs") or list(MODES[mode])
    have = {"mnemonic": bool(item.mnemonic), "sentence": bool(item.sentence)}
    return [p for p in wanted if not have[p]]


def replaces_mnemonic(job: Optional[BatchJob]) -> bool:
    """Whether the job's mnemonics replace the ones already in the notes (instead of adding below)."""
    return bool(job and json.loads(job.settings or "{}").get("replaceMnemonic"))


def describe_item(item: BatchItem, replace: bool = False) -> Dict[str, Any]:
    card = json.loads(item.card or "{}")
    old_mnemonic = mnemonic_prompt.split_saved_mnemonics(card.get("notes", ""))[1] if replace else ""
    return {
        "id": item.id,
        "noteId": item.note_id,
        "cardId": item.card_id,
        "vocab": item.vocab,
        "status": item.status,
        "reading": card.get("vocabFurigana", ""),
        "meaning": card.get("vocabDef", ""),
        "deckName": card.get("deckName", ""),
        "needs": card.get("needs", []),
        "isGrammar": card.get("isGrammar", False),
        "oldSentence": {"sentKanji": card.get("sentKanji", ""), "sentFurigana": card.get("sentFurigana", ""),
                        "sentEng": card.get("sentEng", "")},
        "mnemonic": item.mnemonic,
        "replacesMnemonic": old_mnemonic if item.mnemonic else "",
        "sentence": json.loads(item.sentence) if item.sentence else None,
        "error": item.error,
        "attempts": item.attempts,
        "generatedAt": _iso(item.generated_at),
        "appliedAt": _iso(item.applied_at),
    }


class BatchRunner:
    """Works through active jobs one request at a time, in a single background task."""

    def __init__(self, store_factory, gemini, anki, kanji_lookup=None):
        self._store_factory = store_factory
        self.gemini = gemini
        self.anki = anki
        self.kanji_lookup = kanji_lookup  # (kanji list) -> details; None = AI decomposition only
        self._wake = asyncio.Event()
        self._task: Optional[asyncio.Task] = None
        self._failures: Dict[int, int] = {}
        self._chunk_override: Dict[int, int] = {}
        self.current_job_id: Optional[int] = None
        self.activity = "Idle"
        self._anchors: Optional[kanjidic.AnchorIndex] = None
        self._anchors_at = 0.0

    @property
    def store(self) -> BatchStore:
        return self._store_factory()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="batch-runner")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def wake(self) -> None:
        self._wake.set()

    async def _loop(self) -> None:
        logger.info("Batch runner started")
        while True:
            try:
                job = self.store.next_due_job(utcnow())
                if job is None:
                    self.current_job_id, self.activity = None, "Idle"
                    await self._sleep_until(self.store.next_wake())
                    continue
                self.current_job_id = job.id
                await self.step(job)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Batch runner step failed")
                await asyncio.sleep(10)

    async def _sleep_until(self, when: Optional[datetime]) -> None:
        timeout = IDLE_WAKE
        if when is not None:
            timeout = max(1.0, min(IDLE_WAKE, (when - utcnow()).total_seconds()))
        self._wake.clear()
        try:
            await asyncio.wait_for(self._wake.wait(), timeout)
        except asyncio.TimeoutError:
            pass

    # ---- one step ----------------------------------------------------------------------

    async def step(self, job: BatchJob) -> None:
        """Does the next piece of work for a job: load its notes, or one Gemini request."""
        store = self.store
        if job.status == "queued":
            await self._load(job)
            return
        if job.status == "waiting":
            store.update_job(job.id, status="running", resume_at=None)

        budget = self.daily_budget()
        if budget and store.batch_requests_today() >= budget:
            resume = utcnow() + timedelta(seconds=seconds_until_quota_reset())
            store.update_job(job.id, status="waiting", resume_at=resume,
                             last_error=f"Today's batch budget of {budget} requests is used up.")
            self.activity = "Waiting for tomorrow's quota"
            return

        size = self._chunk_override.get(job.id, job.chunk_size)
        items = store.pending(job.id, size)
        if not items:
            store.update_job(job.id, status="done", finished_at=utcnow(), resume_at=None)
            self.activity = f"Finished “{job.name}”"
            logger.info(f"Batch job {job.id} ({job.name}) finished")
            return

        settings = json.loads(job.settings or "{}")
        stored = await self._with_part_keywords(items, job.mode)
        meaning_first = mnemonic_prompt.is_meaning_first(settings.get("mnemonicStyle"))
        anchors = await self.anchor_index() if meaning_first else None
        cards, sent = [], []
        for it in items:
            card = stored[it.id]
            needs = item_needs(it, job.mode)
            if not needs:  # everything already there: nothing to ask for
                store.update_item(it.id, status="ready", error=None, generated_at=utcnow())
                continue
            sent.append(it)
            card = {
                **card, "id": it.id, "needs": needs, "type": "grammar" if card.get("isGrammar") else "vocab",
                "kanji": card.get("kanjiDetails") or {}, "fix": it.error if it.attempts else None,
                "final": it.attempts + 1 >= MAX_ATTEMPTS,
            }
            if meaning_first and "mnemonic" in needs and not card.get("isGrammar"):
                card["readingParts"] = kanjidic.with_anchors(
                    kanjidic.reading_parts(card.get("vocabKanji", ""), card.get("vocabFurigana", "")),
                    anchors, card.get("vocabKanji", ""))
            cards.append(card)
        if not cards:
            await self._auto_apply(job, [it.id for it in items])
            return

        self.activity = f"Asking Gemini for {len(cards)} cards ({job.name})"
        try:
            results = await self.gemini.generate_batch(
                cards,
                personas=settings.get("personas"),
                jlpt_level=settings.get("jlptLevel"),
                mnemonic_style=settings.get("mnemonicStyle"),
                tone=settings.get("mnemonicTone"),
            )
        except GeminiQuotaError as e:
            resume = datetime.fromtimestamp(e.available_at, timezone.utc)
            store.update_job(job.id, status="waiting", resume_at=resume, last_error=str(e))
            self.activity = "Every model is out of quota; waiting"
            return
        except GeminiBusyError as e:
            store.update_job(job.id, resume_at=utcnow() + timedelta(seconds=max(30, e.retry_after)),
                             last_error="Gemini is busy; trying again shortly.")
            return
        except Exception as e:
            self._count_request(job.id)
            self._request_failed(job, sent, str(e))
            return

        self._count_request(job.id)
        self._failures.pop(job.id, None)
        store.update_job(job.id, last_error=None, resume_at=utcnow() + timedelta(seconds=PAUSE_BETWEEN_REQUESTS))
        await self._save_results(job, sent, results)

    async def _with_part_keywords(self, items: List[BatchItem], mode: str) -> Dict[int, Dict[str, Any]]:
        """Each item's card, with the learner's entries for every kanji part its mnemonic
        uses. Cards looked up by an older version of the lookup (before parts were looked
        up, split further, or checked to be the right card) are looked up again, once."""
        cards = {it.id: json.loads(it.card or "{}") for it in items}
        wanted: Dict[int, List[str]] = {}
        for it in items:
            card = cards[it.id]
            if "mnemonic" not in item_needs(it, mode) or card.get("isGrammar"):
                continue
            chars = list(dict.fromkeys(card.get("kanjiChars", []) + mnemonic_prompt.component_chars(card.get("vocabKanji", ""))))
            if card.get("kanjiLookup") != KANJI_LOOKUP_VERSION:
                wanted[it.id] = chars
            else:
                missing = [k for k in chars if k not in (card.get("kanjiDetails") or {})]
                if missing:
                    wanted[it.id] = missing
        if not wanted or not self.kanji_lookup:
            return cards
        try:
            details = await asyncio.to_thread(self.kanji_lookup, sorted({k for ks in wanted.values() for k in ks}))
        except Exception as e:
            logger.warning(f"Kanji part lookup failed; writing without those keywords: {e}")
            return cards
        for item_id, missing in wanted.items():
            card = cards[item_id]
            card["kanjiDetails"] = {**(card.get("kanjiDetails") or {}),
                                    **{k: details.get(k) or {"kanji": k, "found": False} for k in missing}}
            card["kanjiLookup"] = KANJI_LOOKUP_VERSION
            self.store.update_item(item_id, card=json.dumps(card, ensure_ascii=False))
        return cards

    async def anchor_index(self) -> Optional[kanjidic.AnchorIndex]:
        """Readings of the learner's mature cards (kanjidic.build_anchor_index), built at most
        every few hours. None when Anki can't be read: the model then picks anchor words itself."""
        now = asyncio.get_running_loop().time()
        if self._anchors_at and now - self._anchors_at < ANCHOR_REFRESH:
            return self._anchors
        query = ANCHOR_QUERY
        deck = (self.gemini.config or {}).get("kanjiDeckName") if hasattr(self.gemini, "config") else None
        if deck:
            query += f' -"deck:{deck}"'
        try:
            pairs = await asyncio.to_thread(self.anki.vocab_readings, query)
            self._anchors = kanjidic.build_anchor_index(pairs)
            self._anchors_at = now
        except Exception as e:
            logger.warning(f"Couldn't read known words for reading anchors: {e}")
            self._anchors_at = now - ANCHOR_REFRESH + 300  # try again in 5 minutes
        return self._anchors

    def _count_request(self, job_id: int) -> None:
        current = self.store.job(job_id)
        if current:
            self.store.update_job(job_id, requests=(current.requests or 0) + 1)

    def _request_failed(self, job: BatchJob, items: List[BatchItem], message: str) -> None:
        """A request that failed outright (bad key, unparseable reply...). Halves the chunk
        size in case the reply was too long, and pauses the job if it keeps happening."""
        store = self.store
        logger.warning(f"Batch job {job.id}: request failed: {message}")
        for it in items:
            store.update_item(it.id, attempts=it.attempts + 1, error=f"Request failed: {message}",
                              status="failed" if it.attempts + 1 >= MAX_ATTEMPTS else "pending")
        self._chunk_override[job.id] = max(1, self._chunk_override.get(job.id, job.chunk_size) // 2)
        self._failures[job.id] = self._failures.get(job.id, 0) + 1
        if self._failures[job.id] >= FAILURE_PAUSE_AFTER:
            store.update_job(job.id, status="paused", last_error=f"Paused after repeated failures. Last: {message}")
            self._failures.pop(job.id, None)
        else:
            store.update_job(job.id, last_error=message, resume_at=utcnow() + timedelta(seconds=30))

    async def _save_results(self, job: BatchJob, items: List[BatchItem], results: Dict[int, Dict[str, Any]]) -> None:
        store = self.store
        now = utcnow()
        any_part = False
        for it in items:
            res = results.get(it.id)
            if res is None:
                continue
            fields: Dict[str, Any] = {}
            if res.get("mnemonic"):
                fields["mnemonic"] = res["mnemonic"]
            if res.get("sentence"):
                fields["sentence"] = json.dumps(res["sentence"], ensure_ascii=False)
            any_part = any_part or bool(fields)
            if res["errors"]:
                attempts = it.attempts + 1
                fields.update(attempts=attempts, error="; ".join(res["errors"]),
                              status="failed" if attempts >= MAX_ATTEMPTS else "pending")
            else:
                fields.update(status="ready", error=None, generated_at=now)
            store.update_item(it.id, **fields)
        if not any_part:
            # Nothing usable at all: most likely the reply was cut off or wasn't JSON
            self._chunk_override[job.id] = max(1, self._chunk_override.get(job.id, job.chunk_size) // 2)
        await self._auto_apply(job, [it.id for it in items])

    async def _auto_apply(self, job: BatchJob, item_ids: List[int]) -> None:
        """In "auto" jobs, writes the items that came back complete to Anki right away.
        Not after the job was cancelled; cards Anki refuses stay ready for review."""
        store = self.store
        current = store.job(job.id)
        if job.apply_mode != "auto" or current is None or current.status == "cancelled":
            return
        ids = [i for i in item_ids if (store.item(i) or BatchItem(status="")).status == "ready"]
        if not ids:
            return
        self.activity = f"Writing {len(ids)} cards to Anki"
        _, errors = await asyncio.to_thread(apply_items, store, self.anki, ids)
        if errors:
            store.update_job(job.id, last_error=f"Could not write {len(errors)} cards to Anki "
                             f"(they wait for review): {errors[0]}")

    async def _load(self, job: BatchJob) -> None:
        """Loads the job's notes from Anki, with kanji stories, once."""
        store = self.store
        settings = json.loads(job.settings or "{}")
        self.activity = f"Loading notes for “{job.name}” from Anki"
        try:
            notes = await asyncio.to_thread(self.anki.notes_for_batch, job.query, MAX_NOTES_PER_JOB)
        except Exception as e:
            store.update_job(job.id, last_error=f"Can't load notes from Anki: {e}",
                             resume_at=utcnow() + timedelta(seconds=ANKI_RETRY_DELAY))
            return
        busy = store.notes_in_active_jobs()
        items = []
        for n in notes:
            if n["noteId"] in busy:
                continue
            needs = needed_parts(job.mode, n.get("tags", []), settings.get("skipDone", True),
                                 n.get("notes", ""), settings.get("replaceMnemonic", False),
                                 settings.get("mnemonicStyle"))
            if not needs:
                continue
            n["needs"] = needs
            items.append(n)

        if self.kanji_lookup and any("mnemonic" in n["needs"] for n in items):
            # The word's kanji and their components, so stories use the learner's keyword for each part
            chars = {n["noteId"]: list(dict.fromkeys(n["kanjiChars"] + mnemonic_prompt.component_chars(n["vocabKanji"])))
                     for n in items if "mnemonic" in n["needs"] and not n.get("isGrammar")}
            wanted = sorted({k for ks in chars.values() for k in ks})
            self.activity = f"Looking up {len(wanted)} kanji stories"
            try:
                details = await asyncio.to_thread(self.kanji_lookup, wanted)
            except Exception as e:
                logger.warning(f"Batch job {job.id}: kanji lookup failed, using AI decomposition: {e}")
                details = {}
            for n in items:
                n["kanjiDetails"] = {k: details[k] for k in chars.get(n["noteId"], []) if details.get(k)}
                if details:
                    n["kanjiLookup"] = KANJI_LOOKUP_VERSION

        store.add_items(job.id, items)
        skipped = len(notes) - len(items)
        note = f"{len(items)} notes queued" + (f", {skipped} skipped (already done or in another job)" if skipped else "")
        logger.info(f"Batch job {job.id}: {note}")
        store.update_job(job.id, status="running" if items else "done", resume_at=None, last_error=None,
                         finished_at=None if items else utcnow())

    def daily_budget(self) -> int:
        try:
            return max(0, int(self.gemini.config.get("batchDailyBudget", DEFAULT_DAILY_BUDGET)))
        except (TypeError, ValueError):
            return DEFAULT_DAILY_BUDGET


def apply_items(store: BatchStore, anki, item_ids: List[int], edits: Optional[Dict[str, Any]] = None) -> tuple:
    """Writes items' results to Anki: the mnemonic is appended to the notes (like the Save
    button does), or replaces the mnemonics already there when the job says so (the
    learner's own notes before them stay); the sentence replaces the old one and clears
    its audio. Returns (applied ids, error messages); an item that fails stays as it was."""
    applied, errors = [], []
    replace_by_job: Dict[int, bool] = {}
    tag_by_job: Dict[int, str] = {}
    for item_id in item_ids:
        item = store.item(item_id)
        if item is None or item.status not in ("ready", "pending", "failed"):
            continue
        if item.job_id not in replace_by_job:
            job = store.job(item.job_id)
            replace_by_job[item.job_id] = replaces_mnemonic(job)
            tag_by_job[item.job_id] = mnemonic_tag(job_style(job))
        mnemonic = item.mnemonic
        sentence = json.loads(item.sentence) if item.sentence else None
        if edits:
            mnemonic = edits.get("mnemonic", mnemonic)
            sentence = edits.get("sentence", sentence)
        values: Dict[str, str] = {}
        parts = []
        try:
            if mnemonic and mnemonic.strip():
                current = anki.read_note_roles(item.note_id).get("notes", "")
                if replace_by_job[item.job_id]:
                    current = mnemonic_prompt.split_saved_mnemonics(current)[0]
                values["notes"] = (current + "\n\n---\n\n" if current.strip() else "") + mnemonic.strip()
                parts.append("mnemonic")
            if sentence and sentence.get("sentKanji"):
                values.update(sentKanji=sentence["sentKanji"], sentFurigana=sentence.get("sentFurigana", ""),
                              sentEng=sentence.get("sentEng", ""), sentAudio="")
                parts.append("sentence")
            if not values:
                raise ValueError("Nothing to write: this card has no generated mnemonic or sentence.")
            anki.update_note_by_role(item.note_id, values)
            if "mnemonic" in parts and replace_by_job[item.job_id]:
                # The old mnemonic is gone, so is its format's tag
                anki.remove_note_tags(item.note_id, f"{PART_TAGS['mnemonic']} {MNEMONIC_V2_TAG}")
            tags = {"mnemonic": tag_by_job[item.job_id], "sentence": PART_TAGS["sentence"]}
            anki.add_note_tags(item.note_id, " ".join(tags[p] for p in parts))
        except Exception as e:
            errors.append(f"{item.vocab}: {e}")
            continue
        update: Dict[str, Any] = {"status": "applied", "applied_at": utcnow(), "error": None}
        if edits:
            update["mnemonic"] = mnemonic
            update["sentence"] = json.dumps(sentence, ensure_ascii=False) if sentence else None
        store.update_item(item_id, **update)
        applied.append(item_id)
    return applied, errors


def describe_job(job: BatchJob, counts: Dict[str, int]) -> Dict[str, Any]:
    total = sum(counts.values())
    settings = json.loads(job.settings or "{}")
    return {
        "id": job.id,
        "name": job.name,
        "query": job.query,
        "mode": job.mode,
        "applyMode": job.apply_mode,
        "chunkSize": job.chunk_size,
        "status": job.status,
        "requests": job.requests,
        "lastError": job.last_error,
        "resumeAt": _iso(job.resume_at),
        "createdAt": _iso(job.created_at),
        "finishedAt": _iso(job.finished_at),
        "counts": counts,
        "total": total,
        "settings": {k: settings.get(k) for k in ("jlptLevel", "mnemonicStyle", "personas", "skipDone", "replaceMnemonic")},
        "mnemonicTag": mnemonic_tag(settings.get("mnemonicStyle")) if "mnemonic" in MODES.get(job.mode, ()) else None,
    }


# ---- HTTP API ------------------------------------------------------------------------------

class CreateJobRequest(BaseModel):
    name: Optional[str] = None
    query: str
    mode: str = "both"
    applyMode: str = "review"
    chunkSize: int = DEFAULT_CHUNK_SIZE
    skipDone: bool = True
    replaceMnemonic: bool = False  # replace the mnemonics already in the notes instead of adding below
    personas: Optional[List[str]] = None
    jlptLevel: Optional[str] = None
    mnemonicStyle: Optional[str] = None


class JobActionRequest(BaseModel):
    action: str  # pause, resume, cancel, retry_failed


class PreviewRequest(BaseModel):
    query: str


class ApplyItemRequest(BaseModel):
    mnemonic: Optional[str] = None
    sentence: Optional[Dict[str, str]] = None


class RegenerateRequest(BaseModel):
    parts: Optional[List[str]] = None  # default: every part the job makes


class BudgetRequest(BaseModel):
    dailyBudget: int


def create_router(runner: BatchRunner) -> APIRouter:
    router = APIRouter(prefix="/api/batch")

    def require_job(job_id: int) -> BatchJob:
        job = runner.store.job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="No such batch job.")
        return job

    @router.get("/overview")
    def overview():
        store = runner.store
        counts = store.counts()
        budget = runner.daily_budget()
        return {
            "jobs": [describe_job(j, counts.get(j.id, {st: 0 for st in ITEM_STATUSES})) for j in store.jobs()],
            "runner": {"running": runner.running, "activity": runner.activity, "currentJobId": runner.current_job_id},
            "budget": {"used": store.batch_requests_today(), "limit": budget,
                       "resetsInSeconds": int(seconds_until_quota_reset())},
        }

    @router.post("/preview")
    async def preview(req: PreviewRequest):
        if not req.query.strip():
            raise HTTPException(status_code=400, detail="Enter an Anki search.")
        try:
            notes = await asyncio.to_thread(runner.anki.invoke, "findNotes", query=req.query)
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Anki didn't answer: {e}")
        return {"notes": len(notes or [])}

    @router.post("/jobs")
    def create_job(req: CreateJobRequest):
        if req.mode not in MODES:
            raise HTTPException(status_code=400, detail=f"mode must be one of {', '.join(MODES)}")
        if req.applyMode not in ("review", "auto"):
            raise HTTPException(status_code=400, detail="applyMode must be review or auto")
        if not req.query.strip():
            raise HTTPException(status_code=400, detail="Enter an Anki search.")
        g = runner.gemini
        settings = {
            "personas": [p for p in (req.personas or []) if p.strip()][:20],
            "jlptLevel": req.jlptLevel or g.jlpt_level,
            "mnemonicStyle": req.mnemonicStyle or g.mnemonic_style,
            "mnemonicTone": g.mnemonic_tone,
            "skipDone": req.skipDone,
            "replaceMnemonic": req.replaceMnemonic and "mnemonic" in MODES[req.mode],
        }
        name = (req.name or "").strip() or req.query.strip()[:80]
        job_id = runner.store.create_job(
            name=name[:200], query=req.query.strip(), mode=req.mode, apply_mode=req.applyMode,
            chunk_size=max(1, min(MAX_CHUNK_SIZE, req.chunkSize)), settings=settings,
        )
        runner.wake()
        return {"id": job_id}

    @router.post("/jobs/{job_id}/action")
    def job_action(job_id: int, req: JobActionRequest):
        job = require_job(job_id)
        store = runner.store
        if req.action == "pause":
            if job.status in ACTIVE:
                store.update_job(job_id, status="paused")
        elif req.action == "resume":
            if job.status in ("paused", "waiting", "failed", "done"):
                # A job that never loaded its notes goes back to loading
                loaded = sum(store.counts().get(job_id, {}).values()) > 0
                store.update_job(job_id, status="running" if loaded else "queued", resume_at=None,
                                 finished_at=None, last_error=None)
        elif req.action == "cancel":
            store.update_job(job_id, status="cancelled", resume_at=None, finished_at=utcnow())
        elif req.action == "retry_failed":
            n = store.reset_items(job_id, ("failed",))
            if n and job.status in ("done", "failed"):
                store.update_job(job_id, status="running", finished_at=None, resume_at=None)
        else:
            raise HTTPException(status_code=400, detail="Unknown action.")
        runner.wake()
        return {"success": True}

    @router.delete("/jobs/{job_id}")
    def delete_job(job_id: int):
        job = require_job(job_id)
        if job.status in ACTIVE and runner.current_job_id == job_id:
            raise HTTPException(status_code=409, detail="Pause or cancel the job before deleting it.")
        runner.store.delete_job(job_id)
        return {"success": True}

    @router.get("/jobs/{job_id}/items")
    def job_items(job_id: int, status: Optional[str] = None, offset: int = 0, limit: int = 50):
        job = require_job(job_id)
        if status and status not in ITEM_STATUSES:
            raise HTTPException(status_code=400, detail="Unknown status.")
        items = runner.store.items(job_id, status, max(0, offset), max(1, min(200, limit)))
        replace = replaces_mnemonic(job)
        return {"items": [describe_item(i, replace) for i in items]}

    @router.post("/jobs/{job_id}/apply-ready")
    async def apply_ready(job_id: int):
        require_job(job_id)
        ids = runner.store.ready_ids(job_id)
        applied, errors = await asyncio.to_thread(apply_items, runner.store, runner.anki, ids)
        return {"applied": len(applied), "errors": errors[:20], "failed": len(errors)}

    @router.post("/jobs/{job_id}/regenerate-ready")
    def regenerate_ready(job_id: int, req: RegenerateRequest):
        job = require_job(job_id)
        if job.status == "cancelled":
            raise HTTPException(status_code=409, detail="This job was cancelled.")
        parts = req.parts or list(MODES[job.mode])
        if not parts or any(p not in MODES[job.mode] for p in parts):
            raise HTTPException(status_code=400, detail="This job doesn't make those parts.")
        n = runner.store.regenerate_ready(job_id, parts)
        if n and job.status in ("done", "failed"):
            runner.store.update_job(job_id, status="running", finished_at=None, resume_at=None)
        runner.wake()
        return {"queued": n}

    @router.post("/items/{item_id}/apply")
    async def apply_item(item_id: int, req: ApplyItemRequest):
        item = runner.store.item(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="No such item.")
        edits = {k: v for k, v in req.model_dump().items() if v is not None}
        applied, errors = await asyncio.to_thread(apply_items, runner.store, runner.anki, [item_id], edits or None)
        if errors:
            raise HTTPException(status_code=502, detail=errors[0])
        if not applied:
            raise HTTPException(status_code=409, detail="This card was already written or skipped.")
        done = runner.store.item(item_id)
        return {"success": True, "item": describe_item(done, replaces_mnemonic(runner.store.job(done.job_id)))}

    @router.post("/items/{item_id}/skip")
    def skip_item(item_id: int):
        item = runner.store.item(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="No such item.")
        if item.status == "applied":
            raise HTTPException(status_code=409, detail="Already written to Anki.")
        runner.store.update_item(item_id, status="skipped")
        return {"success": True}

    @router.post("/items/{item_id}/regenerate")
    def regenerate_item(item_id: int):
        item = runner.store.item(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="No such item.")
        if item.status == "applied":
            raise HTTPException(status_code=409, detail="Already written to Anki.")
        runner.store.update_item(item_id, status="pending", mnemonic=None, sentence=None, attempts=0, error=None)
        job = runner.store.job(item.job_id)
        if job and job.status in ("done", "failed"):
            runner.store.update_job(job.id, status="running", finished_at=None, resume_at=None)
        runner.wake()
        return {"success": True}

    @router.post("/settings")
    def save_settings(req: BudgetRequest):
        runner.gemini.save_config({"batchDailyBudget": max(0, min(10000, req.dailyBudget))})
        runner.wake()
        return {"dailyBudget": runner.daily_budget()}

    return router


def runner_enabled() -> bool:
    """LEECH_DOCTOR_BATCH_RUNNER=0 keeps the background runner off (the tests do)."""
    return os.environ.get("LEECH_DOCTOR_BATCH_RUNNER", "1") != "0"

