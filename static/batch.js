// Batch Jobs screen: create background jobs, watch them run, review and write results.
// Shown at #batch instead of the card workspace. The server does the work (batch_jobs.py);
// this page only polls /api/batch/overview and acts on jobs and items.
// Uses helpers from app.js: escapeHtml, renderMarkdown, parseFuriganaRuby, showToast,
// openNoteInAnki, loadCards and `state` (decks, personas, JLPT level, mnemonic style).

const batch = {
  overview: null,
  selectedJobId: null,
  status: "ready",
  items: [],
  hasMore: false,
  countsKey: "",
  pollTimer: null,
  badgeTimer: null,
  wroteToAnki: false,
  regenOpen: false, // the "Regenerate all" choice is showing
};

const BATCH_PAGE = 50;
const BATCH_POLL_MS = 4000;
const BATCH_BADGE_POLL_MS = 60000;

const JOB_STATUS = {
  queued: { label: "Loading notes", cls: "badge-info" },
  running: { label: "Running", cls: "badge-mined-active" },
  waiting: { label: "Waiting", cls: "badge-leech" },
  paused: { label: "Paused", cls: "badge-suspended" },
  done: { label: "Done", cls: "badge-jlpt" },
  cancelled: { label: "Cancelled", cls: "badge-subtle" },
  failed: { label: "Failed", cls: "badge-danger" },
};
const ITEM_TABS = [
  ["ready", "To review"],
  ["applied", "Written"],
  ["pending", "Queued"],
  ["failed", "Failed"],
  ["skipped", "Skipped"],
];
const MODE_LABEL = { both: "Mnemonic & sentence", mnemonic: "Mnemonic only", sentence: "Sentence only" };
const FILTER_CLAUSE = {
  leech: "tag:leech",
  leech_active: "tag:leech -is:suspended",
  leech_suspended: "tag:leech is:suspended",
  all: "",
  // Notes with a mnemonic from before the meaning-first format: tagged, or saved from the card screen untagged
  upgrade_v2: '-tag:ai::mnemonic::v2 (tag:ai::mnemonic OR tag:ai-mnemonic-reviewed OR "notes:*TL;DR*" OR "notes:*Synthesis*")',
};

const STYLE_LABEL = {
  meaning: "🧩 meaning-first (v2)", playful: "🤪 playful", historical: "🏛️ historical",
  cinematic: "🎬 cinematic", minimalist: "🧘 minimalist",
};

const $b = (id) => document.getElementById(id);

async function batchApi(url, options = {}) {
  const opts = { ...options };
  if (opts.body && typeof opts.body !== "string") {
    opts.body = JSON.stringify(opts.body);
    opts.headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  }
  const res = await fetch(url, opts);
  let data = null;
  try { data = await res.json(); } catch (e) { /* empty body */ }
  if (!res.ok) throw new Error((data && data.detail) || `Request failed (${res.status})`);
  return data;
}

function plainText(html) {
  const doc = new DOMParser().parseFromString(String(html || ""), "text/html");
  return (doc.body.textContent || "").replace(/\s+/g, " ").trim();
}

function safeHtml(html) {
  return window.DOMPurify ? DOMPurify.sanitize(html) : escapeHtml(html);
}

function fmtIn(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}

function fmtResume(iso) {
  if (!iso) return "";
  const at = new Date(iso);
  const left = (at - Date.now()) / 1000;
  if (left <= 0) return "any moment now";
  return `at ${at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} (in ${fmtIn(left)})`;
}

// ---- routing ---------------------------------------------------------------------------------

function isBatchRoute() {
  return location.hash === "#batch";
}

function syncBatchRoute() {
  const show = isBatchRoute();
  document.body.classList.toggle("batch-mode", show);
  $b("batch-view").classList.toggle("hidden", !show);
  if (show) {
    refreshBatch();
    startBatchPolling();
  } else {
    stopBatchPolling();
    closeBatchNewModal();
    if (batch.wroteToAnki && typeof loadCards === "function") {
      batch.wroteToAnki = false;
      loadCards();  // cards changed in Anki while you were here
    }
  }
}

function openBatchView() {
  if (!isBatchRoute()) location.hash = "batch";
}

function closeBatchView() {
  if (isBatchRoute()) {
    history.pushState("", document.title, location.pathname + location.search);
    syncBatchRoute();
  }
}

function startBatchPolling() {
  stopBatchPolling();
  batch.pollTimer = setInterval(() => {
    if (!document.hidden) refreshBatch();
  }, BATCH_POLL_MS);
}

function stopBatchPolling() {
  if (batch.pollTimer) clearInterval(batch.pollTimer);
  batch.pollTimer = null;
}

// ---- overview --------------------------------------------------------------------------------

async function refreshBatch() {
  try {
    batch.overview = await batchApi("/api/batch/overview");
  } catch (err) {
    $b("batch-runner-activity").textContent = `Can't reach the server: ${err.message}`;
    return;
  }
  renderBatchBadge();
  if (!isBatchRoute()) return;
  renderBatchStatus();
  renderBatchJobs();

  const jobs = batch.overview.jobs;
  if (batch.selectedJobId && !jobs.some((j) => j.id === batch.selectedJobId)) batch.selectedJobId = null;
  if (!batch.selectedJobId && jobs.length) batch.selectedJobId = jobs[0].id;
  const job = jobs.find((j) => j.id === batch.selectedJobId);
  const key = job ? `${job.id}:${JSON.stringify(job.counts)}` : "";
  if (key !== batch.countsKey && !document.querySelector("#batch-detail .batch-item-editor:not(.hidden)")) {
    batch.countsKey = key;
    await loadBatchItems({ keepCount: true });
  } else if (!job) {
    renderBatchDetail();
  }
}

function renderBatchBadge() {
  const badge = $b("batch-nav-badge");
  if (!badge || !batch.overview) return;
  const ready = batch.overview.jobs.reduce((n, j) => n + (j.counts.ready || 0), 0);
  const active = batch.overview.jobs.some((j) => ["queued", "running"].includes(j.status));
  badge.textContent = ready > 0 ? String(ready) : active ? "●" : "";
  badge.classList.toggle("hidden", !ready && !active);
  badge.classList.toggle("is-active", !ready && active);
  badge.title = ready ? `${ready} cards waiting for review` : "A batch job is running";
}

function renderBatchStatus() {
  const { runner, budget } = batch.overview;
  const runnerEl = $b("batch-runner-state");
  runnerEl.classList.toggle("is-busy", runner.activity !== "Idle");
  runnerEl.classList.toggle("is-off", !runner.running);
  $b("batch-runner-activity").textContent = runner.running
    ? runner.activity
    : "The background runner isn't running (restart the server to start it).";

  $b("batch-budget-used").textContent = budget.used;
  const input = $b("batch-budget-input");
  if (document.activeElement !== input && $b("btn-batch-budget-save").classList.contains("hidden")) {
    input.value = budget.limit;
  }
  $b("batch-budget-reset").textContent = `· quota resets in ${fmtIn(budget.resetsInSeconds)}`;
  const pct = budget.limit ? Math.min(100, (budget.used / budget.limit) * 100) : 0;
  const fill = $b("batch-budget-fill");
  fill.style.width = `${pct}%`;
  fill.classList.toggle("is-full", budget.limit > 0 && budget.used >= budget.limit);
}

function jobProgressHtml(job) {
  const c = job.counts;
  const total = job.total || 1;
  const seg = (n, cls) => (n ? `<span class="${cls}" style="width:${(n / total) * 100}%"></span>` : "");
  return `<div class="batch-progress" role="img" aria-label="${job.total - (c.pending || 0)} of ${job.total} cards processed">
      ${seg(c.applied, "seg-applied")}${seg(c.ready, "seg-ready")}${seg(c.skipped, "seg-skipped")}${seg(c.failed, "seg-failed")}
    </div>`;
}

function jobNoteHtml(job) {
  if (job.status === "waiting") {
    return `<p class="batch-job-note">⏳ ${escapeHtml(job.lastError || "Waiting for quota")} Resumes ${escapeHtml(fmtResume(job.resumeAt))}.</p>`;
  }
  if (job.status === "queued" && job.lastError) {
    return `<p class="batch-job-note is-error">⚠ ${escapeHtml(job.lastError)} Trying again ${escapeHtml(fmtResume(job.resumeAt))}.</p>`;
  }
  if (job.lastError && !["done", "cancelled"].includes(job.status)) {
    return `<p class="batch-job-note is-error">⚠ ${escapeHtml(job.lastError)}</p>`;
  }
  return "";
}

function renderBatchJobs() {
  const list = $b("batch-jobs-list");
  const jobs = batch.overview.jobs;
  if (!jobs.length) {
    list.innerHTML = `<div class="empty-state glass-card"><p>No batch jobs yet.</p>
      <p class="form-help">Start one with <strong>+ New Job</strong>: for example every leech in a deck, or a whole JLPT Tango deck.</p></div>`;
    return;
  }
  list.innerHTML = jobs.map((job) => {
    const st = JOB_STATUS[job.status] || { label: job.status, cls: "badge-subtle" };
    const c = job.counts;
    const counts = [
      c.ready ? `<strong>${c.ready}</strong> to review` : "",
      c.applied ? `${c.applied} written` : "",
      c.pending ? `${c.pending} queued` : "",
      c.failed ? `<span class="text-rose">${c.failed} failed</span>` : "",
      c.skipped ? `${c.skipped} skipped` : "",
    ].filter(Boolean).join(" · ") || (job.status === "queued" ? "Loading notes from Anki…" : "No cards");
    const active = ["queued", "running", "waiting"].includes(job.status);
    const buttons = [
      active ? `<button type="button" class="btn-tiny" data-action="pause">⏸ Pause</button>` : "",
      ["paused", "waiting"].includes(job.status) ? `<button type="button" class="btn-tiny" data-action="resume">▶ ${job.status === "waiting" ? "Try now" : "Resume"}</button>` : "",
      c.failed ? `<button type="button" class="btn-tiny" data-action="retry_failed">↻ Retry failed</button>` : "",
      active || job.status === "paused" ? `<button type="button" class="btn-tiny" data-action="cancel">✕ Cancel</button>` : "",
      !active ? `<button type="button" class="btn-tiny btn-tiny-danger" data-action="delete">🗑 Delete</button>` : "",
    ].join("");
    return `<article class="batch-job glass-card${job.id === batch.selectedJobId ? " is-selected" : ""}" data-job-id="${job.id}" tabindex="0">
        <header class="batch-job-head">
          <h3>${escapeHtml(job.name)}</h3>
          <span class="badge ${st.cls}">${escapeHtml(st.label)}</span>
        </header>
        <code class="batch-job-query">${escapeHtml(job.query)}</code>
        ${jobProgressHtml(job)}
        <p class="batch-job-counts">${counts}</p>
        <p class="batch-job-meta">${escapeHtml(MODE_LABEL[job.mode] || job.mode)} · ${job.applyMode === "auto" ? "writes automatically" : "review first"}${job.mnemonicTag && job.settings ? ` · ${escapeHtml(STYLE_LABEL[job.settings.mnemonicStyle] || job.settings.mnemonicStyle || "")}` : ""}${job.settings && job.settings.replaceMnemonic ? " · replaces old mnemonics" : ""} · ${job.chunkSize}/request · ${job.requests} requests</p>
        ${jobNoteHtml(job)}
        <div class="batch-job-actions">${buttons}</div>
      </article>`;
  }).join("");
}

async function jobAction(jobId, action) {
  try {
    if (action === "delete") {
      if (!confirm("Delete this job and its results from Leech Doctor? Cards already written to Anki stay as they are.")) return;
      await batchApi(`/api/batch/jobs/${jobId}`, { method: "DELETE" });
      showToast("Job deleted", "success");
    } else {
      if (action === "cancel" && !confirm("Cancel this job? Results you haven't reviewed stay here.")) return;
      await batchApi(`/api/batch/jobs/${jobId}/action`, { method: "POST", body: { action } });
    }
    batch.countsKey = "";
    await refreshBatch();
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ---- job detail ------------------------------------------------------------------------------

function selectedJob() {
  return batch.overview && batch.overview.jobs.find((j) => j.id === batch.selectedJobId);
}

async function loadBatchItems({ keepCount = false, append = false } = {}) {
  const job = selectedJob();
  if (!job) {
    batch.items = [];
    renderBatchDetail();
    return;
  }
  const offset = append ? batch.items.length : 0;
  const limit = keepCount ? Math.max(BATCH_PAGE, batch.items.length) : BATCH_PAGE;
  try {
    const data = await batchApi(`/api/batch/jobs/${job.id}/items?status=${batch.status}&offset=${offset}&limit=${Math.min(limit, 200)}`);
    batch.items = append ? batch.items.concat(data.items) : data.items;
    batch.hasMore = data.items.length === Math.min(limit, 200);
  } catch (err) {
    showToast(err.message, "error");
  }
  renderBatchDetail();
}

function renderBatchDetail() {
  const detail = $b("batch-detail");
  const job = selectedJob();
  if (!job) {
    detail.innerHTML = `<div class="empty-state"><p>Pick a job to review its cards.</p></div>`;
    return;
  }
  const tabs = ITEM_TABS.map(([status, label]) => {
    const n = job.counts[status] || 0;
    return `<button type="button" class="batch-tab${status === batch.status ? " active" : ""}" data-status="${status}" role="tab" aria-selected="${status === batch.status}">${label} <span class="batch-tab-count">${n}</span></button>`;
  }).join("");
  const ready = job.counts.ready || 0;
  const showBulk = batch.status === "ready" && ready;
  if (!showBulk) batch.regenOpen = false;
  const bulk = showBulk
    ? `<div class="batch-bulk-actions">
        <button type="button" class="btn-ghost" data-action="regen-open" aria-expanded="${batch.regenOpen}">↻ Regenerate all</button>
        <button type="button" class="btn-success" data-action="apply-ready">✓ Write all ${ready} to Anki</button>
      </div>`
    : "";
  const emptyText = {
    ready: job.counts.pending ? "Nothing to review yet: results appear here as requests come back." : "Nothing waiting for review.",
    applied: "No cards written to Anki yet.",
    pending: "Nothing queued.",
    failed: "No failures.",
    skipped: "No skipped cards.",
  }[batch.status];
  const items = batch.items.length
    ? batch.items.map(itemHtml).join("")
    : `<div class="empty-state"><p>${emptyText}</p></div>`;
  const more = batch.hasMore ? `<button type="button" class="btn-ghost batch-more" data-action="more">Load more</button>` : "";
  detail.innerHTML = `<header class="batch-detail-head">
      <h3>${escapeHtml(job.name)}</h3>
      ${bulk}
    </header>
    ${showBulk && batch.regenOpen ? regenChoiceHtml(job, ready) : ""}
    <div class="batch-tabs" role="tablist">${tabs}</div>
    <div class="batch-items">${items}${more}</div>`;
}

function regenChoiceHtml(job, ready) {
  const requests = Math.ceil(ready / Math.max(1, job.chunkSize || 8));
  const choices = job.mode === "both"
    ? `<button type="button" class="btn-primary" data-action="regen-ready" data-parts="mnemonic">Mnemonics only</button>
       <button type="button" class="btn-ghost" data-action="regen-ready" data-parts="mnemonic,sentence">Mnemonics and sentences</button>`
    : `<button type="button" class="btn-primary" data-action="regen-ready" data-parts="${job.mode}">Regenerate</button>`;
  return `<div class="batch-regen-choice" role="group" aria-label="Regenerate all">
      <p>Regenerate the ${ready} card${ready === 1 ? "" : "s"} waiting for review? Their current results are discarded.
        About ${requests} request${requests === 1 ? "" : "s"}${job.mode === "both" ? "; anything you don't regenerate is kept" : ""}.</p>
      <div class="batch-regen-buttons">${choices}
        <button type="button" class="btn-ghost" data-action="regen-close">Cancel</button>
      </div>
    </div>`;
}

async function regenerateAllReady(button) {
  const job = selectedJob();
  if (!job) return;
  const parts = button.dataset.parts.split(",");
  button.closest(".batch-regen-choice").querySelectorAll("button").forEach((b) => { b.disabled = true; });
  try {
    const res = await batchApi(`/api/batch/jobs/${job.id}/regenerate-ready`, {
      method: "POST",
      body: { parts },
    });
    showToast(`Queued ${res.queued} cards to regenerate`, "success");
    batch.regenOpen = false;
  } catch (err) {
    showToast(err.message, "error");
  }
  batch.countsKey = "";
  await refreshBatch();
  renderBatchDetail();
}

function sentenceHtml(s) {
  if (!s || !s.sentKanji) return "";
  return `<div class="batch-item-sentence">
      <div class="batch-sentence-ruby" lang="ja">${safeHtml(parseFuriganaRuby(s.sentFurigana || s.sentKanji))}</div>
      <div class="batch-sentence-eng">${escapeHtml(s.sentEng || "")}</div>
      ${s.themeUsed ? `<div class="batch-sentence-theme">${escapeHtml(s.themeUsed)}${s.rationale ? ` · ${escapeHtml(s.rationale)}` : ""}</div>` : ""}
    </div>`;
}

function itemHtml(item) {
  const statusBadge = {
    ready: ["badge-jlpt", "To review"], applied: ["badge-mined-active", "Written"], pending: ["badge-info", "Queued"],
    failed: ["badge-danger", "Failed"], skipped: ["badge-subtle", "Skipped"],
  }[item.status] || ["badge-subtle", item.status];
  const old = item.oldSentence && item.oldSentence.sentKanji && item.sentence
    ? `<details class="batch-old-sentence"><summary>Current sentence on the card</summary>${sentenceHtml(item.oldSentence)}</details>`
    : "";
  const replaced = item.replacesMnemonic && item.status !== "applied"
    ? `<details class="batch-old-sentence"><summary>Replaces this mnemonic on the card</summary><div class="batch-item-mnemonic">${renderMarkdown(item.replacesMnemonic)}</div></details>`
    : "";
  const error = item.error && item.status !== "applied"
    ? `<p class="batch-item-error">⚠ ${escapeHtml(item.error)}${item.attempts ? ` (attempt ${item.attempts})` : ""}</p>`
    : "";
  const can = (s) => s.includes(item.status);
  const actions = [
    can(["ready"]) ? `<button type="button" class="btn-primary-sm" data-action="apply">✓ Write to Anki</button>` : "",
    can(["ready"]) ? `<button type="button" class="btn-ghost-sm" data-action="edit">✏️ Edit</button>` : "",
    can(["ready", "failed", "skipped"]) ? `<button type="button" class="btn-ghost-sm" data-action="regenerate">↻ Regenerate</button>` : "",
    can(["ready", "failed", "pending"]) ? `<button type="button" class="btn-ghost-sm" data-action="skip">Skip</button>` : "",
    `<button type="button" class="btn-ghost-sm" data-action="browse" title="Open this note in Anki's browser">Open in Anki</button>`,
  ].join("");
  const s = item.sentence || {};
  const editor = can(["ready"]) ? `<div class="batch-item-editor hidden">
      ${item.mnemonic !== null ? `<label class="form-help">Mnemonic (markdown)<textarea class="input-textarea" data-field="mnemonic" rows="8">${escapeHtml(item.mnemonic || "")}</textarea></label>` : ""}
      ${item.sentence ? `<label class="form-help">Sentence<input class="input-text" data-field="sentKanji" value="${escapeHtml(s.sentKanji || "")}" lang="ja"></label>
      <label class="form-help">Sentence with readings<input class="input-text" data-field="sentFurigana" value="${escapeHtml(s.sentFurigana || "")}" lang="ja"></label>
      <label class="form-help">English<input class="input-text" data-field="sentEng" value="${escapeHtml(s.sentEng || "")}"></label>` : ""}
      <div class="batch-item-actions">
        <button type="button" class="btn-primary-sm" data-action="save-edit">✓ Save &amp; Write to Anki</button>
        <button type="button" class="btn-ghost-sm" data-action="cancel-edit">Cancel</button>
      </div>
    </div>` : "";
  return `<article class="batch-item" data-item-id="${item.id}" data-note-id="${item.noteId}">
      <header class="batch-item-head">
        <div>
          <span class="batch-item-word" lang="ja">${escapeHtml(item.vocab)}</span>
          <span class="batch-item-reading" lang="ja">${escapeHtml(plainText(item.reading))}</span>
          <span class="batch-item-meaning">${escapeHtml(plainText(item.meaning))}</span>
        </div>
        <div class="batch-item-badges">
          ${item.isGrammar ? `<span class="badge badge-info">Grammar</span>` : ""}
          <span class="badge badge-subtle">${escapeHtml((item.deckName || "").split("::").pop())}</span>
          <span class="badge ${statusBadge[0]}">${statusBadge[1]}</span>
        </div>
      </header>
      <div class="batch-item-view">
        ${item.mnemonic ? `<div class="batch-item-mnemonic">${renderMarkdown(item.mnemonic)}</div>` : ""}
        ${replaced}
        ${sentenceHtml(item.sentence)}
        ${old}
        ${error}
        <div class="batch-item-actions">${actions}</div>
      </div>
      ${editor}
    </article>`;
}

async function itemAction(article, action) {
  const id = Number(article.dataset.itemId);
  const noteId = Number(article.dataset.noteId);
  const view = article.querySelector(".batch-item-view");
  const editor = article.querySelector(".batch-item-editor");
  try {
    if (action === "browse") {
      await openNoteInAnki(noteId);
      return;
    }
    if (action === "edit") {
      view.classList.add("hidden");
      editor.classList.remove("hidden");
      const first = editor.querySelector("textarea, input");
      if (first) first.focus();
      return;
    }
    if (action === "cancel-edit") {
      editor.classList.add("hidden");
      view.classList.remove("hidden");
      return;
    }
    article.classList.add("is-busy");
    if (action === "apply" || action === "save-edit") {
      const body = {};
      if (action === "save-edit") {
        const field = (name) => editor.querySelector(`[data-field="${name}"]`);
        if (field("mnemonic")) body.mnemonic = field("mnemonic").value.trim();
        if (field("sentKanji")) {
          body.sentence = {
            sentKanji: field("sentKanji").value.trim(),
            sentFurigana: field("sentFurigana").value.trim(),
            sentEng: field("sentEng").value.trim(),
          };
        }
      }
      await batchApi(`/api/batch/items/${id}/apply`, { method: "POST", body });
      batch.wroteToAnki = true;
      showToast("Written to Anki", "success");
    } else if (action === "skip") {
      await batchApi(`/api/batch/items/${id}/skip`, { method: "POST" });
    } else if (action === "regenerate") {
      await batchApi(`/api/batch/items/${id}/regenerate`, { method: "POST" });
      showToast("Queued again: it goes out with the next request", "info");
    }
    batch.items = batch.items.filter((it) => it.id !== id);
    article.remove();
    batch.countsKey = "";
    await refreshBatch();
  } catch (err) {
    article.classList.remove("is-busy");
    showToast(err.message, "error");
  }
}

async function applyAllReady(button) {
  const job = selectedJob();
  if (!job) return;
  const n = job.counts.ready || 0;
  if (!confirm(`Write all ${n} reviewed cards to Anki? Mnemonics are added to the notes and new sentences replace the old ones (their audio is cleared).`)) return;
  button.disabled = true;
  button.textContent = "Writing…";
  try {
    const res = await batchApi(`/api/batch/jobs/${job.id}/apply-ready`, { method: "POST" });
    batch.wroteToAnki = batch.wroteToAnki || res.applied > 0;
    if (res.failed) showToast(`Wrote ${res.applied}; ${res.failed} failed: ${res.errors[0] || ""}`, "error");
    else showToast(`Wrote ${res.applied} cards to Anki`, "success");
  } catch (err) {
    showToast(err.message, "error");
  }
  batch.countsKey = "";
  await refreshBatch();
}

// ---- new job ---------------------------------------------------------------------------------

function buildBatchQuery(event) {
  const deck = $b("batch-deck").value;
  // A deck named for a JLPT level (e.g. "JLPT Tango N2") suggests that level for its sentences
  const level = deck.match(/\bN([1-5])\b/i);
  if (level && event && event.target && event.target.id === "batch-deck") $b("batch-jlpt").value = `N${level[1]}`;
  const clause = FILTER_CLAUSE[$b("batch-filter").value] || "";
  const deckPart = deck ? `deck:"${deck.replace(/"/g, "")}"` : "";
  $b("batch-query").value = [deckPart, clause].filter(Boolean).join(" ") || "deck:*";
  $b("batch-estimate").textContent = "";
  $b("batch-query-count").textContent = "Built from the deck and cards above; you can edit it.";
}

function openBatchNewModal() {
  const deckSelect = $b("batch-deck");
  const decks = (state.decks || []).map((d) => d.name).filter(Boolean);
  deckSelect.innerHTML = `<option value="">All decks</option>` +
    decks.map((name) => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`).join("");
  if (state.selectedDeck && decks.includes(state.selectedDeck)) deckSelect.value = state.selectedDeck;
  const level = (state.jlptLevel || "N3");
  $b("batch-jlpt").value = ["N5", "N4", "N3", "N2", "N1"].includes(level) ? level : "general";
  const personas = state.activePersonas || [];
  $b("batch-persona-summary").textContent = personas.length
    ? `Sentences use your ${personas.length} active personas (${personas.map((p) => p.split(",")[0].trim()).join(", ")}). Change them on the card screen before starting.`
    : "";
  $b("batch-style").value = STYLE_LABEL[state.mnemonicStyle] ? state.mnemonicStyle : "meaning";
  buildBatchQuery({ target: deckSelect });
  $b("batch-new-modal").classList.remove("hidden");
  deckSelect.focus();
}

function closeBatchNewModal() {
  const modal = $b("batch-new-modal");
  if (modal) modal.classList.add("hidden");
}

async function countBatchCards() {
  const query = $b("batch-query").value.trim();
  if (!query) return;
  const out = $b("batch-query-count");
  out.textContent = "Counting…";
  try {
    const { notes } = await batchApi("/api/batch/preview", { method: "POST", body: { query } });
    out.textContent = `${notes} notes match this search.`;
    const chunk = Math.max(1, Math.min(20, Number($b("batch-chunk").value) || 8));
    const requests = Math.ceil(notes / chunk);
    const budget = batch.overview ? batch.overview.budget.limit : 0;
    const days = budget ? Math.ceil(requests / budget) : null;
    $b("batch-estimate").textContent = notes
      ? `About ${requests} requests at ${chunk} cards each${days ? `, roughly ${days} day${days === 1 ? "" : "s"} at your budget of ${budget} a day` : ""}. Notes that are already done are skipped, so it may be fewer.`
      : "";
  } catch (err) {
    out.textContent = `⚠ ${err.message}`;
  }
}

async function submitBatchJob(e) {
  e.preventDefault();
  const button = $b("btn-create-batch");
  const radio = (name) => (document.querySelector(`input[name="${name}"]:checked`) || {}).value;
  const deck = $b("batch-deck").value;
  const filterLabel = $b("batch-filter").selectedOptions[0].textContent.replace(/^\W+/, "").trim();
  const body = {
    name: `${deck ? deck.split("::").pop() : "All decks"} · ${filterLabel}`,
    query: $b("batch-query").value.trim(),
    mode: radio("batch-mode"),
    applyMode: radio("batch-apply"),
    chunkSize: Number($b("batch-chunk").value) || 8,
    skipDone: $b("batch-skip-done").checked,
    replaceMnemonic: $b("batch-replace-mnemonic").checked,
    personas: state.activePersonas,
    jlptLevel: $b("batch-jlpt").value,
    mnemonicStyle: $b("batch-style").value,
  };
  button.disabled = true;
  try {
    const { id } = await batchApi("/api/batch/jobs", { method: "POST", body });
    closeBatchNewModal();
    batch.selectedJobId = id;
    batch.status = "ready";
    batch.countsKey = "";
    showToast("Job started: it loads the notes from Anki, then works in the background", "success");
    await refreshBatch();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    button.disabled = false;
  }
}

async function saveBatchBudget() {
  const value = Math.max(0, Number($b("batch-budget-input").value) || 0);
  try {
    await batchApi("/api/batch/settings", { method: "POST", body: { dailyBudget: value } });
    $b("btn-batch-budget-save").classList.add("hidden");
    showToast(value ? `Batch jobs may use ${value} requests a day` : "Batch jobs may use all of the daily quota", "success");
    await refreshBatch();
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ---- wiring ----------------------------------------------------------------------------------

function initBatch() {
  $b("btn-open-batch").addEventListener("click", openBatchView);
  $b("btn-batch-back").addEventListener("click", closeBatchView);
  $b("btn-batch-new").addEventListener("click", openBatchNewModal);
  $b("btn-close-batch-new").addEventListener("click", closeBatchNewModal);
  $b("btn-cancel-batch-new").addEventListener("click", closeBatchNewModal);
  $b("btn-batch-count").addEventListener("click", countBatchCards);
  $b("batch-new-form").addEventListener("submit", submitBatchJob);
  $b("batch-deck").addEventListener("change", buildBatchQuery);
  $b("batch-filter").addEventListener("change", (e) => {
    buildBatchQuery(e);
    if ($b("batch-filter").value === "upgrade_v2") {
      // Upgrading means: meaning-first mnemonics that replace the old ones, nothing else
      $b("batch-style").value = "meaning";
      $b("batch-replace-mnemonic").checked = true;
      const mode = document.querySelector('input[name="batch-mode"][value="mnemonic"]');
      if (mode) mode.checked = true;
    }
  });
  $b("batch-budget-input").addEventListener("input", () => $b("btn-batch-budget-save").classList.remove("hidden"));
  $b("batch-budget-input").addEventListener("keydown", (e) => { if (e.key === "Enter") saveBatchBudget(); });
  $b("btn-batch-budget-save").addEventListener("click", saveBatchBudget);
  $b("batch-new-modal").addEventListener("click", (e) => { if (e.target.id === "batch-new-modal") closeBatchNewModal(); });

  $b("batch-jobs-list").addEventListener("click", (e) => {
    const card = e.target.closest(".batch-job");
    if (!card) return;
    const jobId = Number(card.dataset.jobId);
    const button = e.target.closest("[data-action]");
    if (button) {
      jobAction(jobId, button.dataset.action);
      return;
    }
    selectBatchJob(jobId);
  });
  $b("batch-jobs-list").addEventListener("keydown", (e) => {
    const card = e.target.closest(".batch-job");
    if (card && e.target === card && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      selectBatchJob(Number(card.dataset.jobId));
    }
  });

  $b("batch-detail").addEventListener("click", (e) => {
    const tab = e.target.closest(".batch-tab");
    if (tab) {
      batch.status = tab.dataset.status;
      batch.items = [];
      loadBatchItems();
      return;
    }
    const button = e.target.closest("[data-action]");
    if (!button) return;
    const action = button.dataset.action;
    if (action === "apply-ready") applyAllReady(button);
    else if (action === "regen-open" || action === "regen-close") {
      batch.regenOpen = action === "regen-open" && !batch.regenOpen;
      renderBatchDetail();
    } else if (action === "regen-ready") regenerateAllReady(button);
    else if (action === "more") loadBatchItems({ append: true });
    else {
      const article = button.closest(".batch-item");
      if (article) itemAction(article, action);
    }
  });

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$b("batch-new-modal").classList.contains("hidden")) closeBatchNewModal();
  });
  window.addEventListener("hashchange", syncBatchRoute);

  // The nav badge (cards to review) stays fresh on the card screen too
  refreshBatch();
  batch.badgeTimer = setInterval(() => {
    if (!isBatchRoute() && !document.hidden) refreshBatch();
  }, BATCH_BADGE_POLL_MS);
  if (isBatchRoute()) syncBatchRoute();
}

function selectBatchJob(jobId) {
  if (batch.selectedJobId === jobId) return;
  batch.selectedJobId = jobId;
  batch.status = "ready";
  batch.regenOpen = false;
  batch.items = [];
  batch.countsKey = "";
  document.querySelectorAll(".batch-job").forEach((el) => el.classList.toggle("is-selected", Number(el.dataset.jobId) === jobId));
  refreshBatch();
}

document.addEventListener("DOMContentLoaded", initBatch);
