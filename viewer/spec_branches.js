// Spec branches in the Specs tab (DESIGN 7h "Spec branches"; design: docs/mockups/spec-changes.html):
// the Branches view (batches, open branches, Make a batch), one branch's page (merge checks, Code
// changes, edits) and the pure parts the reader's diff rows share (word diff, state words, the
// one diff row). The server owns every rule (spec_branches.py): this file draws /api/branches,
// /api/branches/<id> and sends their routes. The page is a person: it may mark Ready and merge.
"use strict";

const SpecBranches = (() => {
const INS = "\u0001", END = "\u0002";
const MARKS = /[\u0001\u0002]/g;
const ARROWS = new Set(["→", "->"]);

// ---------- pure (tested in tests/js/test_spec_branches.mjs) ----------

/** Words of a line, each with the spaces before it; a [[glossary word]] stays one word. */
function tokens(text) {
  return [...String(text).matchAll(/(\s*)(\[\[[^\]]+\]\]\S*|\S+)/g)].map((m) => ({ space: m[1], word: m[2] }));
}

/** Mark the words that differ between two versions of a line: {before, after} with each changed
 *  run wrapped in \u0001…\u0002 (never across an arrow, so trigger and result stay apart). */
function wordDiff(before, after) {
  const a = tokens(before), b = tokens(after);
  const table = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      table[i][j] = a[i].word === b[j].word ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
    }
  }
  const keepA = new Array(a.length).fill(false), keepB = new Array(b.length).fill(false);
  for (let i = 0, j = 0; i < a.length && j < b.length;) {
    if (a[i].word === b[j].word) { keepA[i++] = keepB[j++] = true; }
    else if (table[i + 1][j] >= table[i][j + 1]) i++;
    else j++;
  }
  return { before: marked(a, keepA), after: marked(b, keepB) };
}

function marked(words, kept) {
  let text = "", open = false;
  words.forEach((token, index) => {
    const changed = !kept[index] && !ARROWS.has(token.word);
    if (open && !changed) { text += END; open = false; }
    text += token.space;
    if (changed && !open) { text += INS; open = true; }
    text += token.word;
  });
  return open ? text + END : text;
}

/** A marked text's runs as HTML tags (`ins` or `del`), after the text went through rich(). */
const markTags = (html, tag) => html.replaceAll(INS, `<${tag}>`).replaceAll(END, `</${tag}>`);
const plainWord = (word) => word.replace(MARKS, "");

const STATE_WORDS = { draft: "Draft", ready: "Ready", building: "Building", built: "Built", merged: "Merged", closed: "Closed" };

/** The state pill of a branch: {text, cls}; a clash shows on top of the state. */
function statePill(branch, long = false) {
  const word = STATE_WORDS[branch.shown] || branch.shown;
  if (branch.clashes?.length) return { text: `${word} · clash`, cls: "conflict" };
  if (long && branch.shown === "built") return { text: "Built · ready to merge", cls: "built" };
  return { text: word, cls: branch.shown };
}

const plural = (count, word, many = `${word}s`) => `${count} ${count === 1 ? word : many}`;

/** "5 edits in 2 specs + 1 word" or, in one place, "1 removed, 1 added in Speed and safety". */
function editsText(branch) {
  const c = branch.counts;
  const words = c.new && branch.cards.includes("Glossary") ? 1 : 0;
  const places = branch.cards.filter((t) => t !== "Glossary");
  if (branch.cards.length === 1) {
    const parts = [c.changed && `${c.changed} changed`, c.removed && `${c.removed} removed`, c.added && `${c.added} added`,
      c.build && `${c.build} to build`, c.new && `${c.new} new`, c.gone && `${c.gone} removed whole`].filter(Boolean);
    return `${parts.join(", ") || "no edits"} in ${branch.cards[0]}`;
  }
  if (!branch.edits) return "no edits yet";
  return `${plural(branch.edits, "edit")} in ${plural(places.length, "spec")}${words ? ` + ${plural(words, "word")}` : ""}`;
}

/** "just now", "5 minutes ago", "2 days ago" for a "YYYY-MM-DD HH:MM" stamp. */
function ago(stamp, now = new Date()) {
  const at = new Date(String(stamp).replace(" ", "T"));
  if (Number.isNaN(at.getTime())) return stamp || "";
  const minutes = Math.round((now - at) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return plural(minutes, "minute") + " ago";
  if (minutes < 60 * 24) return plural(Math.round(minutes / 60), "hour") + " ago";
  return plural(Math.round(minutes / 1440), "day") + " ago";
}

/** A line's quiet branch flags on main (or other branches' on a branch view): [{text, branch?, clash?}]. */
function branchFlags(line, onBranch = false) {
  const list = onBranch ? line.others || [] : line.pending || [];
  if (!list.length) return [];
  const verb = { change: "Changing", remove: "Removing", build: "To build" };
  const flags = list.length === 1 && !onBranch
    ? [{ text: `${verb[list[0].kind] || "Changing"} in`, branch: list[0].branch, title: list[0].title }]
    : [{ text: onBranch ? `Also changing in ${plural(list.length, "other branch", "other branches")}` : `Changing in ${plural(list.length, "branch", "branches")}` }];
  if (line.clash || list.length > 1 || list.some((p) => p.clash)) flags.push({ text: "Branches clash", clash: true });
  return flags;
}

/** Rows of one edit for the branch page: [{diff, kw, text}] (before/after with marked words). */
function editRows(edit) {
  const split = (text) => { const [kw, ...rest] = String(text).split(" "); return { kw, text: rest.join(" ") }; };
  if (edit.kind === "change") {
    const marks = wordDiff(edit.before, edit.after);
    return [{ diff: "before", ...split(marks.before) }, { diff: "after", ...split(marks.after), ai: edit.ai }];
  }
  if (edit.kind === "remove") return [{ diff: "removed", ...split(edit.before) }];
  if (edit.kind === "build") return [{ diff: "build", ...split(edit.before) }];
  if (edit.kind === "add") return [{ diff: "added", ...split(edit.after), ai: edit.ai }];
  if (edit.kind === "change-card") {
    const kw = edit.folder === "glossary" ? "WORD" : edit.folder === "rules" ? "RULE" : "SPEC";
    const marks = wordDiff(edit.before, edit.title);
    return [{ diff: "before", kw, text: marks.before, note: edit.before_text }, { diff: "after", kw, text: marks.after, note: edit.text, ai: edit.ai }];
  }
  if (edit.kind === "new-card") return [{ diff: "added", kw: edit.folder === "glossary" ? "WORD" : edit.folder === "rules" ? "RULE" : "SPEC", text: edit.title, note: edit.text }];
  return [{ diff: "removed", kw: edit.folder === "glossary" ? "WORD" : edit.folder === "rules" ? "RULE" : "SPEC", text: edit.title }];
}

const DIFF_LABEL = { before: "Before", after: "After", removed: "Removed", added: "Added" };

/** One diff row (reader and branch page): − / + mark, keyword, label, text with lit words. */
function diffRowHtml(row, rich, { label = true, acts = "", flags = "", data = "" } = {}) {
  const del = row.diff === "before" || row.diff === "removed";
  const text = markTags(rich(row.text), del ? "del" : "ins");
  const tag = label && DIFF_LABEL[row.diff] ? `<span class="sp-dl">${DIFF_LABEL[row.diff]}</span>` : "";
  return `<li class="sp-line ${del ? "d-del" : "d-add"}" ${data}><span class="sp-mark sp-dmark">${del ? "−" : "+"}</span><span class="sp-kw k-${esc(row.kw)}">${esc(row.kw)}</span>
    <div class="sp-body"><div class="sp-ltext">${tag}${text}${row.note ? `<span class="sp-small">: ${esc(row.note)}</span>` : ""}</div>${flags}</div>
    <span class="sp-acts">${acts}</span></li>`;
}

const BRANCH_ICON = `<svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" d="M5 2.5v11M5 10.5c0-3 6-2 6-5.5"/><circle cx="5" cy="2.8" r="1.6" fill="currentColor"/><circle cx="5" cy="13.2" r="1.6" fill="currentColor"/><circle cx="11" cy="4.2" r="1.6" fill="currentColor"/></svg>`;
const DOWN = `<svg width="12" height="12" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;
const CHEV = `<svg class="sp-chev" width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;

// ---------- the Branches view and one branch's page ----------

const st = {
  list: null,        // GET /api/branches
  branch: null,      // GET /api/branches/<id> of the open branch page
  picked: new Set(), // Ready branches ticked for a batch
  adding: false,     // the New branch form is open
  diff: null,        // {for: branch id, answer | error} of /api/diff
};
let ctx = null;      // the Specs tab's helpers: {send, write, toast, rich, setView, view, render}
const enc = encodeURIComponent;
const pill = (branch, long) => { const p = statePill(branch, long); return `<span class="sp-st ${p.cls}">${esc(p.text)}</span>`; };
const codeText = (code) => code?.worktree ? `worktree ${code.worktree}` : code?.branch ? `branch ${code.branch}` : "";

async function loadList() {
  st.list = await api("/api/branches");
  return st.list;
}

async function loadBranch(id) {
  st.branch = await api(`/api/branches/${enc(id)}`);
  return st.branch;
}

function listHtml() {
  const data = st.list;
  const open = data.branches.filter((b) => b.open);
  const done = data.branches.filter((b) => !b.open);
  const ready = open.filter((b) => b.shown === "built" && !b.clashes.length).length;
  const clashing = open.filter((b) => b.clashes.length).length;
  const sum = `${open.length} open.` + (ready ? ` ${ready} ${ready === 1 ? "is" : "are"} ready to merge.` : "") + (clashing ? ` ${clashing} clash on the same line.` : "");
  const batches = data.batches.map((batch) => {
    const members = batch.branches.map((id) => data.branches.find((b) => b.id === id)).filter(Boolean);
    const state = members.some((b) => b.open && b.shown !== "built") ? (members.some((b) => b.state === "building") ? "building" : "ready")
      : members.every((b) => b.state === "merged") ? "merged" : "built";
    return `<div class="sp-batch"><div class="sp-bh"><b>${esc(batch.title)}</b>${pill({ shown: state })}<span class="sp-small">code: ${batch.code === "one" ? `<span class="sp-code">worktree ${esc(batch.worktree)}</span>`
      : batch.code === "each" ? "one worktree per branch" : "none yet"}</span><span class="grow"></span>
      <button class="sp-link" type="button" data-act="br-brief" data-batch="${esc(batch.id)}">Copy brief for AI</button></div>
      <ol>${members.map((b) => `<li><a href="#" data-act="br-open" data-branch="${esc(b.id)}">${esc(b.title)}</a> ${pill(b)}</li>`).join("")}</ol></div>`;
  }).join("");
  const row = (b) => {
    const pickable = b.state === "ready" && !b.batch;
    const meta = [editsText(b), b.batch_title, b.code && Object.keys(b.code).length ? `code: ${codeText(b.code)}` : (b.open && !b.batch ? "no code yet" : ""),
      b.clashes.length ? `clashes with “${b.clashes[0].title}”` : b.shown === "built" ? "all checks pass" : "",
      b.ai_edits ? `${b.ai_edits} AI draft${b.ai_edits === 1 ? "" : "s"}` : ""].filter(Boolean);
    return `<div class="sp-brow">${pickable ? `<input type="checkbox" data-act="br-pick" data-branch="${esc(b.id)}" aria-label="Pick ${esc(b.title)}"${st.picked.has(b.id) ? " checked" : ""}>`
      : `<span class="sp-bico">${BRANCH_ICON}</span>`}
      <div><div class="sp-bnm"><a href="#" data-act="br-open" data-branch="${esc(b.id)}">${esc(b.title)}</a>${window.CoderComments.specs.countBadgeHtml(`branch:${b.id}`)}</div>
      <div class="sp-bmeta">${meta.map((m) => `<span>${esc(m)}</span>`).join("")}</div></div>${pill(b, true)}</div>`;
  };
  const merged = done.filter((b) => b.state === "merged").length;
  const picked = [...st.picked].filter((id) => open.some((b) => b.id === id && b.state === "ready" && !b.batch));
  return `<div class="sp-vhead"><h1>Branches</h1><span class="grow"></span><button class="sp-btn br" type="button" data-act="br-new">+ New branch</button></div>
    <p class="sp-bsum">${data.branches.length ? sum : "No branches yet. A branch holds spec edits that are not true yet: start one here, or from a line's “…” menu."}</p>
    ${st.adding ? newBranchHtml("br-create") : ""}
    ${batches ? `<h2 class="sp-sec">Batches</h2>${batches}` : ""}
    ${open.length ? `<h2 class="sp-sec">Open branches</h2><div class="sp-blist">${open.map(row).join("")}</div>` : ""}
    ${done.length ? `<details class="sp-bdone"><summary>${CHEV}Merged (${merged}) · Closed (${done.length - merged})</summary><div class="sp-blist">${done.map(row).join("")}</div></details>` : ""}
    ${picked.length ? `<div class="sp-pickbar"><span class="grow">${picked.length} picked</span><button class="sp-btn ghost" type="button" data-act="br-clear">Clear</button>
      <button class="sp-btn br" type="button" data-act="br-batch">Make a batch</button></div>` : ""}`;
}

function newBranchHtml(form) {
  return `<form class="sp-form sp-newcard" data-form="${form}"><h3>New branch</h3>
    <input class="note-input" id="spBrTitle" placeholder="What it changes, e.g. Remember the preview mode" autocomplete="off" required aria-label="Branch name">
    <input class="note-input" id="spBrWhy" placeholder="Why (one sentence)" autocomplete="off" aria-label="Why">
    <div class="sp-row"><button class="sp-btn br" type="submit">Start branch</button><button class="sp-btn" type="button" data-act="br-cancel">Cancel</button></div></form>`;
}

function checksHtml(branch) {
  const blocked = branch.checks.some((c) => c.blocking && !c.ok);
  const rows = branch.checks.map((c) => `<li><span class="sp-ck ${c.ok ? "y" : "n"}">${c.ok ? "✓" : ""}</span><span>${c.person ? `<b>${esc(c.text)}</b>` : esc(c.text)}</span></li>`).join("");
  const clashes = branch.clashes.map((c) => `<li class="sp-small">${esc(c.why)}${c.with === "main" ? ` <button class="sp-link" type="button" data-act="br-rebase" data-edit="${esc(c.edit)}">Use main's words as the base</button>` : ""}</li>`).join("");
  return `<div class="sp-box sp-mergebox"><h3>Ready to merge?</h3><ul class="sp-checks">${rows}</ul>
    ${clashes ? `<ul class="sp-clashes">${clashes}</ul>` : ""}
    <div class="sp-mrow2">${branch.state === "draft" ? `<button class="sp-btn" type="button" data-act="br-state" data-state="ready" ${branch.edits ? "" : "disabled"}>Mark ready</button>` : ""}
      <button class="sp-btn pri" type="button" data-act="br-merge"${blocked ? ` disabled title="${esc(branch.checks.find((c) => c.blocking && !c.ok).text)}"` : ""}>Approve and merge</button>
      <button class="sp-btn" type="button" data-cact="c-askmerge" data-target="branch:${esc(branch.id)}" title="Posts a Merge comment: the AI merges once the checks pass">Ask AI to merge</button>
      <button class="sp-btn" type="button" data-act="br-state" data-state="close">Close without merging</button>
      <span class="sp-small">Merging makes these the approved specs. The old wording stays in history.</span></div></div>`;
}

/** The Code changes box: /api/diff's summary and lists when it answers, else a quiet note. */
function codeHtml(branch) {
  const linked = branch.code && (branch.code.branch || /[\\/]/.test(branch.code.worktree || ""));
  const diff = st.diff?.for === branch.id ? st.diff : null;
  if (!linked || !diff?.answer) {
    const why = !branch.code || !Object.keys(branch.code).length ? "No code linked yet." : !linked ? `Code: ${codeText(branch.code)} (not checked out yet).` : "";
    return `<div class="sp-box sp-code-box"><div class="sp-csum">${CHEV}<b>Code changes</b><span class="sp-small">${diff?.error || !linked ? "not available yet" : "reading…"}</span></div>
      ${why ? `<p class="sp-small">${esc(why)}</p>` : ""}</div>`;
  }
  const answer = diff.answer;
  const list = (title, rows) => `<div><h4>${title}</h4><ul>${rows.join("") || `<li class="sp-small">none</li>`}</ul></div>`;
  const item = (sign, text) => `<li><span class="sp-sg ${sign === "+" ? "a" : sign === "−" ? "d" : "c"}">${sign}</span><span class="sp-code">${esc(text)}</span></li>`;
  const classes = [...answer.classes.added.map((c) => item("+", c.name)), ...answer.classes.changed.map((c) => item("~", c.name)), ...answer.classes.removed.map((c) => item("−", c.name))];
  const links = [...answer.links.added.map((l) => item("+", `${l.from_name} → ${l.to_name}`)), ...answer.links.removed.map((l) => item("−", `${l.from_name} → ${l.to_name}`))];
  const lines = answer.spec_lines.map((l) => item("~", `${l.title}: ${l.text}`));
  const tests = [...answer.tests.added.map((t) => item("+", t.id)), ...answer.tests.removed.map((t) => item("−", t.id))];
  return `<details class="sp-box sp-code-box"><summary class="sp-csum">${CHEV}<b>Code changes</b><span class="sp-cnums">${esc(answer.summary_text)}</span></summary>
    <div class="sp-cgrid">${list("Classes and modules", classes)}${list("Links", links)}${list("Spec lines whose code changed", lines)}${list("Tests", tests)}</div></details>`;
}

/** Ask /api/diff once per opened branch page (a button-like fetch, never a timer). */
async function fetchDiff(branch) {
  const code = branch.code || {};
  if (!(code.branch || /[\\/]/.test(code.worktree || "")) || st.diff?.for === branch.id) return;
  st.diff = { for: branch.id };
  const query = code.branch ? `branch=${enc(code.branch)}` : `repo=${enc(code.worktree)}`;
  try { st.diff.answer = await api(`/api/diff?${query}`); }
  catch (error) { st.diff.error = error.message; }
  if (ctx.view() === `branch:${branch.id}`) ctx.render();
}

function editsHtml(branch) {
  const groups = new Map();
  for (const edit of branch.edit_list) {
    const title = edit.folder === "glossary" ? "Glossary" : edit.card_title;
    if (!groups.has(title)) groups.set(title, []);
    groups.get(title).push(edit);
  }
  const counts = (edits) => {
    const n = (kind) => edits.filter((e) => e.kind === kind).length;
    return [n("change") && `${n("change")} changed`, n("remove") && `${n("remove")} removed`, n("add") && `${n("add")} added`,
      n("build") && `${n("build")} to build`, n("new-card") && (edits[0].folder === "glossary" ? plural(n("new-card"), "new word") : `${n("new-card")} new`),
      n("remove-card") && `${n("remove-card")} removed whole`, n("change-card") && "title and why changed"].filter(Boolean).join(", ");
  };
  const acts = (edit) => `${edit.ai ? `<button class="sp-approve" type="button" data-act="br-edit-approve" data-edit="${esc(edit.id)}">Approve</button>` : ""}
    <button class="sp-dots" type="button" data-menu="edit" data-branch="${esc(branch.id)}" data-edit="${esc(edit.id)}" aria-label="Edit menu" aria-haspopup="menu">⋯</button>`;
  const rows = (edit) => editRows(edit).map((row, index) => row.diff === "build"
    ? `<li class="sp-line d-build"><span class="sp-mark sp-dmark">·</span><span class="sp-kw k-${esc(row.kw)}">${esc(row.kw)}</span><div class="sp-body"><div class="sp-ltext"><span class="sp-tobuild">to build</span>${ctx.rich(row.text)}</div></div><span class="sp-acts">${branch.open ? acts(edit) : ""}</span></li>`
    : diffRowHtml(row, ctx.rich, { label: false, acts: branch.open && index === editRows(edit).length - 1 ? acts(edit) : "",
      flags: row.ai ? `<div class="sp-flagrow"><span class="sp-f idea"><i></i>AI draft: merging approves it</span></div>` : "" })).join("");
  return `<div class="sp-box"><h3>Edits <span class="sp-small">${branch.edits}${groups.size ? `, in ${[...groups.keys()].join(", ")}` : ""}</span></h3>
    ${branch.edit_list.length ? [...groups].map(([title, edits]) => `<div class="sp-espec"><h4>${esc(title)} <span class="sp-small">${counts(edits)}</span></h4>
      <ul class="sp-lines">${edits.map(rows).join("")}</ul></div>`).join("")
      : `<p class="sp-small">No edits yet. Open a spec and use a line's “…” menu, or “+ Add a line to this branch”.</p>`}</div>`;
}

/** The branch's comment threads (on it and on its edits, comments.js) and its comment box. */
function commentsHtml(branch) {
  const comments = window.CoderComments.specs, target = `branch:${branch.id}`;
  const { count } = comments.cardCount(target);
  return `<div class="sp-box"><h3>Comments <span class="sp-small">${count ? `${count} open` : ""}</span><span class="grow"></span>
    <button class="sp-sbtn" type="button" data-cact="c-compose" data-target="${esc(target)}">Comment on this branch</button></h3>
    ${comments.threadsHtml(target, { always: true, parts: true }) || `<p class="sp-small">No comments yet.</p>`}</div>`;
}

function branchHtml(branch) {
  const meta = [`from main, ${ago(branch.created)}`, `by ${branch.by}`, branch.batch_title,
    branch.code && Object.keys(branch.code).length ? `code: <span class="sp-code">${esc(codeText(branch.code))}</span>` : "",
    branch.merged ? `merged ${ago(branch.merged)}${branch.merged_ai ? ` by AI, as ${branch.merged_asked} asked` : branch.merged_by ? ` by ${branch.merged_by}` : ""}` : "", branch.closed ? `closed ${ago(branch.closed)}` : ""].filter(Boolean);
  return `<a class="sp-back" href="#" data-act="sp-tab" data-tab="branches">← Branches</a>
    <div class="sp-vhead"><h1>${esc(branch.title)}</h1>${pill(branch)}<span class="grow"></span>
      <button class="sp-btn" type="button" data-act="view-branch" data-branch="${esc(branch.id)}" ${branch.open ? "" : "disabled"}>View in the specs</button></div>
    ${branch.why ? `<p class="sp-bwhy">${esc(branch.why)}</p>` : ""}
    <div class="sp-bpmeta">${meta.map((m) => `<span>${m.includes("<span") ? m : esc(m)}</span>`).join("")}</div>
    ${branch.open ? checksHtml(branch) : ""}
    ${codeHtml(branch)}
    ${editsHtml(branch)}
    ${commentsHtml(branch)}`;
}

/** Draw the Branches view or one branch's page into #spBranchesView. */
async function render(view) {
  const box = $("spBranchesView");
  try {
    if (view.startsWith("branch:")) {
      const branch = st.branch?.id === view.slice(7) ? st.branch : await loadBranch(view.slice(7));
      box.innerHTML = branchHtml(branch);
      fetchDiff(branch);
    } else {
      if (!st.list) await loadList();
      box.innerHTML = listHtml();
    }
  } catch (error) {
    box.innerHTML = `<p class="sp-bsum">Could not load the branches: ${esc(error.message)}</p>`;
  }
}

// ---------- Make a batch (the shared Specs dialog) ----------

function batchDialogHtml(ids) {
  const branches = ids.map((id) => st.list.branches.find((b) => b.id === id));
  const name = `Batch ${st.list.batches.length + 1}`;
  return `<form data-form="br-batch"><header><h2 id="spDialogTitle">Make a batch</h2><button class="sp-dots" type="button" data-close aria-label="Close">✕</button></header>
    <p class="sp-small">A batch is what an agent builds next, in this order.</p>
    <label class="sp-dlabel" for="spBatchName">Name</label><input class="note-input" id="spBatchName" value="${esc(name)}" autocomplete="off" required>
    <label class="sp-dlabel">Branches <span class="sp-small">(drag or use the arrows to set the order)</span></label>
    <ol class="sp-border" id="spBatchOrder">${branches.map((b) => `<li draggable="true" data-branch="${esc(b.id)}"><span class="sp-grip">⋮⋮</span><span class="grow">${esc(b.title)}</span>${pill(b)}
      <button class="sp-dots sm" type="button" data-act="br-up" aria-label="Move up">↑</button></li>`).join("")}</ol>
    <label class="sp-dlabel">Code</label>
    <div class="sp-radio"><label><input type="radio" name="spBatchCode" value="one" checked>One new worktree for the batch <span class="sp-code">${esc(name.toLowerCase().replace(/\s+/g, "-"))}</span></label>
      <label><input type="radio" name="spBatchCode" value="each">One worktree per branch</label>
      <label><input type="radio" name="spBatchCode" value="none">No code yet (just group them)</label></div>
    <div class="sp-mrow"><button class="sp-btn" type="button" data-close>Cancel</button>
      <button class="sp-btn" type="button" data-act="br-batch-brief" title="Make the batch and copy its brief for an AI">Copy brief for AI</button>
      <button class="sp-btn br" type="submit">Make batch</button></div></form>`;
}

/** The calm "this isn't complete" question before a merge (the shared Specs dialog). */
function mergeDialogHtml(branch) {
  return `<form data-form="br-merge-ask"><header><h2 id="spDialogTitle">Merge before it is complete?</h2><button class="sp-dots" type="button" data-close aria-label="Close">✕</button></header>
    <p class="sp-small">Some things are not done yet:</p>
    <ul class="sp-checks" id="spMergeWarnings">${branch.warnings.map((text) => `<li><span class="sp-ck n"></span><span>${esc(text)}</span></li>`).join("")}</ul>
    <div class="sp-mrow"><button class="sp-btn" type="button" data-close>Cancel</button>
      <button class="sp-btn br" type="button" data-act="br-merge-anyway" data-branch="${esc(branch.id)}">Merge anyway</button></div></form>`;
}

function batchOrder() {
  return [...$("spBatchOrder").querySelectorAll("li")].map((li) => li.dataset.branch);
}

let dragged = null;
function bindDialogDrag(dialog) {
  dialog.addEventListener("dragstart", (event) => { dragged = event.target.closest("li[data-branch]"); });
  dialog.addEventListener("dragover", (event) => {
    const over = event.target.closest("li[data-branch]");
    if (!dragged || !over || over === dragged) return;
    event.preventDefault();
    const after = event.clientY > over.getBoundingClientRect().top + over.offsetHeight / 2;
    over.parentNode.insertBefore(dragged, after ? over.nextSibling : over);
  });
  dialog.addEventListener("dragend", () => { dragged = null; });
}

async function copyBrief(batchId) {
  try {
    const text = await (await CoderApps.requestBlob(`/api/batches/${enc(batchId)}.txt`)).text();
    await navigator.clipboard.writeText(text);
    ctx.toast("Copied the batch brief for an AI");
  } catch (error) {
    ctx.toast(`Could not copy: ${error.message}`, true);
  }
}

async function makeBatch(copy) {
  const name = $("spBatchName").value.trim();
  if (!name) return;
  const code = $("spDialog").querySelector("input[name=spBatchCode]:checked").value;
  const before = new Set(st.list.batches.map((b) => b.id));
  const answer = await ctx.write(ctx.send("/api/batches", "POST", { title: name, branches: batchOrder(), code }), `Made ${name}`, true);
  if (!answer) return;
  $("spDialog").close();
  st.list = answer;
  st.picked.clear();
  const made = answer.batches.find((b) => !before.has(b.id));
  if (copy && made) await copyBrief(made.id);
  ctx.render();
}

// ---------- actions (the Specs tab's click and submit handlers pass the branch ones here) ----------

/** Refresh after a branch write: the list, the open branch, and the reader's data. */
async function changed(answer) {
  st.list = null;
  if (answer?.edit_list) st.branch = answer;
  else st.branch = null;
  await ctx.reload();
}

/** Merge; `confirm` is the person's yes to the open items the dialog listed. */
async function mergeBranch(branchId, confirm) {
  const answer = await ctx.write(ctx.send(`/api/branches/${enc(branchId)}/merge`, "POST", confirm ? { confirm: true } : {}), "Merged: the edits are the approved specs now", true);
  if (answer && ctx.viewing() === branchId) ctx.setViewing(null);
  await changed(answer);
}

async function act(name, el) {
  const branchId = el.dataset.branch || st.branch?.id;
  switch (name) {
    case "br-new": st.adding = true; ctx.render(); $("spBrTitle")?.focus(); return true;
    case "br-cancel": st.adding = false; ctx.render(); return true;
    case "br-open": st.diff = null; ctx.setView(`branch:${branchId}`); return true;
    case "br-pick":
      el.checked ? st.picked.add(branchId) : st.picked.delete(branchId);
      ctx.render();
      return true;
    case "br-clear": st.picked.clear(); ctx.render(); return true;
    case "br-batch": {
      const ids = [...st.picked].filter((id) => st.list.branches.some((b) => b.id === id));
      const dialog = $("spDialog");
      dialog.innerHTML = batchDialogHtml(ids);
      if (!dialog.dataset.dragBound) { bindDialogDrag(dialog); dialog.dataset.dragBound = "1"; }
      dialog.showModal();
      $("spBatchName").focus();
      return true;
    }
    case "br-up": {
      const li = el.closest("li");
      if (li.previousElementSibling) li.parentNode.insertBefore(li, li.previousElementSibling);
      el.focus();
      return true;
    }
    case "br-batch-brief": await makeBatch(true); return true;
    case "br-brief": await copyBrief(el.dataset.batch); return true;
    case "br-state": {
      const verb = el.dataset.state;
      const done = verb === "ready" ? "Marked ready: it can go in a batch" : verb === "close" ? "Closed without merging" : "Back to draft";
      await changed(await ctx.write(ctx.send(`/api/branches/${enc(branchId)}/${verb}`, "POST", {}), done, true));
      return true;
    }
    case "br-merge": {
      const warnings = st.branch?.warnings || [];
      if (!warnings.length) { await mergeBranch(branchId, false); return true; }
      const dialog = $("spDialog");
      dialog.innerHTML = mergeDialogHtml(st.branch);
      dialog.showModal();
      dialog.querySelector("[data-act=br-merge-anyway]").focus();
      return true;
    }
    case "br-merge-anyway": await mergeBranch(branchId, true); return true;
    case "br-rebase":
      await changed(await ctx.write(ctx.send(`/api/branches/${enc(branchId)}/rebase`, "POST", { edit: el.dataset.edit }), "Rebased on main's words", true));
      return true;
    case "br-edit-approve":
      await changed(await ctx.write(ctx.send(`/api/branches/${enc(branchId)}/edits/${enc(el.dataset.edit)}/approve`, "POST", {}), "Approved the AI's edit", true));
      return true;
    case "br-edit-drop":
      await changed(await ctx.write(ctx.send(`/api/branches/${enc(branchId)}/edits/${enc(el.dataset.edit)}`, "DELETE"), "Taken out of the branch", true));
      return true;
  }
  return false;
}

async function submit(name, form) {
  if (name === "br-create" || name === "br-create-view") {
    const title = $("spBrTitle").value.trim();
    if (!title) return true;
    const answer = await ctx.write(ctx.send("/api/branches", "POST", { title, why: $("spBrWhy").value.trim() }), `Started branch ${title}`, true);
    st.adding = false;
    if (answer) {
      await changed(answer);
      if (name === "br-create-view") ctx.setViewing(answer.id);
      else ctx.setView(`branch:${answer.id}`);
    }
    return true;
  }
  if (name === "br-batch") { await makeBatch(false); return true; }
  return false;
}

/** The "…" menu of one edit on a branch: reword (added / after rows), approve, take out. */
function editMenuItems(branchId, editId) {
  const edit = st.branch?.id === branchId ? st.branch.edit_list.find((e) => e.id === editId) : ctx.editOf(editId);
  if (!edit) return [];
  return [
    edit.ai ? { label: "Approve the AI's edit", act: "br-edit-approve", data: { branch: branchId, edit: editId } } : false,
    edit.kind === "add" || edit.kind === "change" ? { label: "Edit words", act: "br-edit-words", data: { branch: branchId, edit: editId }, key: "E" } : false,
    { label: "View the branch", act: "br-open", data: { branch: branchId } },
    null,
    { label: edit.kind === "remove" ? "Keep the line (take this out)" : "Take out of the branch", act: "br-edit-drop", data: { branch: branchId, edit: editId }, danger: true },
  ].filter((item) => item !== false);
}

function init(helpers) { ctx = helpers; }

return {
  init, render, act, submit, editMenuItems, loadList, newBranchHtml, state: st,
  list: () => st.list, invalidate: () => { st.list = null; st.branch = null; },
  rowHtml: diffRowHtml, wordDiff, markTags, plainWord, branchFlags, statePill, BRANCH_ICON, DOWN,
  pure: { wordDiff, markTags, plainWord, statePill, editsText, ago, branchFlags, editRows },
};
})();

if (typeof module !== "undefined") module.exports = SpecBranches.pure;
