# ⚡ Anki Leech Doctor & Mnemonic Studio

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-009688.svg)](https://fastapi.tiangolo.com)
[![Google Gemini API](https://img.shields.io/badge/Gemini%20API-Flash-8E75B2.svg)](https://ai.google.dev/)
[![JLPT Support](https://img.shields.io/badge/JLPT-N5%20%7C%20N4%20%7C%20N3%20%7C%20N2%20%7C%20N1-E11D48.svg)](https://www.jlpt.jp/e/)

> **An open-source AI copilot for Anki that turns stubborn Japanese vocabulary "leeches" and mined words into indelible memory anchors through personalized mnemonics, customizable JLPT levels, and multi-persona example sentences.**

---

## 🎯 The Problem & Why Leech Doctor Exists

Studying Japanese with comprehensive Anki vocabulary decks (e.g., *Ankidrone Essentials*, *JLPT Tango*, *Core 2k/6k*, *Kaishi 1.5k*) inevitably produces **"leech cards"**—words repeatedly forgotten and suspended by Anki's leech threshold.

Most learners either:
1. **Endure endless review loops** with confusing or generic dictionary example sentences.
2. **Manually search Kanji reference decks** (such as *Remembering the Kanji (RTK)* or *NihongoShark*) to look up constituent radicals and keywords—a slow, friction-heavy process.
3. **Struggle with sentence complexity** that is either far too easy or packed with unlearned high-level kanji.

**Anki Leech Doctor** solves this by establishing a live, bidirectional link with your local Anki instance. It extracts constituent kanji, retrieves your personal kanji stories or decomposes radicals on-the-fly, synthesizes vivid composite mnemonics with phonetic reading puns, generates personalized example sentences calibrated to your target JLPT level, and writes everything back to Anki with a single click.

---

## 🚀 Key Features

### 1. 🎛️ Dynamic JLPT Difficulty Calibration (N5 to N1)
- Instantly toggle your target difficulty level in the navbar: **JLPT N5, N4, N3, N2, N1**, or **General Conversational**.
- Automatically calibrates the AI's grammar complexity, vocabulary ceiling, and Sensei diagnostic feedback.

### 2. ✨ Multi-Persona Mnemonic Synthesis
Choose from 5 mnemonic generation modes:
- **🧩 Meaning-first (v2)**: built for the usual weak point, remembering what each kanji means. The word's meaning is built from your RTK keywords (結 (tie) + 構 (posture) → well put together → "fine; quite"), each kanji gets a short cue from your own RTK story, one short scene ties them together, and each kanji's reading is tied to a word you already know (けっ as in 結婚). An English sound-alike appears only where nothing else predicts the reading (今朝 けさ). The reading split comes from a dictionary, not the model. Kanji that aren't in your RTK deck get their KANJIDIC2 meaning. Tagged `ai::mnemonic::v2`. See [docs/design/0006-meaning-first-mnemonics.md](docs/design/0006-meaning-first-mnemonics.md).
- **🤪 Playful & Absurd**: High-energy humor, vivid modern scenarios, pop culture, and phonetic sound-alike reading puns (e.g. *aite* $\to$ *"Ah, I TIE!"*).
- **🏛️ Historical & Etymological**: Authentic kanji history, ancient pictographic roots, and radical derivations.
- **🎬 Cinematic**: High-intensity, sensory-rich dramatic storytelling.
- **🧘 Minimalist**: Ultra-condensed rapid flashcard links.

The other four modes follow the same rules, on the card screen and in batch jobs alike (`mnemonic_prompt.py`): the story is built from each kanji's real components (from the bundled IDS decomposition data) using your RTK keywords for them, the parts act on each other in one scene that ends on the meaning, and an English sound-alike of the reading happens inside that scene. The research behind these rules is in [docs/design/0005-mnemonic-prompt.md](docs/design/0005-mnemonic-prompt.md).

### 3. 🀄 Universal Kanji & RTK Strategy
- **Hybrid Mode**: Seamlessly pulls your personal stories and keywords from your Anki Kanji deck (e.g., *01 NihongoShark.com: Kanji* or *RTK*). If a kanji isn't in your deck (e.g. `嬉`), its components still come from the bundled IDS data (嬉 = 女 + 喜), so the AI builds on the real parts instead of guessing them.
- **✨ AI Decomposition Only**: No kanji deck installed? No problem! The AI breaks down any kanji into its fundamental radicals dynamically.

### 4. ⛏️ 1-Click Vocabulary & Grammar Mining
- **Vocab**: input any Japanese word or phrase (e.g., `限界`, `見失う`, `一目惚れ`, `バイク`). The AI resolves canonical kanji, bracket furigana, a concise definition, constituent kanji stories, and pitch accent.
- **Grammar**: input a pattern (e.g., `〜ばかり`, `〜ようにする`) and optionally the sentence where you saw it. The AI writes the meaning, formation rule, nuance and look-alike patterns into the card's notes.
- **JLPT level for grammar**: *Auto* lets the AI place the pattern (N5–N1); pick a level to override it. Grammar cards go to `<grammar deck base>::<level>` (default `Mining::Grammar::N4`, etc.) and are tagged `grammar` and `jlpt::N4`.
- **Already have it?** Before calling Gemini, the app looks the word or pattern up in Anki. If a note already has it, the modal lists the match (deck, meaning, suspended/leech) with *Open in Anki*, and no API requests are spent; *Mine Anyway* makes a new card regardless. Matching ignores formatting such as `〜`, readings, `[1]` markers and optional parts, and accepts any alternative (`しかない` finds `しか〜ない`, `んです` finds `〜のです / 〜んです`). Grammar mode only compares against grammar notes.
- **Example sentence from your personas**: the card's example sentence is written by the Persona Sentence Studio using your active interests, and marked as already generated.
- Preview and edit the draft before adding it to your mining deck (default `Mining`, created if missing). See [Mining note type](#-mining-note-type) for which note type is used.

### 5. 🏍️ Multi-Persona Sentence Studio
- **Persona Pool**: Activate interest tags (e.g., *💻 Software Engineering*, *🏍️ Motorcycle Mechanics*, *⚡ Absurd Comedy*, *🚀 Dark Sci-Fi*, *🍜 Izakaya Food*, *🏋️ Gym & Fitness*, or custom tags).
- **Intelligent Thematic Selection**: The AI evaluates the vocabulary word and picks the most natural, memorable context from your active pool.
- **Clean HTML Formatting**: Generates clean ruby furigana (`単語[たんご]`) and automatically clears obsolete audio fields (`SentAudio`) upon sentence replacement.

### 6. 💬 Interactive Sensei Study Copilot
- Ask why you keep failing a specific card or confusing it with similar synonyms.
- Assess whether a word is essential for your JLPT level and real-world conversation vs. an outdated edge case.

### 7. ⚡ Deck Collision & Confusion Radar (Multi-Vector RAG)
- **Zero-Quota Local Tri-Vector Search**: Combines **Semantic** (TF-IDF keyword vectors), **Visual** (Kanji radical and spatial trees), and **Phonetic** (Romaji/Mora edit distance) vectors across your local Anki decks without using external API quota.
- **Exact Duplicate Detection & Prioritization**: Automatically surfaces identical vocabulary across multiple decks (e.g., Tango N5 vs. Tango N3) and pins exact duplicates to the top of your review.
- **Multi-Card Contrast Checkboxes**: Select 1 to N confusable cards in the radar to generate a single unified mnemonic that explicitly contrasts differing radicals, nuances, and pronunciation puns across all selected words.

### 8. 🌳 Level 3 Hierarchical Unicode IDS Spatial Tree Decomposition
- **Syntax Tree Radical Decomposition**: Decomposes **27,584 CJK characters** using the 12 official Unicode Ideographic Description Characters (`⿰` Left-Right, `⿱` Top-Bottom, `⿴` Full Enclosure, `⿺` Surround, etc.).
- **Subtree & Branch Alignment**: Detects when look-alike kanji share identical structural branches (e.g. `待` and `持` sharing the right branch `寺` = `⿱土寸`).
- **Positional Component Inversion**: Identifies single-kanji anagrams and reversed components (e.g. `呆` `[⿱口木]` vs `杏` `[⿱木口]`) as topological inversions.
- **Data Architecture (Clean & 100% Data-Driven)**:
  1. **Level 3 Spatial Tree Engine**: `kanji_ids_data.json` (27,584 characters from the MIT-licensed [yi-bai/ids](https://github.com/yi-bai/ids) dataset; see [`DATA_SOURCES.md`](DATA_SOURCES.md)).
  2. **Look-alike Kanji**: `kanji_similar.json` (2,902 characters mapped to visually similar kanji such as `鳥` vs `烏`, `日` vs `白`, `大` vs `犬`), built from the MIT-licensed [similar-kanji](https://github.com/siikamiika/similar-kanji) lists.

### 9. 📝 Direct Note Editing & 1-Click Anki Sync
- **Inline Editors**: Edit notes (<kbd>E</kbd>) or example sentences directly in the interface.
- **🟢 Unsuspend & Unleech**: Removes the `leech` tag and unsuspends the card into your active review queue.

### 10. 📦 Batch Jobs (background, several cards per request)
- **Whole decks, not one card at a time**: open **📦 Batch** in the navbar, pick a deck and which cards (leeches, suspended leeches, or every card) or type any Anki search, and choose *mnemonic & sentence*, *sentence only* or *mnemonic only*.
- **Several cards per Gemini request** (8 by default, up to 20). The free tier limits requests per day, not cards, so this gets far more out of the daily quota than one request per mnemonic and per sentence.
- **Runs in the background** inside the server and survives restarts. When the quota runs out it waits for the reset (midnight Pacific) and carries on by itself. A **daily batch budget** (300 requests by default) leaves the rest of the quota for the buttons in the app.
- **Review first or write automatically**: review each card's mnemonic and sentence (edit, regenerate or skip it) and write them one by one or all at once, or let the job write them to Anki as they arrive. Mnemonics are added to the card's notes; the new sentence replaces the old one and clears its audio.
- **Never twice**: written notes are tagged `ai::mnemonic` / `ai::sentence` (meaning-first mnemonics `ai::mnemonic::v2`), and new jobs skip what's already done.
- **Upgrading old mnemonics**: pick *🧩 Has an older mnemonic* as the cards to do. The job writes meaning-first mnemonics in place of the old ones, keeps your own notes above them, and skips notes that already have a meaning-first mnemonic. A card whose sentence fails the furigana and bold checks goes back in the queue with what was wrong, and only the missing part is asked for again. See [`docs/design/0004-batch-jobs.md`](docs/design/0004-batch-jobs.md).

### 11. 👯 Duplicate Finder
- **Before you start a deck**: open **👯 Duplicates** in the navbar to see its words that you already have elsewhere, with both cards side by side. Decks you haven't started are picked by default; tick others to compare any decks.
- **Sorted, not just matched**: *Same word*, *Check the meaning* (破る "to tear" / "to defeat") and *Different reading* (弾く ひく / はじく), so a card that teaches something new isn't lost.
- **Nothing is deleted**: *Suspend extra* tags the note `dup::suspended`, and *Restore* brings it back. *Keep both* tags it `dup::keep` and stops offering it. No Gemini requests are used. See [`docs/design/0007-duplicate-finder.md`](docs/design/0007-duplicate-finder.md).

---

## ⌨️ Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| <kbd>←</kbd> / <kbd>→</kbd> | Navigate between cards |
| <kbd>Space</kbd> | Generate Composite Mnemonic |
| <kbd>E</kbd> | Toggle Direct Notes Editor |
| <kbd>S</kbd> | Save Mnemonic to Anki Notes |
| <kbd>U</kbd> | Unsuspend Card & Clear Leech Tag |
| <kbd>N</kbd> or <kbd>M</kbd> | Open "Mine New Word" Modal |
| <kbd>A</kbd> | Add Mined Draft Card to Anki |
| <kbd>D</kbd> | Delete Card (asks first) |
| <kbd>Z</kbd> | Undo Last Unsuspend |
| <kbd>Esc</kbd> | Close Modal / Discard |

---

## 🛠️ Architecture

```mermaid
flowchart TD
    subgraph AnkiDesktop["🖥️ Local Anki Desktop"]
        AnkiConnect["AnkiConnect (:8765)"]
        LeechCards["Leech / Suspended Cards"]
        KanjiDeck["Kanji Reference Deck (Optional)"]
        MiningDeck["Mining Target Deck"]
    end

    subgraph Backend["⚡ FastAPI Backend (:8766)"]
        App["app.py (REST API)"]
        AnkiClient["anki_client.py (Anki RPC)"]
        Duplicates["duplicates.py (duplicate finder)"]
        GeminiClient["gemini_client.py (AI Engine)"]
        CallLog[("db.py: SQLite via SQLAlchemy<br/>call log, cooldowns, quotas")]
        
        subgraph RAGEngine["🧠 Local Multi-Vector RAG"]
            RAG["rag_engine.py + vector_store.py (numpy)"]
            IDSEngine["kanji_data.py (Level 3 IDS Parser)"]
            IDSDataset[("kanji_ids_data.json<br/>27,584 CJK Trees")]
            SimilarDataset[("kanji_similar.json<br/>2,902 Look-Alikes")]
        end
    end

    subgraph CloudAI["☁️ Google AI"]
        GeminiAPI["Google Gemini API (Flash)"]
    end

    FallbackAPI["Optional fallback provider<br/>(NVIDIA NIM, OpenRouter or local Ollama)"]

    subgraph Frontend["🌐 Web Studio (:8766)"]
        UI["Glassmorphism Web UI (HTML/CSS/JS)"]
        CollisionRadar["⚡ Collision & Confusion Radar"]
    end

    LeechCards <--> AnkiConnect
    KanjiDeck <--> AnkiConnect
    MiningDeck <--> AnkiConnect
    AnkiConnect <--> AnkiClient
    AnkiClient <--> App
    Duplicates <--> AnkiClient
    Duplicates <--> App
    App <--> GeminiClient
    App <--> RAG
    RAG <--> IDSEngine
    IDSEngine <--> IDSDataset
    GeminiClient <--> GeminiAPI
    GeminiClient -. "every Gemini model busy" .-> FallbackAPI
    GeminiClient <--> CallLog
    App <--> UI
    UI <--> CollisionRadar
```

### Local data

| What | Where | How |
| :--- | :--- | :--- |
| Your cards | Anki | Read and written only through AnkiConnect |
| Settings | `config.json` | JSON |
| Collision Radar index | `.rag_storage/vectors.npz` | numpy, replaced atomically on each sync ([0001](docs/design/0001-numpy-vector-index.md)) |
| Gemini call log, model cooldowns, learned daily limits, Gemini's model list | `leech_doctor.db` | SQLite via SQLAlchemy 2.0, schema managed by Alembic ([0002](docs/design/0002-gemini-call-log.md), [0003](docs/design/0003-model-catalog.md)) |

The database is created and migrated automatically on startup. **Settings → Gemini Usage Today** shows what it knows: requests per model since the daily quota reset, median latency, learned limits and cooldowns.

**Settings → Debug: Gemini Performance** ranks the models by speed over the last 24 hours, 7 days, 30 days or all time: median and p90 latency of successful replies, success rate, overloads, timeouts and quota errors, how long failed attempts kept you waiting, and the most recent failures. The quickest model that answers at least 80% of the time is marked *Fastest reliable* (`GET /api/gemini/stats?range=day|week|month|all`).

**Settings → Debug: Gemini Models & Fallback Order** shows the order models are tried in when yours is busy. Fallbacks are ranked by the average time per answer over the last 7 days, counting time lost to failed attempts, and a name that points at a model already in the order is skipped: `gemini-flash-latest` is an alias that moves to the newest Flash, which is usually the busiest. Gemini's model list is fetched again once a week (or with *Refresh now*), so removed models drop out and new text Flash models are listed with an *Add* button (`GET /api/gemini/models`).

Design decisions, with measurements, are recorded in [`docs/design/`](docs/design/).

---

## 📦 Deck Compatibility Guide

Anki Leech Doctor works out of the box with virtually any Japanese Anki collection:

| Deck Type | Compatible Decks / Sources | Notes |
| :--- | :--- | :--- |
| **Vocabulary Decks** | *Ankidrone Essentials (V1–V8)*, *JLPT Tango (N5–N1)*, *Core 2k/6k/10k*, *Kaishi 1.5k/2k*, *Jalup*, *Nayr's 5k*, custom user decks | Supports standard fields (`VocabKanji`, `VocabFurigana`, `VocabDef`, `SentKanji`, `SentFurigana`, `SentEng`, `Notes`) with automatic fallback mapping (`Expression`, `Reading`, `Meaning`, `Sentence`). |
| **Kanji Reference Decks** | *01 NihongoShark.com: Kanji*, *Heisig RTK 1–3*, *All in One Kanji*, *Wanikani*, or **None (AI On-The-Fly Mode)** | Reads custom story fields (`myStory`, `koohiiStory1`, `heisigStory`, `keyword`). |
| **Mining Note Types** | `Japanese sentences` (default), or any note type whose fields can be matched | See [Mining note type](#-mining-note-type). |

### 🗂️ Mining note type

Mined cards use the **`Japanese sentences`** note type by default (the one used by *Ankidrone Essentials*). To use another note type, set **Mining Note Type** in Settings. Fields are matched by name:

| Role | Field names tried (in order) |
| :--- | :--- |
| Word | `VocabKanji`, `Expression`, `Word`, `Kanji`, `Front` |
| Reading | `VocabFurigana`, `Reading`, `Furigana`, `Word Reading` |
| Meaning | `VocabDef`, `Meaning`, `Glossary`, `English`, `Word Meaning`, `Back` |
| Sentence | `SentKanji`, `Sentence`, `Example` |
| Sentence reading | `SentFurigana`, `SentenceReading`, `Sentence Furigana` |
| Sentence translation | `SentEng`, `SentenceMeaning`, `SentenceEng`, `Sentence Meaning` |
| Notes / mnemonic | `Notes`, `Comment` |

If your note type uses other names, map them in `config.json`:

```json
"miningNoteType": "My Japanese Note",
"miningFieldMap": { "vocabKanji": "Target", "vocabDef": "Definition", "notes": "Hint" }
```

Roles without a matching field are skipped. The note type must have a field for the word.

---

## 🚀 Quickstart Guide

### Prerequisites
1. **Anki Desktop**: Running locally with the [AnkiConnect](https://ankiweb.net/shared/info/2055492153) add-on installed (Code: `2055492153`). No AnkiConnect CORS changes are needed: only the local server talks to Anki.
2. **Python 3.12 or newer** (tested on 3.12–3.15). Use the latest patch release of your version, since that's where security fixes land.
3. **Gemini API Key**: Get a free API key from [Google AI Studio](https://aistudio.google.com/app/apikey). The free tier has low daily limits per model; when the configured model is out of quota the app falls back to other Flash models automatically.
4. **Optional, a fallback provider** for evenings when every Gemini model is busy or out of quota: see [Fallback provider](#-fallback-provider-nvidia-nim-openrouter-or-ollama).

### 1. Clone & Install
```bash
git clone https://github.com/tstinebaugh/anki-leech-doctor.git
cd anki-leech-doctor
python3 -m venv .venv      # python3 must be 3.12+, e.g. python3.14 -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure Settings
Copy the template configuration file and add your Gemini API key (or put `GEMINI_API_KEY=...` in a `.env` file, see `.env.example`):
```bash
cp config.example.json config.json
```
*(You can also configure everything from the Settings modal in the web UI.)*

Then open Settings and check the **Anki Deck Targets** section: your mining deck, grammar deck base, mining note type, and the scope of "All Review Cards". The defaults work on any collection.

### 3. Launch Leech Doctor
```bash
python3 -m uvicorn app:app --host 127.0.0.1 --port 8766 --reload
```

### 4. Open the Web Studio
Open **[http://localhost:8766](http://localhost:8766)** in your browser.

---

## ⚙️ Configuration Schema

All settings are stored locally in `config.json` (git-ignored). Only the keys you set are saved; everything else uses the defaults in [`config_defaults.py`](config_defaults.py).

```json
{
  "apiKey": "AIzaSy...",
  "model": "gemini-flash-latest",
  "jlptLevel": "N3",
  "kanjiDeckName": "",
  "kanjiStrategy": "hybrid",
  "mnemonicStyle": "playful",
  "targetMiningDeck": "Mining",
  "grammarDeckBase": "Mining::Grammar",
  "miningNoteType": "Japanese sentences",
  "reviewScopeQuery": "",
  "leechSearchQuery": "tag:leech is:suspended",
  "persona": "Nurse and amateur baker who loves cats and absurd humor."
}
```

| Key | Type | Description |
| :--- | :--- | :--- |
| `apiKey` | `string` | Google Gemini API key. Falls back to the `GEMINI_API_KEY` / `GOOGLE_API_KEY` environment variables. |
| `model` | `string` | Gemini model ID. `gemini-flash-latest` always points at Google's current Flash model. |
| `thinkingLevel` | `string` | The most a Gemini 3+ model may think before answering: `low`, `medium` (default) or `high`. Short requests take about the same time at any level. Mnemonics and batch jobs always use `high`. |
| `jlptLevel` | `string` | Target level calibration (`N5`, `N4`, `N3`, `N2`, `N1`, `General`). |
| `kanjiDeckName` | `string` | Deck with your kanji stories (RTK, NihongoShark, ...). Empty = search any deck named `*Kanji*`. |
| `kanjiStrategy` | `string` | `hybrid` (deck stories, AI decomposition when missing) or `ai_only` (no kanji deck needed). |
| `mnemonicStyle` | `string` | Default style: `meaning` (meaning-first, v2), `playful`, `historical`, `cinematic`, `minimalist`. |
| `mnemonicTone` | `string` | Extra tone guidance added to mnemonic prompts. |
| `targetMiningDeck` | `string` | Deck for mined vocabulary (created if missing). |
| `grammarDeckBase` | `string` | Parent deck for mined grammar; cards go to `<base>::N5` … `<base>::N1`. |
| `miningNoteType` | `string` | Note type for mined cards. See [Mining note type](#-mining-note-type). |
| `miningFieldMap` | `object` | Optional role → field name overrides for `miningNoteType`. |
| `reviewScopeQuery` | `string` | Anki search limiting "All Review Cards" and the totals (e.g. `deck:"Core 2k*"`). Empty = whole collection. |
| `leechSearchQuery` | `string` | Anki search for the "Suspended + Leech" filter. |
| `ragDecks` | `string[]` | Decks indexed by the Collision Radar (pick them in Settings). |
| `ragExcludeSuspended` | `bool` | Skip suspended cards when indexing. |
| `persona` | `string` | Your background and interests, used to personalise stories. |
| `openaiCompatBaseUrl` | `string` | Optional. Base URL of an OpenAI-compatible chat API asked when every Gemini model has failed, e.g. `https://integrate.api.nvidia.com/v1`. Empty = off. |
| `openaiCompatModel` | `string` | Optional. That provider's model ID, e.g. `minimaxai/minimax-m3.1-flash`. Empty = off. |
| `openaiCompatApiKey` | `string` | Optional. Sent as `Authorization: Bearer <key>`; not needed for a local server. Shown masked in Settings and never logged. |

### 🛟 Fallback provider (NVIDIA NIM, OpenRouter or Ollama)

On busy evenings every Gemini model can be out of quota or overloaded at the same time. You can add one OpenAI-compatible chat API as a last resort: it is asked only after every Gemini model has failed or been skipped, and every feature (mining, mnemonics, sentences, the Sensei chat) then works as usual. Set it in **Settings → AI Credentials & Model → Fallback provider**, or in `config.json`. Once the URL (and key, for a remote provider) is set, the **Model** dropdown lists the provider's chat models (*↻ Load models* fetches them again), with how each has done as your fallback this week; *Other model ID…* takes any ID the list doesn't have (`POST /api/fallback-provider/models`). The key can also go in `.env` (see [Environment variables](#environment-variables)): with `NVIDIA_API_KEY=nvapi-...` there, only the model is left to pick in Settings.

| Provider | `openaiCompatBaseUrl` | `openaiCompatModel` (example) | Key |
| :--- | :--- | :--- | :--- |
| [NVIDIA NIM](https://build.nvidia.com/) | `https://integrate.api.nvidia.com/v1` | `minimaxai/minimax-m3.1-flash` | Free `nvapi-...` key from build.nvidia.com (rate limited to about 40 requests a minute). |
| [OpenRouter](https://openrouter.ai/) | `https://openrouter.ai/api/v1` | any model ID ending in `:free` | `sk-or-...` key from openrouter.ai/keys. Free models have a small daily request limit. |
| [Ollama](https://ollama.com/) (local) | `http://localhost:11434/v1` | `qwen2.5:14b` | None. Run `ollama pull qwen2.5:14b` first; a 14B model fits in 16–18 GB of RAM. |
| [LM Studio](https://lmstudio.ai/) (local) | `http://localhost:1234/v1` | the model ID LM Studio shows | None. Start its local server first. |

Remote providers get 60s to answer and a server on `localhost` gets 5 minutes, since a local 14B model on a laptop is slow. The provider gets the same cooldowns as a Gemini model: after an overload (5xx), a timeout or a 429 without `Retry-After` it is skipped for 1 to 10 minutes unless nothing else is left; after a 429 with `Retry-After` it is not asked until that time. Its calls are logged as `openai:<model>`, so it shows in **Gemini Usage Today**, the performance dashboard and the fallback order. Pick a model that handles Japanese well: smaller local models are more likely to get furigana wrong. NVIDIA's free catalog changes, which is why the dropdown asks NVIDIA for it. In a test in November 2026, `minimaxai/minimax-m3.1-flash` and `nvidia/nemotron-3-ultra-550b-a55b` produced valid furigana sentences in 15–40s; larger "pro" models often ran past the 60s timeout. With Ollama, give long prompts room by starting it with `OLLAMA_CONTEXT_LENGTH=8192 ollama serve`.

### Environment variables

The app also reads a `.env` file next to `app.py` (git-ignored; start from `cp .env.example .env`). Variables already set in your shell win over `.env`, and keys saved in Settings win over both. Keys are never written to logs or error messages.

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `ANKI_CONNECT_URL` | `http://127.0.0.1:8765` | Where AnkiConnect listens. |
| `LEECH_DOCTOR_CONFIG` | `./config.json` | Config file path. |
| `LEECH_DOCTOR_RAG_DIR` | `./.rag_storage` | Collision Radar index location. |
| `LEECH_DOCTOR_DB` | `./leech_doctor.db` | SQLite database: Gemini call log, cooldowns, learned quotas. |
| `GEMINI_API_KEY` / `GOOGLE_API_KEY` | – | Gemini API key, used when `apiKey` isn't set in Settings. |
| `OPENAI_COMPAT_API_KEY` | – | [Fallback provider](#-fallback-provider-nvidia-nim-openrouter-or-ollama) key, used when `openaiCompatApiKey` isn't set in Settings. |
| `NVIDIA_API_KEY` | – | NVIDIA NIM key, used when neither of the above is set. With only this key, `openaiCompatBaseUrl` defaults to `https://integrate.api.nvidia.com/v1`, so you just pick a model in Settings. |
| `LEECH_DOCTOR_DOTENV` | `1` | Set to `0` to ignore the `.env` file. |
| `LEECH_DOCTOR_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Host names the server answers to. Add your machine's LAN name/IP if you open the app from another device (and start uvicorn with `--host 0.0.0.0`). |

---

## 🩺 Troubleshooting

- **"Could not connect to AnkiConnect"**: Anki must be open with AnkiConnect installed. Restart Anki after installing the add-on.
- **"Note type … was not found in Anki"** when adding a mined card: set **Mining Note Type** in Settings to a note type you have, or install the *Ankidrone Essentials* deck for `Japanese sentences`.
- **"All Review Cards" is empty or shows the wrong cards**: check **"All Review Cards" Scope** in Settings. Leave it empty to use your whole collection.
- **Slow or timed-out Gemini calls, or "high demand" (HTTP 503)**: Google's popular Flash models are often overloaded. The app waits at most 25s per model, then falls back to the models that have answered quickest over the last week, and skips a model that just failed for 1 to 10 minutes. If it keeps happening, check **Settings → Debug: Gemini Models & Fallback Order** and pick the model at the top as yours.
- **Gemini errors mentioning quota (HTTP 429)**: that model's free-tier limit is used up. The app stops asking it until the time Google says the quota resets (midnight Pacific for daily limits) and uses the fallback models meanwhile. It remembers this across restarts in `leech_doctor.db`. To try again sooner, e.g. after upgrading your plan, delete the cooldowns: `sqlite3 leech_doctor.db 'DELETE FROM model_cooldowns'`.
- **"All available Gemini models are busy" every evening**: add a [fallback provider](#-fallback-provider-nvidia-nim-openrouter-or-ollama). If it is set but never answers, the error message lists its reason under `[openai:<model>]`; for a local server, check it is running (`curl http://localhost:11434/v1/models`).
- **"Invalid host header"**: you opened the app under a host name that isn't allowed. Use `http://127.0.0.1:8766` or set `LEECH_DOCTOR_ALLOWED_HOSTS`.

---

## 🧪 Testing

```bash
pip install -r requirements-dev.txt
pytest              # unit tests: no Anki or API key needed, never touch your config.json
ruff check .        # lint
pytest -m integration   # optional: uses your running Anki and real Gemini key (spends quota)
```

---

## 🤝 Contributing

Contributions are warmly welcomed! Please check out [CONTRIBUTING.md](CONTRIBUTING.md) for development setup and guidelines.

---

## 📄 License

The code is distributed under the **MIT License**. See [`LICENSE`](LICENSE).

The bundled kanji datasets come from third parties and keep their own licenses. See [`DATA_SOURCES.md`](DATA_SOURCES.md). `kanjidic_data.json` is an extract of KANJIDIC2 by the [Electronic Dictionary Research and Development Group](https://www.edrdg.org/), used under its [licence](https://www.edrdg.org/edrdg/licence.html) (CC BY-SA 4.0). The extract keeps that licence; the code stays MIT.
