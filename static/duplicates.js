// Duplicate finder screen: words in decks you haven't started that you already have elsewhere.
// Shown at #duplicates instead of the card workspace. The server compares the cards
// (duplicates.py); this page shows each pair side by side and suspends, restores or keeps them.
// Uses helpers from app.js (escapeHtml, parseFuriganaRuby, showToast, openNoteInAnki, loadCards)
// and batch.js (batchApi, plainText).

const dups = {
  decks: [],
  targets: null, // decks with the extra cards; null = the server's default (decks not started)
  against: null, // decks you already have the word in
  items: [],
  tab: "same",
  loading: false,
  request: 0, // the newest scan wins when decks are ticked quickly
  confirmAll: false,
  changedAnki: false,
};

const DUP_STORE = "anki_duplicate_decks";
const DUP_TABS = [
  ["same", "Same word", "The card you have already teaches this meaning. Suspend the extra one."],
  ["meaning", "Check the meaning", "Same spelling, but the definitions differ. It may be a new meaning worth learning, or only a synonym (answer / response)."],
  ["reading", "Different reading", "Same spelling, read differently. Usually another word, so keeping both is a good default."],
  ["kept", "Kept", "You chose to keep both. These are tagged dup::keep and won't be offered again."],
  ["suspended", "Suspended", "Suspended here and tagged dup::suspended. Restore puts a card back as it was."],
];
const DUP_STATUS = {
  new: { label: "New", cls: "badge-subtle" },
  learning: { label: "Learning", cls: "badge-info" },
  mature: { label: "Mature", cls: "badge-mined-active" },
};

const $d = (id) => document.getElementById(id);
const deckShort = (name) => String(name || "").split("::").pop();

// ---- routing ---------------------------------------------------------------------------------

function isDupRoute() {
  return location.hash === "#duplicates";
}

function syncDupRoute() {
  const show = isDupRoute();
  const wasShown = document.body.classList.contains("dup-mode");
  document.body.classList.toggle("dup-mode", show);
  $d("dup-view").classList.toggle("hidden", !show);
  if (show && !wasShown) scanDuplicates();
  if (!show && dups.changedAnki && typeof loadCards === "function") {
    dups.changedAnki = false;
    loadCards();
  }
}

function closeDupView() {
  history.pushState("", document.title, location.pathname + location.search);
  syncDupRoute();
}

// ---- scanning --------------------------------------------------------------------------------

function readDupDecks() {
  try {
    const saved = JSON.parse(localStorage.getItem(DUP_STORE) || "null");
    if (saved && Array.isArray(saved.targets) && Array.isArray(saved.against)) {
      dups.targets = saved.targets;
      dups.against = saved.against;
    }
  } catch (e) { /* unreadable: use the defaults */ }
}

async function scanDuplicates() {
  const request = ++dups.request;
  dups.loading = true;
  dups.confirmAll = false;
  renderDups();
  try {
    const params = new URLSearchParams();
    if (dups.targets && dups.against) {
      params.set("targets", dups.targets.join("\n"));
      params.set("against", dups.against.join("\n"));
    }
    const data = await batchApi(`/api/duplicates?${params}`);
    if (request !== dups.request) return;
    Object.assign(dups, { decks: data.decks, targets: data.targets, against: data.against, items: data.items });
    dups.loading = false;
    renderDups();
  } catch (err) {
    if (request !== dups.request) return;
    dups.loading = false;
    dups.items = [];
    renderDups(err.message);
  }
}

function toggleDupDeck(list, name, on) {
  dups[list] = on ? [...new Set([...dups[list], name])] : dups[list].filter((n) => n !== name);
  localStorage.setItem(DUP_STORE, JSON.stringify({ targets: dups.targets, against: dups.against }));
  scanDuplicates();
}

function resetDupDecks() {
  localStorage.removeItem(DUP_STORE);
  dups.targets = dups.against = null;
  scanDuplicates();
}

// ---- rendering -------------------------------------------------------------------------------

function dupTabItems(tab) {
  return dups.items.filter((i) => (i.state === "open" ? i.kind : i.state) === tab);
}

function renderDupDecks() {
  const pills = (list) => dups.decks.map((d) => `
    <label class="batch-pill" title="${escapeHtml(d.name)}">
      <input type="checkbox" data-list="${list}" value="${escapeHtml(d.name)}" ${(dups[list] || []).includes(d.name) ? "checked" : ""}>
      ${escapeHtml(deckShort(d.name))}${list === "targets" && d.upcoming ? ' <span class="dupes-pill-note">not started</span>' : ""}
    </label>`).join("");
  // Keep keyboard focus on the box that was just ticked
  const focused = document.activeElement && document.activeElement.dataset ? { ...document.activeElement.dataset, value: document.activeElement.value } : {};
  $d("dup-targets").innerHTML = pills("targets");
  $d("dup-against").innerHTML = pills("against");
  if (focused.list) {
    const box = [...document.querySelectorAll(`#dup-view input[data-list="${focused.list}"]`)].find((b) => b.value === focused.value);
    if (box) box.focus();
  }
}

function dupSentence(html) {
  const clean = window.DOMPurify
    ? DOMPurify.sanitize(html || "", { ALLOWED_TAGS: ["b", "strong"], ALLOWED_ATTR: [] })
    : escapeHtml(plainText(html));
  return clean.trim();
}

function dupCardHtml(card, label) {
  const status = card.suspended ? { label: "Suspended", cls: "badge-suspended" } : DUP_STATUS[card.status];
  const definition = plainText(card.definition);
  const reading = parseFuriganaRuby(escapeHtml(plainText(card.furigana) || card.word));
  const sentence = dupSentence(card.sentence);
  return `<div class="dupes-card">
      <div class="dupes-card-head">
        <span class="dupes-card-label">${label}</span>
        <span class="badge badge-jlpt" title="${escapeHtml(card.deckName)}">${escapeHtml(deckShort(card.deckName))}</span>
        <span class="badge ${status.cls}">${status.label}</span>
        <button type="button" class="btn-tiny dupes-open" data-action="open" data-note-id="${card.noteId}" title="Open this note in Anki's browser">Open in Anki</button>
      </div>
      <p class="dupes-card-word">${reading}</p>
      <p class="dupes-card-def">${escapeHtml(definition.length > 220 ? `${definition.slice(0, 220)}…` : definition) || "<em>No definition</em>"}</p>
      ${sentence ? `<p class="dupes-card-sentence" lang="ja">${sentence}</p>` : ""}
      ${card.sentenceEng ? `<p class="dupes-card-eng">${escapeHtml(card.sentenceEng)}</p>` : ""}
    </div>`;
}

function dupItemHtml(item) {
  const actions = {
    open: `<button type="button" class="btn-primary btn-dup" data-action="suspend">Suspend extra</button>
           <button type="button" class="btn-ghost btn-dup" data-action="keep">Keep both</button>`,
    kept: '<button type="button" class="btn-ghost btn-dup" data-action="unkeep">Review again</button>',
    suspended: '<button type="button" class="btn-ghost btn-dup" data-action="restore">Restore</button>',
  }[item.state];
  const known = item.known.length
    ? item.known.map((k) => dupCardHtml(k, "You have")).join("")
    : '<div class="dupes-card"><p class="dupes-card-def">The other card of this word is no longer active. Restore this one to keep studying it.</p></div>';
  return `<article class="batch-item dupes-item" data-note-id="${item.extra.noteId}">
      <div class="dupes-pair">
        <div class="dupes-side">${known}</div>
        <div class="dupes-side">${dupCardHtml(item.extra, "Extra")}</div>
      </div>
      <div class="dupes-actions">${actions}</div>
    </article>`;
}

function renderDups(error = "") {
  renderDupDecks();
  $d("btn-dup-rescan").disabled = dups.loading;
  const list = $d("dup-results");
  list.setAttribute("aria-busy", String(dups.loading));
  if (error) {
    list.innerHTML = `<div class="empty-state"><p>Couldn't read your decks: ${escapeHtml(error)}</p></div>`;
    return;
  }
  if (dups.loading) {
    list.innerHTML = '<div class="empty-state"><p>Comparing your decks…</p></div>';
    return;
  }
  if (!dups.targets.length || !dups.against.length) {
    list.innerHTML = '<div class="empty-state"><p>Tick at least one deck in each row.</p></div>';
    return;
  }

  const items = dupTabItems(dups.tab);
  const tabs = DUP_TABS.map(([key, label]) => `
    <button type="button" class="batch-tab ${key === dups.tab ? "active" : ""}" data-tab="${key}" aria-pressed="${key === dups.tab}">
      ${label}<span class="batch-tab-count">${dupTabItems(key).length}</span>
    </button>`).join("");
  let bulk = "";
  if (dups.tab === "same" && items.length > 1) {
    bulk = dups.confirmAll
      ? `<div class="batch-regen-choice">
           <p>Suspend all ${items.length} extra cards listed below? Nothing is deleted, and you can restore them under Suspended.</p>
           <div class="batch-regen-buttons">
             <button type="button" class="btn-primary" data-action="suspend-all">Suspend ${items.length} cards</button>
             <button type="button" class="btn-ghost" data-action="confirm-close">Cancel</button>
           </div>
         </div>`
      : `<div><button type="button" class="btn-ghost" data-action="confirm-open">Suspend all ${items.length}…</button></div>`;
  }
  list.innerHTML = `
    <div class="batch-tabs">${tabs}</div>
    <p class="dupes-help">${DUP_TABS.find(([key]) => key === dups.tab)[2]}</p>
    ${bulk}
    <div class="batch-items">${items.map(dupItemHtml).join("") || '<div class="empty-state"><p>Nothing here.</p></div>'}</div>`;
}

// ---- actions ---------------------------------------------------------------------------------

const DUP_ACTIONS = {
  suspend: { state: "suspended", undo: "restore", done: (n, w) => (n === 1 ? `Suspended the extra ${w}` : `Suspended ${n} extra cards`) },
  restore: { state: "open", done: (n, w) => (n === 1 ? `Restored ${w}` : `Restored ${n} cards`) },
  keep: { state: "kept", undo: "unkeep", done: (n, w) => `Keeping both cards of ${w}` },
  unkeep: { state: "open", done: (n, w) => `${w} is back in the list` },
};

async function dupAction(action, noteIds) {
  const spec = DUP_ACTIONS[action];
  const ids = new Set(noteIds);
  const items = dups.items.filter((i) => ids.has(i.extra.noteId));
  if (!items.length) return;
  const cards = [...document.querySelectorAll("#dup-results .dupes-item")];
  const position = cards.findIndex((el) => ids.has(Number(el.dataset.noteId)));
  const hadFocus = position >= 0 && cards[position].contains(document.activeElement);
  cards.forEach((el) => {
    if (ids.has(Number(el.dataset.noteId))) el.classList.add("is-busy");
  });
  try {
    await batchApi(`/api/duplicates/${action}`, { method: "POST", body: { noteIds } });
    dups.changedAnki = true;
    items.forEach((i) => {
      i.state = spec.state;
      i.extra.suspended = spec.state === "suspended";
    });
    const undo = spec.undo && { label: "Undo", onClick: () => dupAction(spec.undo, noteIds) };
    showToast(spec.done(items.length, plainText(items[0].extra.word)), "success", undo);
  } catch (err) {
    showToast(err.message, "error");
  }
  dups.confirmAll = false;
  renderDups();
  if (hadFocus) { // the next card takes this one's place; let the keyboard carry on there
    const next = document.querySelectorAll("#dup-results .dupes-item")[position];
    const button = next && next.querySelector(".dupes-actions button");
    if (button) button.focus({ preventScroll: true });
  }
}

function initDuplicates() {
  if (!$d("dup-view")) return;
  readDupDecks();
  $d("btn-open-duplicates").addEventListener("click", () => { location.hash = "duplicates"; });
  $d("btn-dup-back").addEventListener("click", closeDupView);
  $d("btn-dup-rescan").addEventListener("click", scanDuplicates);
  $d("btn-dup-reset").addEventListener("click", resetDupDecks);
  $d("dupes-decks").addEventListener("change", (e) => {
    if (e.target.dataset.list) toggleDupDeck(e.target.dataset.list, e.target.value, e.target.checked);
  });
  $d("dup-results").addEventListener("click", (e) => {
    const tab = e.target.closest("[data-tab]");
    if (tab) {
      dups.tab = tab.dataset.tab;
      dups.confirmAll = false;
      renderDups();
      return;
    }
    const button = e.target.closest("[data-action]");
    if (!button) return;
    const action = button.dataset.action;
    if (action === "open") openNoteInAnki(button.dataset.noteId);
    else if (action === "confirm-open" || action === "confirm-close") {
      dups.confirmAll = action === "confirm-open";
      renderDups();
    } else if (action === "suspend-all") {
      button.disabled = true;
      dupAction("suspend", dupTabItems("same").map((i) => i.extra.noteId));
    } else dupAction(action, [Number(button.closest(".dupes-item").dataset.noteId)]);
  });
  window.addEventListener("hashchange", syncDupRoute);
  if (isDupRoute()) syncDupRoute();
}

document.addEventListener("DOMContentLoaded", initDuplicates);
