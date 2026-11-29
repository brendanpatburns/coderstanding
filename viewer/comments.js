// Comments (DESIGN 7d): threads on a tour and its steps, shown in the Tours tab, and on specs,
// rules, words and their lines and on spec branches, shown in the Specs tab. tour_view.js
// leaves a `#tourComments` box in the step panel and calls `CoderComments.update(tv)` after each
// render; this module fills the box (the step's threads, the whole tour's list), adds the "+" to
// the code pane's line gutter and puts open counts on the progress dots, the step list and the
// tours list. For the Specs tab, `CoderComments.specs` draws the bubbles, badges, chips, threads
// and the comment box that spec_page.js / spec_branches.js place (design:
// docs/mockups/spec-comments.html); it loads with the tab, never on a timer. One comment look
// (`commentHtml`) and one edit box (`formHtml`) for both. The pure part (threads, counts, who a
// thread waits for, Markdown) runs under `node --test` too.
"use strict";

(() => {
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** [{root, replies}] in the server's (thread, time) order. */
function threadsOf(list) {
  const out = [], byId = new Map();
  for (const c of list) {
    if (c.id === c.thread) { const t = { root: c, replies: [] }; byId.set(c.id, t); out.push(t); }
    else byId.get(c.thread)?.replies.push(c);
  }
  return out;
}

const isOpen = (t) => !t.root.resolved;

/** {target: open threads} (a thread counts on its first comment's target). */
function openCounts(list) {
  const counts = {};
  for (const t of threadsOf(list)) if (isOpen(t)) counts[t.root.target] = (counts[t.root.target] || 0) + 1;
  return counts;
}

const stepTarget = (tourId, key) => `tour:${tourId}#${key}`;

/** {line: open threads} of one target's line comments (today's line numbers). */
function lineCounts(list, target) {
  const counts = {};
  for (const t of threadsOf(list)) {
    if (isOpen(t) && t.root.target === target && t.root.line) counts[t.root.line] = (counts[t.root.line] || 0) + 1;
  }
  return counts;
}

/** A small, safe Markdown: paragraphs, line breaks, `code`, **bold**, *italic*, [[links]]. */
function mdHtml(text) {
  return esc(text).split(/\n{2,}/).map((para) => `<p>${para
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1<i>$2</i>")
    .replace(/\[\[([^\]\n]+)\]\]/g, (_, t) => `<span class="wl" data-target="${t}" role="link" tabindex="0" title="Select ${t}">${t}</span>`)
    .replace(/\n/g, "<br>")}</p>`).join("");
}

/** {open, forAi, forPerson} of the threads whose kind is one of `kinds` (all when empty). */
function waitCounts(list, kinds = []) {
  const counts = { open: 0, forAi: 0, forPerson: 0 };
  for (const t of threadsOf(list)) {
    if (!isOpen(t) || (kinds.length && !kinds.includes(t.root.kind))) continue;
    counts.open += 1;
    if (t.root.waits === "person") counts.forPerson += 1; else counts.forAi += 1;
  }
  return counts;
}

/** `target` is the item `prefix` or one of its parts (`spec:a` covers `spec:a#l2`, not `spec:ab`);
 *  a kind prefix (`rule:`) covers every item of that kind. */
const under = (target, prefix) => (prefix.endsWith(":") ? target.startsWith(prefix) : target === prefix || target.startsWith(`${prefix}#`));

/** The list after a write: the item's comments (the write's answer) replace what was there. */
function mergeItem(list, prefix, fresh) {
  return [...list.filter((c) => !under(c.target, prefix)), ...fresh];
}

const pure = { threadsOf, openCounts, stepTarget, lineCounts, mdHtml, waitCounts, under, mergeItem };
if (typeof module !== "undefined") { module.exports = pure; return; }

// ---------- the page part ----------

const cs = {
  tourId: null,     // whose comments `list` holds
  list: [],         // GET /api/comments?target=tour:<id>
  me: "",           // the name the helper writes under: own comments can be edited and deleted
  view: null,       // tour_view's state (tour, cur, list)
  all: false,       // the whole tour's threads shown
  line: null,       // the new comment is about this code line
  reply: null,      // thread id with an open reply box
  edit: null,       // comment id being edited
  drafts: {},       // unsent texts, kept across re-renders
  bound: false,
  place: (c) => commentPlace(c),
  when: (c) => when(c),
};

const tour = () => (cs.view?.tour && !cs.view.tour.isNew ? cs.view.tour : null);
const curStep = () => tour()?.steps?.[cs.view.cur] || null;
const curTarget = () => (curStep() ? stepTarget(tour().id, curStep().key) : null);
const send = (path, method, body) => api(path, body === undefined ? { method }
  : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

async function load(id) {
  cs.tourId = id;
  cs.list = [];
  try {
    const got = await api(`/api/comments?target=${encodeURIComponent(`tour:${id}`)}`);
    if (cs.tourId !== id) return;
    cs.list = got.comments;
    cs.me = got.me;
  } catch (error) {
    note(`Could not load comments: ${error.message}`);
  }
  draw();
}

/** tour_view.js calls this after every render. */
function update(view) {
  cs.view = view;
  if (!cs.bound) bind();
  const id = tour()?.id || null;
  if (id !== cs.tourId) {
    Object.assign(cs, { line: null, reply: null, edit: null, all: false });
    if (id) load(id); else { cs.tourId = null; cs.list = []; }
  }
  draw();
}

function draw() {
  drawPanel();
  drawGutter();
  drawBadges();
  revealPending();
}

/** `?comment=<id>` (a comment ref): show that comment once the panel has drawn it. */
function reveal(id) {
  cs.reveal = id;
  revealPending();
}

function revealPending() {
  const el = cs.reveal && document.querySelector(`.cmt[data-cid="${CSS.escape(cs.reveal)}"]`);
  if (!el) return;
  el.closest("details")?.setAttribute("open", "");  // a resolved thread
  el.classList.add("ref-hit");
  el.scrollIntoView({ block: "nearest" });
  cs.reveal = null;
}

// ---------- rendering ----------

function when(c) {
  const d = new Date(c.created);
  const text = Number.isNaN(+d) ? c.created : d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  return `${esc(text)}${c.edited ? " · edited" : ""}`;
}

/** Where a comment sits, for its ref's hint: `tour <id> step <N>` (or just the tour). */
function commentPlace(c) {
  const key = c.target.split("#")[1];
  const i = key ? tour().steps.findIndex((s) => s.key === key) : -1;
  return i < 0 ? `tour ${tour().id}` : `tour ${tour().id} step ${i + 1}`;
}

const WANT_WORDS = { remove: "Remove", change: "Change", merge: "Merge" };

/** One comment (both tabs): author (the Specs tab says just "AI" for an AI), what it wants,
 *  when, Copy, Edit / Delete on your own, the text (and a Change's new words: `extra`). */
function commentHtml(board, c, extra = "") {
  const mine = c.by === board.me && !c.deleted;
  const ref = c.deleted ? "" : CoderRefs.copyButtons(CoderRefs.formatRef(CoderApps.current, CoderRefs.target.comment(c.id), board.place(c)), c.text);
  const who = c.ai && board.aiOnly ? '<span class="who-ai">AI</span>'
    : `<b>${esc(c.by)}</b>${c.ai ? '<span class="chip" title="Written by an AI">AI</span>' : ""}`;
  const want = WANT_WORDS[c.want] ? `<span class="sp-want ${c.want}">${WANT_WORDS[c.want]}</span>` : "";
  const head = `<div class="chead">${who}${want}<span class="muted small">${board.when(c)}</span>${ref}
    ${mine ? `<span class="cact"><button type="button" data-cact="edit" data-cid="${c.id}">Edit</button><button type="button" data-cact="delete" data-cid="${c.id}">Delete</button></span>` : ""}</div>`;
  if (c.deleted) return `<div class="cmt" data-cid="${c.id}"><div class="chead muted small">Deleted comment</div></div>`;
  const cls = `cmt${c.ai ? " ai" : ""}`;
  if (board.edit === c.id) {
    return `<div class="${cls}" data-cid="${c.id}">${head}${formHtml(board, `edit:${c.id}`, c.text, "Save", "Edit your comment")}</div>`;
  }
  return `<div class="${cls}" data-cid="${c.id}">${head}<div class="cbody">${mdHtml(c.text)}</div>${extra}</div>`;
}

function whereHtml(root, withStep) {
  const bits = [];
  if (withStep) {
    const key = root.target.split("#")[1];
    const i = key ? tour().steps.findIndex((s) => s.key === key) : -1;
    bits.push(!key ? '<span class="muted small">Whole tour</span>'
      : i < 0 ? '<span class="chip stale" title="This step was deleted; the comment is kept">Lost step</span>'
        : `<button class="go-step" type="button" data-go="${i}" title="Go to step ${i + 1}">Step ${i + 1}: ${esc(tour().steps[i].title)}</button>`);
  }
  if (root.anchor) {
    bits.push(root.line ? `<span class="chip gen" title="${esc(root.path)}:${root.line}">Line ${root.line}</span>`
      : `<span class="chip stale" title="${esc(root.anchor.at)} is no longer in the code">Line gone</span>`);
  }
  if (root.quote) bits.push(`<q class="small">${esc(root.quote)}</q>`);
  return bits.length ? `<div class="cwhere">${bits.join("")}</div>` : "";
}

function threadHtml(t, withStep = false) {
  const { root } = t;
  const body = `${whereHtml(root, withStep)}${commentHtml(cs, root)}${t.replies.map((c) => commentHtml(cs, c)).join("")}
    ${cs.reply === root.id ? formHtml(cs, `reply:${root.id}`, "", "Reply", "Reply…") : `<div class="cfoot">
      <button class="btn small" type="button" data-cact="reply" data-cid="${root.id}">Reply</button>
      <button class="btn small" type="button" data-cact="${isOpen(t) ? "resolve" : "reopen"}" data-cid="${root.id}">${isOpen(t) ? "Resolve" : "Reopen"}</button></div>`}`;
  if (isOpen(t)) return `<div class="cthread" data-thread="${root.id}">${body}</div>`;
  const first = (root.text || "").split("\n")[0].slice(0, 60);
  return `<details class="cthread resolved" data-thread="${root.id}"><summary>Resolved by ${esc(root.resolved.by)} · ${esc(root.by)}: ${esc(first)}</summary>${body}</details>`;
}

function formHtml(board, key, text, label, placeholder) {
  const value = board.drafts[key] ?? text;
  const cancel = key === "new" ? "" : `<button class="btn small" type="button" data-cact="cancel" data-ckey="${key}">Cancel</button>`;
  return `<div class="cform" data-ckey="${key}"><textarea class="note-input" data-cdraft="${key}" rows="3" placeholder="${esc(placeholder)}" aria-label="${esc(placeholder)}">${esc(value)}</textarea>
    <div class="row"><button class="btn small primary" type="button" data-cact="send" data-ckey="${key}">${label}</button>${cancel}<span class="muted small">Markdown and [[links]] work.</span></div></div>`;
}

function drawPanel() {
  const box = document.getElementById("tourComments");
  if (!box || !tour()) return;
  const target = curTarget(), all = threadsOf(cs.list);
  const mine = all.filter((t) => t.root.target === target);
  const open = all.filter(isOpen).length, stepOpen = mine.filter(isOpen).length;
  const toggle = all.length ? `<button class="btn small ${cs.all ? "on" : ""}" type="button" data-cact="all" title="Every comment on this tour">All on this tour (${open} open)</button>` : "";
  const shown = cs.all ? all : mine;
  const list = shown.map((t) => threadHtml(t, cs.all)).join("")
    || `<p class="muted small">${cs.all ? "No comments on this tour yet." : "No comments on this step yet."}</p>`;
  const line = cs.line ? `<div class="row cline"><span class="chip gen">Line ${cs.line}</span><button class="btn small" type="button" data-cact="noline" title="Comment on the whole step">Not on a line</button></div>` : "";
  const focused = document.activeElement?.dataset?.cdraft;
  box.innerHTML = `<div class="sec">Comments${stepOpen ? ` · ${stepOpen} open` : ""}</div>
    <div class="row">${toggle}</div>
    <div class="clist">${list}</div>
    ${line}${formHtml(cs, "new", "", "Comment", cs.line ? `Comment on line ${cs.line}…` : "Comment on this step…")}`;
  if (focused) box.querySelector(`[data-cdraft="${focused}"]`)?.focus();
}

function drawGutter() {
  const src = document.getElementById("codeSrc");
  if (!src || !tour() || !curStep()?.code?.from) return;
  const counts = lineCounts(cs.list, curTarget());
  for (const ln of src.querySelectorAll(".ln")) {
    const no = Number(ln.querySelector(".no")?.textContent);
    if (!no) continue;
    ln.querySelector(".cadd")?.remove();
    ln.querySelector(".cmark")?.remove();
    ln.insertAdjacentHTML("afterbegin", `<button class="cadd" type="button" data-cact="line" data-line="${no}" title="Comment on line ${no}" aria-label="Comment on line ${no}">+</button>`);
    if (counts[no]) ln.insertAdjacentHTML("beforeend", `<span class="cmark" title="${counts[no]} open comment${counts[no] > 1 ? "s" : ""} on this line">${counts[no]}</span>`);
    ln.classList.toggle("has-c", Boolean(counts[no]));
  }
}

const badge = (n, title) => (n ? `<span class="cbadge" title="${n} open comment${n > 1 ? "s" : ""}${title}">${n}</span>` : "");

function drawBadges() {
  const t = tour();
  const counts = t && cs.tourId === t.id ? openCounts(cs.list) : {};
  const ofStep = (i) => (t?.steps[i] ? counts[stepTarget(t.id, t.steps[i].key)] || 0 : 0);
  for (const sel of ["#tourDots [data-go]", "#tourPanel .steplist [data-go]"]) {
    for (const b of document.querySelectorAll(sel)) {
      b.querySelector(".cbadge")?.remove();
      b.insertAdjacentHTML("beforeend", badge(ofStep(Number(b.dataset.go)), ""));
    }
  }
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const row = cs.view?.list?.find((r) => r.id === t?.id);
  if (row && cs.tourId === t.id) row.comments = total;  // the list follows this tab's writes
  for (const b of document.querySelectorAll("#tourList [data-tour]")) {
    b.querySelector(".cbadge")?.remove();
    const n = cs.view?.list?.find((r) => r.id === b.dataset.tour)?.comments || 0;
    b.querySelector(".m")?.insertAdjacentHTML("beforeend", badge(n, " on this tour"));
  }
  const head = document.querySelector("#tourPanel .tourhead .row");
  if (head && t) {
    head.querySelector(".cbadge")?.remove();
    head.querySelector(".muted")?.insertAdjacentHTML("afterend", badge(total, " on this tour"));
  }
}

// ---------- writes ----------

function note(text) {
  const el = document.getElementById("tourToast");
  if (el) el.textContent = text;
}

async function write(action) {
  try {
    const got = await action();
    cs.list = got.comments;
    cs.me = got.me;
    return true;
  } catch (error) {
    note(`Comment not saved: ${error.message}`);
    return false;
  } finally {
    draw();
  }
}

async function sendForm(key) {
  const text = (cs.drafts[key] ?? "").trim();
  if (!text) return;
  const [kind, id] = key.split(":");
  const ok = await write(() => kind === "new"
    ? send("/api/comments", "POST", { target: curTarget(), text, ...(cs.line ? { line: cs.line } : {}) })
    : kind === "reply" ? send("/api/comments", "POST", { parent: id, text })
      : send(`/api/comments/${id}`, "PATCH", { text }));
  if (!ok) return;
  delete cs.drafts[key];
  if (kind === "new") cs.line = null;
  if (kind === "reply") cs.reply = null;
  if (kind === "edit") cs.edit = null;
  draw();
}

function onClick(event) {
  const el = event.target.closest("[data-cact]");
  if (!el) return;
  const { cact, cid, ckey } = el.dataset;
  const actions = {
    all: () => { cs.all = !cs.all; draw(); },
    line: () => { cs.line = Number(el.dataset.line); draw(); document.querySelector('[data-cdraft="new"]')?.focus(); },
    noline: () => { cs.line = null; draw(); },
    reply: () => { cs.reply = cid; draw(); document.querySelector(`[data-cdraft="reply:${cid}"]`)?.focus(); },
    edit: () => { cs.edit = cid; draw(); },
    cancel: () => { delete cs.drafts[ckey]; if (ckey.startsWith("reply")) cs.reply = null; else cs.edit = null; draw(); },
    send: () => sendForm(ckey),
    resolve: () => write(() => send(`/api/comments/${cid}`, "PATCH", { resolved: true })),
    reopen: () => write(() => send(`/api/comments/${cid}`, "PATCH", { resolved: false })),
    delete: () => { if (confirm("Delete this comment?")) write(() => send(`/api/comments/${cid}`, "DELETE")); },
  };
  actions[cact]?.();
}

function bind() {
  cs.bound = true;
  for (const id of ["tourPanel", "tourCode"]) document.getElementById(id)?.addEventListener("click", onClick);
  document.getElementById("tourPanel")?.addEventListener("input", (event) => {
    const key = event.target.dataset?.cdraft;
    if (key) cs.drafts[key] = event.target.value;
  });
  document.getElementById("tourPanel")?.addEventListener("keydown", (event) => {
    const key = event.target.dataset?.cdraft;
    if (key && event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); sendForm(key); }
  });
}


// ---------- the Specs tab: specs, rules, words, their lines, spec branches ----------

const SPEC_KINDS = ["spec", "rule", "term"];
const KIND_OF = { specs: "spec", rules: "rule", glossary: "term" };
const BUBBLE = `<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 3h11v7.5h-6.5l-3.5 2.8v-2.8h-1z"/></svg>`;
const WANT_HINT = {
  note: "Your note…",
  remove: "Why remove it? (helps the AI fix the code that goes with it)",
  change: "Why? (helps the AI fix the code that goes with it)",
};

const sb = {
  list: [],          // GET /api/comments?state=all&ai=1: every comment of the app
  me: "",
  loaded: false,
  open: new Set(),   // targets with their threads unfolded
  compose: null,     // {target, words, keywords} with the comment box open
  want: "note",      // the box's kind: note | remove | change
  reply: null, edit: null,
  drafts: {},        // unsent texts ("new", "to", "kw", "reply:<id>", "edit:<id>"), kept across redraws
  aiOnly: true,      // the Specs tab says "AI" for an AI's comment
  redraw: () => {},  // the Specs tab's render
  toast: () => {},
  place: (c) => (c.kind === "branch" ? `branch ${c.item}${c.part ? ` ${c.part}` : ""}` : `${c.kind} ${c.item}${c.part ? ` ${c.part}` : ""}`),
  when: (c) => `${esc(CoderApps.ago(c.created))}${c.edited ? " · edited" : ""}`,
};

const specTarget = (folder, card, line = "") => `${KIND_OF[folder] || folder}:${card}${line ? `#${line}` : ""}`;
const threadsAt = (target) => threadsOf(sb.list).filter((t) => t.root.target === target);
const openAt = (target) => threadsAt(target).filter(isOpen);

async function specLoad() {
  try {
    const got = await api("/api/comments?state=all&ai=1");
    sb.list = got.comments;
    sb.me = got.me;
    sb.loaded = true;
  } catch (error) {
    sb.toast(`Could not load comments: ${error.message}`, true);
  }
}

/** Open counts for the summary sentence: {open, forAi, forPerson} of specs, rules and words. */
const specCounts = () => waitCounts(sb.list, SPEC_KINDS);

/** An open thread on this target (or, with `prefix`, on it or one of its parts) waits for you. */
const waitsForMe = (target, prefix = false) => threadsOf(sb.list).some((t) => isOpen(t) && t.root.waits === "person"
  && (prefix ? under(t.root.target, target) : t.root.target === target));

/** {count, waits} of the open threads on a spec or rule and its lines (the outline's count). */
function cardCount(target) {
  const open = threadsOf(sb.list).filter((t) => isOpen(t) && under(t.root.target, target));
  return { count: open.length, waits: open.some((t) => t.root.waits === "person") };
}

/** A card's or branch's open-thread badge (the Branches list), or "" with none open. */
function countBadgeHtml(target) {
  const { count, waits } = cardCount(target);
  return count ? `<span class="sp-cbtn badge${waits ? "" : " you"}" title="${count} open comment thread${count === 1 ? "" : "s"}${waits ? ", one waits for you" : ""}">${BUBBLE} ${count}</span>` : "";
}

/** The bubble beside Approve: "Comment" on hover, or the always-on badge with the count of
 *  comments in open threads (purple while they all wait for the AI). */
function bubbleHtml(target, what = "this line") {
  const open = openAt(target);
  const shown = sb.open.has(target) || sb.compose?.target === target;
  if (!open.length) {
    return `<button class="sp-cbtn add" type="button" data-cact="c-compose" data-target="${esc(target)}" title="Comment on ${what} (C)" aria-label="Comment on ${what}"${shown ? ' aria-expanded="true"' : ""}>${BUBBLE}</button>`;
  }
  const comments = open.reduce((n, t) => n + 1 + t.replies.length, 0);
  const forMe = open.some((t) => t.root.waits === "person");
  const title = `${comments} comment${comments === 1 ? "" : "s"}, ${open.length} thread${open.length === 1 ? "" : "s"} open${forMe ? ", waits for you" : ", the AI hasn't answered yet"}`;
  return `<button class="sp-cbtn badge${forMe ? "" : " you"}" type="button" data-cact="c-toggle" data-target="${esc(target)}" title="${title}" aria-label="${title}" aria-expanded="${shown}">${BUBBLE} ${comments}</button>`;
}

/** The flags a line, spec or word shows for its open threads: "You: remove", then who it waits for. */
function chipsHtml(target) {
  const open = openAt(target);
  if (!open.length) return "";
  const chips = [...new Map(open.map((t) => [`${t.root.by}:${t.root.want}`, t.root])).values()].map((root) =>
    `<span class="sp-want ${esc(root.want)}">${root.by === sb.me ? "You" : esc(root.ai ? "AI" : root.by)}: ${esc(root.want)}</span>`);
  const forMe = open.some((t) => t.root.waits === "person");
  return chips.join("") + (forMe ? `<span class="sp-f wait"><i></i>Waits for you</span>` : `<span class="sp-f forai"><i></i>For the AI</span>`);
}

/** Now / Change to rows of a Change comment, the changed words lit (SpecBranches.wordDiff). */
function toRowsHtml(c, words) {
  if (!c.to) return "";
  const marks = words ? SpecBranches.wordDiff(words, c.to) : { before: "", after: c.to };
  const lit = (text) => SpecBranches.markTags(esc(text), "mark");
  return `<div class="sp-cto">${words ? `<div class="sp-drow before"><span class="lab">Now</span><span>${lit(marks.before)}</span></div>` : ""}
    <div class="sp-drow after"><span class="lab">Change to</span><span>${lit(marks.after)}</span></div></div>`;
}

/** The branch a reply links (opened from the comment): its name, state, edits and code worktree. */
function branchLinkHtml(c) {
  const b = c.branch;
  if (!b) return "";
  const state = SpecBranches.statePill({ shown: b.state }).text;
  const code = b.code?.worktree || b.code?.branch;
  return `<div class="sp-clinks"><a href="#" data-act="br-open" data-branch="${esc(b.id)}"><span class="sp-f br"><i></i></span>Branch: ${esc(b.title)} · ${esc(state)} · ${b.edits} edit${b.edits === 1 ? "" : "s"}</a>
    ${code ? `<span class="sp-code">Code: ${esc(code)}</span>` : ""}</div>`;
}

/** The branch a thread links (its newest reply with a link), or null. */
const linkedBranch = (t) => [...t.replies].reverse().find((c) => c.branch)?.branch || null;
const OPEN_BRANCH = ["draft", "ready", "building"];

/** How a resolved thread folds: "AI merged branch X, as sam asked", "branch X merged by sam" or "by sam". */
function resolvedText(resolved) {
  if (!resolved.branch) return `by ${esc(resolved.by)}`;
  const name = `<b>${esc(resolved.title)}</b>`;
  return resolved.ai ? `AI merged branch ${name}, as ${esc(resolved.asked)} asked` : `branch ${name} merged by ${esc(resolved.by)}`;
}

function specThreadHtml(t, words, showPart = false) {
  const { root } = t;
  const comments = [root, ...t.replies].map((c) => commentHtml(sb, c, (c === root ? toRowsHtml(c, words) : "") + branchLinkHtml(c))).join("");
  const linked = linkedBranch(t);
  const gone = root.lost ? `<div class="cwhere"><span class="chip stale" title="This line was deleted; the comment is kept">${esc(root.part || "Item")} gone</span></div>`
    : showPart && root.part ? `<div class="cwhere"><span class="sp-want">${esc(root.part[0].toUpperCase() + root.part.slice(1))}${root.words ? `: ${esc(root.words)}` : ""}</span></div>` : "";
  if (!isOpen(t)) {
    const count = 1 + t.replies.length;
    return `<details class="sp-done" data-thread="${root.id}"><summary><span class="ok">✓ Resolved</span><span>${resolvedText(root.resolved)} · ${count} comment${count === 1 ? "" : "s"}</span></summary>
      <div class="sp-thread">${gone}${comments}<div class="cfoot"><span class="sp-small">${root.resolved.branch ? "Resolved when the branch merged" : `Resolved by ${esc(root.resolved.by)}`}</span><span class="grow"></span>
      <button class="sp-sbtn" type="button" data-cact="c-reopen" data-cid="${root.id}">Reopen</button></div></div></details>`;
  }
  const open = linked && OPEN_BRANCH.includes(linked.state) ? linked : null;
  const state = root.waits === "person" ? (open ? "Waits for you: merge the branch" : "Waits for you: the AI replied") : "For the AI: it acts on this when you ask it to";
  const note = root.branch_note ? `<div class="cwhere"><span class="sp-small">${esc(root.branch_note)}</span></div>` : "";
  const branchButtons = open ? `<button class="sp-sbtn" type="button" data-act="br-open" data-branch="${esc(open.id)}">Open branch</button>
      <button class="sp-sbtn" type="button" data-act="br-open" data-branch="${esc(open.id)}" title="Opens the branch page: merge it there">Merge myself…</button>
      <button class="sp-sbtn go" type="button" data-cact="c-askmerge" data-cid="${root.id}" title="Posts a Merge comment: the AI merges once the checks pass">Ask AI to merge</button>` : "";
  const key = `reply:${root.id}`;
  return `<div class="sp-thread" data-thread="${root.id}">${gone}${note}${comments}
    <div class="cfoot"><span class="state${root.waits === "person" ? "" : " forai"}${open ? " branch" : ""}">${state}</span><span class="grow"></span>
      ${branchButtons}<button class="sp-sbtn" type="button" data-cact="c-resolve" data-cid="${root.id}">Resolve</button></div>
    <div class="sp-reply"><textarea class="note-input" rows="1" data-cdraft="${key}" placeholder="Reply… (Ctrl+Enter sends)" aria-label="Reply">${esc(sb.drafts[key] ?? "")}</textarea></div></div>`;
}

/** The comment box: Note | Remove | Change to …, the words (a Change), why, Comment / Cancel. */
function composeHtml() {
  const { words, keywords } = sb.compose;
  const want = sb.want;
  const kinds = ["note", "remove", "change"].map((k) => `<button type="button" data-cact="c-want" data-want="${k}" aria-pressed="${want === k}">${k === "change" ? "Change to …" : WANT_WORDS[k] || "Note"}</button>`).join("");
  const [kw, ...rest] = keywords ? words.split(" ") : [""];
  const toText = sb.drafts.to ?? (keywords ? rest.join(" ") : words);
  const pickKw = sb.drafts.kw ?? kw;
  const change = want !== "change" ? "" : `<div class="sp-cto">
      ${words ? `<div class="sp-drow now"><span class="lab">Now</span><span>${keywords ? `<span class="sp-kw">${esc(kw)}</span> ${esc(rest.join(" "))}` : esc(words)}</span></div>` : ""}
      <div class="sp-edrow"><span class="lab">Change to</span>${keywords ? `<select class="select" data-cdraft="kw" aria-label="Keyword">${keywords.map((k) => `<option${k === pickKw ? " selected" : ""}>${k}</option>`).join("")}</select>` : ""}
      <input class="note-input" data-cdraft="to" value="${esc(toText)}" aria-label="New words" autocomplete="off"></div></div>`;
  return `<div class="sp-thread compose"><div class="sp-cform">
    <div class="sp-ckind" role="group" aria-label="What should happen">${kinds}</div>${change}
    <textarea class="note-input" data-cdraft="new" rows="2" aria-label="${want === "note" ? "Your note" : "Why"}" placeholder="${WANT_HINT[want]}">${esc(sb.drafts.new ?? "")}</textarea>
    ${want === "note" ? "" : `<p class="sp-small sp-chint">The AI puts this in a spec branch, with the code that goes with it. ${keywords ? "The line" : "It"} stays as it is until the branch merges.</p>`}
    <div class="sp-row"><span class="sp-small">Ctrl+Enter sends</span><span class="grow"></span>
      <button class="sp-sbtn" type="button" data-cact="c-cancel">Cancel</button><button class="sp-sbtn pri" type="button" data-cact="c-send" data-ckey="new">Comment</button></div></div></div>`;
}

/** What goes under a line, spec header or word: its comment box, unfolded threads, folded
 *  resolved ones (and, `lost`, threads whose line is gone). `words` = today's "KW text" (lines)
 *  or text; `keywords` (lines only) = the keyword picker; `always`: open threads unfolded (a
 *  branch's page); `parts`: also the threads on the item's parts, each labelled. */
function threadsHtml(target, { words = "", keywords = null, lost = [], always = false, parts: withParts = false } = {}) {
  const all = withParts ? threadsOf(sb.list).filter((t) => under(t.root.target, target)) : threadsAt(target);
  const shown = always || sb.open.has(target);
  const parts = [];
  if (sb.compose?.target === target) parts.push(composeHtml());
  if (shown) parts.push(...all.filter(isOpen).map((t) => specThreadHtml(t, words, withParts)));
  parts.push(...lost.flatMap((gone) => threadsAt(gone)).filter(isOpen).map((t) => specThreadHtml(t, "")));
  parts.push(...all.filter((t) => !isOpen(t)).map((t) => specThreadHtml(t, words, withParts)));
  return parts.length ? `<div class="sp-cbox">${parts.join("")}</div>` : "";
}

/** Targets under `prefix` (a card) whose part is gone: shown on the card as "<part> gone". */
const lostUnder = (prefix) => [...new Set(sb.list.filter((c) => c.lost && c.target.startsWith(`${prefix}#`)).map((c) => c.target))];

function startCompose(target, words = "", keywords = null) {
  sb.compose = { target, words, keywords };
  sb.want = "note";
  for (const key of ["new", "to", "kw"]) delete sb.drafts[key];
  sb.redraw();
  document.querySelector('#tabSpecs [data-cdraft="new"]')?.focus();
}

async function specWrite(action, after) {
  try {
    const got = await action();
    const [kind, rest] = got.comment ? got.comment.target.split(":") : [];
    if (got.comment) sb.list = mergeItem(sb.list, `${kind}:${rest.split("#")[0]}`, got.comments);
    else await specLoad();
    sb.me = got.me;
    after?.();
    return true;
  } catch (error) {
    sb.toast(`Comment not saved: ${error.message}`, true);
    return false;
  } finally {
    sb.redraw();
  }
}

function specSend(key) {
  const text = (sb.drafts[key] ?? "").trim();
  if (!text) { sb.toast("Write a few words first", true); return; }
  const [kind, id] = key.split(":");
  if (kind === "new") {
    const { target, keywords } = sb.compose;
    const body = { target, text, want: sb.want };
    if (sb.want === "change") {
      const words = (sb.drafts.to ?? "").trim() || (keywords ? sb.compose.words.split(" ").slice(1).join(" ") : sb.compose.words);
      const kw = sb.drafts.kw ?? sb.compose.words.split(" ")[0];
      body.to = keywords ? `${kw} ${words}` : words;
    }
    return specWrite(() => send("/api/comments", "POST", body), () => {
      for (const k of ["new", "to", "kw"]) delete sb.drafts[k];
      sb.compose = null;
      sb.open.add(target);
    });
  }
  return specWrite(() => (kind === "reply" ? send("/api/comments", "POST", { parent: id, text }) : send(`/api/comments/${id}`, "PATCH", { text })),
    () => { delete sb.drafts[key]; if (kind === "edit") sb.edit = null; });
}

/** Ask AI to merge: a person's `want: merge` comment (a reply in a linked thread, or on the
 *  branch itself); the AI may merge only with one (`branch --merge --asked ID`). */
function askMerge(where) {
  return specWrite(() => send("/api/comments", "POST", { ...where, text: "Merge it when the checks pass.", want: "merge" }),
    () => sb.toast("Asked the AI to merge: it does when you tell it to do the open comments"));
}

/** A click in the Specs tab on a comment control (`data-cact`); true when it was one. */
function specClick(event) {
  const el = event.target.closest("[data-cact]");
  if (!el || !el.closest("#tabSpecs")) return false;
  event.preventDefault();
  const { cact, cid, target } = el.dataset;
  const line = target ? el.closest("[data-words]") : null;
  const actions = {
    "c-toggle": () => { if (sb.open.has(target)) sb.open.delete(target); else sb.open.add(target); sb.redraw(); },
    "c-compose": () => startCompose(target, line?.dataset.words || "", line?.dataset.kw ? JSON.parse(line.dataset.kw) : null),
    "c-want": () => { sb.want = el.dataset.want; sb.redraw(); document.querySelector('#tabSpecs [data-cdraft="new"]')?.focus(); },
    "c-cancel": () => { sb.compose = null; sb.redraw(); },
    "c-send": () => specSend(el.dataset.ckey),
    send: () => specSend(el.dataset.ckey),
    cancel: () => { delete sb.drafts[el.dataset.ckey]; sb.edit = null; sb.redraw(); },
    edit: () => { sb.edit = cid; sb.redraw(); },
    delete: () => specWrite(() => send(`/api/comments/${cid}`, "DELETE")),
    "c-resolve": () => specWrite(() => send(`/api/comments/${cid}`, "PATCH", { resolved: true })),
    "c-reopen": () => specWrite(() => send(`/api/comments/${cid}`, "PATCH", { resolved: false })),
    "c-askmerge": () => askMerge(cid ? { parent: cid } : { target }),
  };
  actions[cact]?.();
  return true;
}

function specInput(event) {
  const key = event.target.dataset?.cdraft;
  if (key && event.target.closest("#tabSpecs")) sb.drafts[key] = event.target.value;
}

/** Ctrl+Enter sends the box or reply the key is in; true when it did. */
function specKey(event) {
  const key = event.target.dataset?.cdraft;
  if (!key || !event.target.closest("#tabSpecs") || event.key !== "Enter" || !(event.ctrlKey || event.metaKey)) return false;
  event.preventDefault();
  specSend(["to", "kw"].includes(key) ? "new" : key);
  return true;
}

/** `?comment=<id>` in the Specs tab: unfold its thread (the tab draws it, then calls `shown`). */
function specReveal(id) {
  const found = sb.list.find((c) => c.id === id);
  if (!found) return false;
  sb.open.add(threadsOf(sb.list).find((t) => t.root.id === found.thread)?.root.target || found.target);
  cs.reveal = id;
  return true;
}

const specs = {
  state: sb, load: specLoad, counts: specCounts, target: specTarget, waitsForMe, cardCount, countBadgeHtml, bubbleHtml,
  chipsHtml, threadsHtml, lostUnder, compose: startCompose, click: specClick, input: specInput, key: specKey,
  reveal: specReveal, revealShown: () => revealPending(),
  init: ({ redraw, toast }) => { sb.redraw = redraw; sb.toast = toast; },
};

window.CoderComments = { ...pure, update, reveal, state: cs, specs };
})();
