"""Default settings, in one place.

Anything here can be overridden in config.json or from the Settings modal.
The defaults are deliberately generic so the app works on any Anki collection.
"""
import os

APP_DIR = os.path.dirname(os.path.abspath(__file__))


def load_dotenv_file() -> None:
    """Loads KEY=value lines from .env in the app directory (git-ignored), if there is one.

    Variables already set in the environment win. LEECH_DOCTOR_DOTENV=0 turns this off
    (the tests do, so your real keys never reach them)."""
    if os.environ.get("LEECH_DOCTOR_DOTENV", "1") == "0":
        return
    path = os.path.join(APP_DIR, ".env")
    if not os.path.isfile(path):
        return
    try:
        from dotenv import load_dotenv
    except ImportError:  # python-dotenv comes with requirements.txt; without it .env is ignored
        return
    load_dotenv(path, override=False)


load_dotenv_file()

# Paths (overridable with env vars, e.g. for tests or running several profiles)
CONFIG_PATH = os.environ.get("LEECH_DOCTOR_CONFIG", os.path.join(APP_DIR, "config.json"))
RAG_STORAGE_PATH = os.environ.get("LEECH_DOCTOR_RAG_DIR", os.path.join(APP_DIR, ".rag_storage"))
# SQLite database: Gemini call log, model cooldowns and learned quotas (see db.py)
DB_PATH = os.environ.get("LEECH_DOCTOR_DB", os.path.join(APP_DIR, "leech_doctor.db"))

DEFAULT_MODEL = "gemini-flash-latest"  # Google's alias for the current Flash model

DEFAULT_MINING_DECK = "Mining"
DEFAULT_GRAMMAR_DECK_BASE = "Mining::Grammar"  # cards go to <base>::N5 ... <base>::N1
DEFAULT_LEECH_QUERY = "tag:leech is:suspended"
# Anki search that limits "All Review Cards" and the totals, e.g. 'deck:"Core 2k*"'.
# Empty means the whole collection.
DEFAULT_REVIEW_SCOPE = ""
# Deck holding your kanji stories (RTK, NihongoShark, ...). Empty = look for any deck named *Kanji*.
DEFAULT_KANJI_DECK = ""
# Note type used for mined cards. Fields are matched by name (see anki_client.FIELD_CANDIDATES);
# set "miningFieldMap" in config.json for note types with other field names.
DEFAULT_NOTE_TYPE = "Japanese sentences"

DEFAULT_PERSONA = (
    "Curious language learner who appreciates vivid, slightly absurd, witty, and memorable humor. "
    "Prefers concrete visual imagery over abstract descriptions."
)

DEFAULT_CONFIG = {
    "apiKey": "",  # falls back to the GEMINI_API_KEY / GOOGLE_API_KEY env vars
    "model": DEFAULT_MODEL,
    # Gemini 3+ thinking cap. The model thinks only as much as a task needs, so short requests cost
    # about the same at any level; "medium" leaves room for nuanced grammar and readings.
    "thinkingLevel": "medium",
    "jlptLevel": "N3",
    "kanjiDeckName": DEFAULT_KANJI_DECK,
    "kanjiStrategy": "hybrid",  # "hybrid" (deck stories + AI fallback) or "ai_only"
    "mnemonicStyle": "playful",  # "meaning" (meaning-first, v2), "playful", "historical", "cinematic", "minimalist"
    "mnemonicTone": "Absurd, vivid, funny, and memorable with clear phonetic reading puns",
    "targetMiningDeck": DEFAULT_MINING_DECK,
    "grammarDeckBase": DEFAULT_GRAMMAR_DECK_BASE,
    "leechSearchQuery": DEFAULT_LEECH_QUERY,
    "reviewScopeQuery": DEFAULT_REVIEW_SCOPE,
    "miningNoteType": DEFAULT_NOTE_TYPE,
    "miningFieldMap": {},
    "persona": DEFAULT_PERSONA,
    # Gemini requests background batch jobs may use per quota day (midnight Pacific); 0 = no limit.
    # The rest of the free quota stays available for the buttons in the app. Flash-Lite's free
    # tier was reported at about 500 requests a day per model (Oct 2026), so 300 leaves room.
    "batchDailyBudget": 300,
}
