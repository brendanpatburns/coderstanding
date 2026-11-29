// Specs tab (DESIGN 7h; design: docs/mockups/specs-readable.html): an outline of the spec tree on
// the left, one branch read at a time on the right. A line shows only its approval mark, keyword,
// text and flags (a warning = dot + word; a question or must-fix = pill); everything else (reality,
// tests, code links, stale code, AI notes, id) sits in the Details modal, and rarely used actions in
// the "…" menus (page, spec, line, word). "Only what needs me" hides approved lines with no flags.
// Pin headers keeps the headers you are inside stacked at the top; the outline marks the spec you
// are reading. Both use IntersectionObservers: no work on scroll frames, no timers.
// The server computes everything (spec_page.py, GET /api/specpage); this file only draws it and
// sends the line routes (/api/specs|rules/<id>/lines/...). Only a person approves here.
// Comment bubbles, badges, chips and threads come from comments.js (`CoderComments.specs`).
"use strict";

const SpecPage = (() => {
const st = {
  data: null,             // last GET /api/specpage answer (every write answers it too)
  filter: "all",          // all | need | crit | warn | unbuilt | stale
  query: "",
  branch: null,           // "specs/<id>" | "@rules" | "@glossary": what the reader shows (null = first spec)
  open: new Set(),        // line keys with their question / rewording opened under the line
  editing: null,          // "line:<key>" | "node:<folder>/<card>" with its edit form open
  adding: null,           // "line:<folder>/<card>" | "sub:<card>" | "new:specs|rules|glossary"
  confirming: false,      // the open menu shows its delete confirm
  here: null,             // node key the reader is scrolled to (scroll-spy)
  folded: new Set(),      // card keys collapsed to their header ("@glossary" = the Glossary card); remembered per app
  foldApp: null,          // the app `folded` was read for
  view: "specs",          // "specs" | "branches" | "branch:<id>": the Specs tab's view (spec_branches.js draws the last two)
  viewing: null,          // the spec branch the reader shows (null = main); remembered per app
  picked: new Set(),      // line keys ticked to build in a branch (while showing "Not built yet")
  started: false,
};
const enc = encodeURIComponent;
const Comments = (typeof window !== "undefined" && window.CoderComments?.specs) || {};  // the Specs tab's comment threads (comments.js)
const commentTarget = (folder, card, line = "") => Comments.target(folder, card, line);
const send = (path, method, body) => api(path, body === undefined ? { method }
  : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const nodeKey = (folder, card) => `${folder}/${card}`;
const lineKey = (line) => `${line.folder}/${line.card}/${line.id}`;
const linePath = (folder, card, line = "", verb = "") =>
  `/api/${folder}/${enc(card)}/lines${line ? `/${enc(line)}` : ""}${verb ? `/${verb}` : ""}`;
const ONE = { specs: "spec", rules: "rule", glossary: "word" };
const PIN_KEY = "coderstanding.specs.pin";
const FOLD_KEY = "coderstanding.specs.folded";
const VIEWING_KEY = "coderstanding.specs.viewing";
const NEW_BRANCH = "__new";
const GLOSSARY_FOLD = "@glossary";
const CHEVRON = `<svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 4.5l3 3 3-3"/></svg>`;
const CHECK = `<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M2 5.2l2 2L8 3"/></svg>`;

// ---------- pure: flags, filters, counts (tested in tests/js/test_spec_page.mjs) ----------

const FLAG_WEIGHT = { idea: 0, warn: 1, ask: 2, crit: 3 };
const FLAG_WORDS = { Stale: "Code changed since you approved" };

/** A line's flags, worst kinds first in the data's order: {kind: crit|ask|warn|idea, text, tip}. */
function flagsOf(line) {
  const flags = line.issues.map((i) => ({ kind: i.sev === "crit" ? "crit" : "warn", text: FLAG_WORDS[i.label] || i.label, tip: i.tip }));
  if (line.open_question) flags.push({ kind: "ask", text: "Question for you", tip: line.ask });
  if (line.suggest.length) flags.push({ kind: "idea", text: "AI has a rewording", tip: line.suggest.join(" / ") });
  if (line.remove) flags.push({ kind: "idea", text: "AI asks to remove this", tip: line.why });
  return flags;
}
/** The AI offers something instead of a plain approval: a rewording or a removal (its own buttons). */
const proposes = (line) => line.suggest.length > 0 || !!line.remove;
const nodeFlags = (node) => node.issues.map((i) => ({ kind: i.sev === "crit" ? "crit" : "warn", text: i.label, tip: i.tip }));

/** 0 none, 1 worth a look, 2 question, 3 must fix: the worst flag in a node and everything under it. */
function worstOf(node) {
  let worst = Math.max(0, ...nodeFlags(node).map((f) => FLAG_WEIGHT[f.kind]));
  for (const line of node.lines) for (const f of flagsOf(line)) worst = Math.max(worst, FLAG_WEIGHT[f.kind]);
  for (const child of node.children || []) worst = Math.max(worst, worstOf(child));
  return worst;
}

const needsMe = (line) => !line.approved || line.needs_you || flagsOf(line).length > 0;

function lineMatches(line, filter, query) {
  if (query) {
    const hay = `${line.kw} ${line.text} ${line.links.join(" ")}`.toLowerCase();
    if (!query.toLowerCase().split(/\s+/).every((w) => hay.includes(w))) return false;
  }
  const has = (sev) => line.issues.some((i) => i.sev === sev);
  switch (filter) {
    case "need": return needsMe(line);
    case "crit": return has("crit");
    case "warn": return has("warn");
    case "unbuilt": return line.reality === "none" || line.reality === "planned";
    case "stale": return line.stale.length > 0 || line.recheck;
    default: return true;
  }
}

function* walkNodes(nodes) {
  for (const node of nodes) { yield node; yield* walkNodes(node.children || []); }
}
const draftsUnder = (node) => [...walkNodes([node])].reduce((n, x) => n + x.lines.filter((l) => !l.approved).length, 0);

/** The one-sentence summary's numbers, over every spec and rule line. */
/** The quiet words a collapsed card shows in place of its draft count: "6 lines · 2 need you · 2 sub-specs". */
function foldSummary(node) {
  const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
  const need = node.lines.filter(needsMe).length;
  const kids = (node.children || []).length;
  return [plural(node.lines.length, "line"), need ? `${need} need you` : "", kids ? plural(kids, "sub-spec") : ""].filter(Boolean).join(" · ");
}

function summaryCounts(data) {
  // main's lines only: a branch view's After / Added rows are not true yet
  const lines = [...walkNodes(data.tree), ...walkNodes(data.rules)].flatMap((n) => n.lines).filter((l) => l.diff !== "after" && l.diff !== "added");
  const approved = lines.filter((l) => l.approved).length;
  return {
    // drafts: main's unapproved lines plus the AI's branch edits (every AI word change is one)
    lines: lines.length, approved, drafts: lines.length - approved + (data.ai_edits || 0),
    questions: lines.filter((l) => l.open_question).length,
    mustFix: lines.filter((l) => l.issues.some((i) => i.sev === "crit")).length,
    removals: lines.filter((l) => l.remove).length + [...walkNodes(data.tree), ...walkNodes(data.rules), ...(data.glossary || [])].filter((n) => n.remove).length,
  };
}

// ---------- loading and writing ----------

async function enter() {
  if (!st.started) { st.started = true; bind(); }
  await load();
}

/** Open a pasted address (`?tab=specs&spcard=<folder>/<id>&spline=l2`, from refs.py): show its card and light the line. */
async function reveal(key, line = "", comment = "") {
  const [folder, card] = (key || "").split("/");
  if (!card || !st.data) return;
  if (comment) Comments.reveal(comment);
  st.view = "specs";
  st.branch = folder === "glossary" ? "@glossary" : folder === "rules" ? "@rules" : key;
  st.folded.delete(key);
  st.query = ""; st.filter = "all";
  render();
  const pick = line ? `.sp-line[data-folder="${folder}"][data-card="${CSS.escape(card)}"][data-line="${CSS.escape(line)}"]`
    : folder === "glossary" ? `[data-card="${CSS.escape(card)}"]` : `[data-key="${CSS.escape(key)}"]`;
  const target = $("tabSpecs").querySelector(pick);
  if (comment) Comments.revealShown();
  else target?.scrollIntoView({ block: "center" });
  target?.classList.add("sp-found");
  setTimeout(() => target?.classList.remove("sp-found"), 2500);
}

async function load() {
  loadFolded();
  loadViewing();
  try {
    const [page] = await Promise.all([
      api(`/api/specpage${st.viewing ? `?branch=${enc(st.viewing)}` : ""}`).catch((error) => {
        if (!st.viewing) throw error;
        setViewing(null, false);  // the branch was merged, closed elsewhere or removed: back to main
        return api("/api/specpage");
      }),
      SpecBranches.list() || SpecBranches.loadList(), Comments.load()]);
    st.data = page;
  }
  catch (error) { $("spView").innerHTML = `<p class="sp-swhy">Could not load the specs: ${esc(error.message)}</p>`; return; }
  render();
}

/** Run a write; a specs-page answer (or {page}) replaces the data, anything else reloads
 *  (`quiet`: only the toast; the caller reloads). */
async function write(promise, done, quiet = false) {
  try {
    const answer = await promise;
    const page = answer?.page || (answer?.tree ? answer : null);
    if (quiet) { /* the caller refreshes */ }
    else if (page) { st.data = page; render(); } else { SpecBranches.invalidate(); await load(); }
    if (done) toast(typeof done === "function" ? done(answer) : done);
    return answer;
  } catch (error) {
    toast(error.message, true);
    return null;
  }
}

let toastTimer = 0;
function toast(text, isError = false) {
  const box = $("spToast");
  box.textContent = text;
  box.classList.toggle("error", isError);
  box.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.remove("show"), isError ? 5000 : 2600);
}

// ---------- finding things in the data ----------

const findNode = (folder, card) => [...walkNodes(st.data.tree), ...walkNodes(st.data.rules)].find((n) => n.folder === folder && n.id === card);
const findTerm = (card) => st.data.glossary.find((t) => t.id === card);
const findLine = (folder, card, line) => findNode(folder, card)?.lines.find((l) => l.id === line) || null;
const readLine = (el) => ({ folder: el.dataset.folder, card: el.dataset.card, line: el.dataset.line });
const filtering = () => st.filter !== "all" || !!st.query;

/** The reader's branch: a spec key, "@rules" or "@glossary"; a lost spec falls back to the first. */
function branch() {
  if (st.branch === "@rules" || st.branch === "@glossary") return st.branch;
  const [folder, card] = (st.branch || "").split("/");
  if (folder && findNode(folder, card)) return st.branch;
  return st.data.tree.length ? nodeKey("specs", st.data.tree[0].id) : "@rules";
}

// ---------- text ----------

const termOf = (word) => st.data.glossary.find((t) => t.title.toLowerCase() === word.toLowerCase()) || null;
const ruleOf = (word) => st.data.rules.find((r) => r.title.toLowerCase() === word.toLowerCase()) || null;

/** A line's text: [[word]] = a glossary word (dotted) or a rule (chip); trigger → result. */
function rich(text) {
  let html = esc(text).replace(/\[\[([^\]]+)\]\]/g, (_, word) => {
    const term = termOf(SpecBranches.plainWord(word));  // a diff row's words carry change marks
    if (term) return `<span class="sp-term" title="${esc(term.text)}">${word}</span>`;
    if (ruleOf(SpecBranches.plainWord(word))) return `<span class="sp-ruleref" title="Rule">${word}</span>`;
    return `<span class="sp-term sp-unknown" title="Not in the glossary or the rules yet">${word}</span>`;
  });
  const arrow = html.match(/→|-&gt;/);
  if (arrow) {
    const at = arrow.index;
    html = `${html.slice(0, at).trim()}<span class="sp-arrow">→</span><span class="sp-res">${html.slice(at + arrow[0].length).trim()}</span>`;
  }
  return html;
}

const REALITY = {
  none: ["", "No code yet", "No code is linked to this line yet"],
  planned: ["warn", "Planned (a stub)", "The linked code is planned or still a stub"],
  built: ["ok", "Built", "The linked code exists; no test uses it"],
  tested: ["ok", "Built and tested", "The linked code exists and a test uses it"],
};

function markHtml(item) {
  if (item.approved || (!item.ai && !item.draft)) return `<span class="sp-mark ok" title="Approved">${CHECK}</span>`;
  if (item.ai) return `<span class="sp-mark ai" title="AI draft: waits for you"></span>`;
  return `<span class="sp-mark draft" title="Your draft: approve it when it is right"></span>`;
}

/** What a comment box opened from this element shows: today's words (and, lines only, keywords). */
const wordsData = (words, keywords = null) => `data-words="${esc(words)}"${keywords ? ` data-kw="${esc(JSON.stringify(keywords))}"` : ""}`;
const lineData = (line) => `data-folder="${esc(line.folder)}" data-card="${esc(line.card)}" data-line="${esc(line.id)}"`;
const nodeData = (folder, card) => `data-folder="${esc(folder)}" data-card="${esc(card)}"`;
const dots = (menu, data, label) => `<button class="sp-dots" type="button" data-menu="${menu}" ${data} aria-label="${label}" aria-haspopup="menu">⋯</button>`;

function flagHtml(flag, line) {
  if (flag.kind === "ask") return `<button class="sp-f ask" type="button" data-act="line-open" ${lineData(line)} title="${esc(flag.tip)}"><i></i>${flag.text}: <u>answer</u></button>`;
  if (flag.kind === "idea") return `<button class="sp-f idea" type="button" data-act="line-open" ${lineData(line)} title="${esc(flag.tip)}"><i></i><u>${flag.text}</u></button>`;
  return `<span class="sp-f ${flag.kind}" title="${esc(flag.tip)}"><i></i>${esc(flag.text)}</span>`;
}

// ---------- a line ----------

function suggestHtml(line) {
  const rows = line.suggest.map((s) => {
    const [kw, ...rest] = s.split(" ");
    return `<div class="sp-now"><span class="sp-kw">${esc(kw)}</span>${rich(rest.join(" "))}</div>`;
  }).join("");
  return `<div class="sp-note idea"><div class="sp-nh">AI suggests ${line.suggest.length > 1 ? "a split" : "a rewording"}</div>
    <div class="sp-was">${rich(line.text)}</div>${rows}
    ${line.why ? `<div class="sp-small">${esc(line.why)}</div>` : ""}
    <div class="sp-row"><button class="sp-btn pri" type="button" data-act="line-approve" ${lineData(line)}
      ${line.open_question ? `disabled title="Answer the question first"` : ""}>Accept change</button>
      <button class="sp-btn" type="button" data-act="line-reject" ${lineData(line)}>Keep mine</button></div></div>`;
}

const removeButtons = (data, acts) => `<div class="sp-row"><button class="sp-btn pri" type="button" data-act="${acts[0]}" ${data}>Remove</button>
      <button class="sp-btn" type="button" data-act="${acts[1]}" ${data}>Keep</button></div>`;

/** The AI's removal request on a line, spec, rule or word: its reason, Remove (approve) and Keep. */
function removeNoteHtml(what, why, data, acts) {
  return `<div class="sp-note idea"><div class="sp-nh">AI asks to remove this ${what}</div>
    ${why ? `<div class="sp-small">${esc(why)}</div>` : ""}
    ${removeButtons(data, acts)}</div>`;
}

function askHtml(line) {
  return `<div class="sp-note ask"><div class="sp-nh">AI asks</div><div>${esc(line.ask)}</div>
    <form class="sp-row" data-form="answer" ${lineData(line)}>
      <input class="note-input" placeholder="Your answer" autocomplete="off" aria-label="Your answer">
      <button class="sp-btn pri" type="submit">Answer</button></form></div>`;
}

function editLineHtml(line) {
  return `<form class="sp-form" data-form="edit-line" ${lineData(line)}>
    <select class="select" id="spEditKw" aria-label="Keyword">${st.data.keywords.map((k) => `<option${k === line.kw ? " selected" : ""}>${k}</option>`).join("")}</select>
    <textarea class="note-input" id="spEditText" rows="2" aria-label="Line text">${esc(line.text)}</textarea>
    <label class="sp-small" for="spEditLinks">Code that does it (A, A&gt;B, A#function; commas between)</label>
    <input class="note-input" id="spEditLinks" value="${esc(line.links.join(", "))}" autocomplete="off">
    <div class="sp-small">Write "trigger → result". [[word]] links a glossary word or a rule. Saving approves it as yours.</div>
    <div class="sp-row"><button class="sp-btn pri" type="submit">Save</button><button class="sp-btn" type="button" data-act="edit-cancel">Cancel</button></div></form>`;
}

// ---------- spec branches in the reader (DESIGN 7h; the rules live in spec_branches.py) ----------

const openBranches = () => (SpecBranches.list()?.branches || []).filter((b) => b.open);
const branchTitle = (id) => openBranches().find((b) => b.id === id)?.title || id;
const onBranch = () => !!st.data?.branch;
const isUnbuilt = (line) => line.reality === "none" || line.reality === "planned";
const canBuild = (line) => line.approved && isUnbuilt(line) && !line.diff;
const picking = () => st.filter === "unbuilt";

/** The quiet teal "Changing in <branch>" flags (and a clash pill) of a line. */
function branchFlagsHtml(line) {
  return SpecBranches.branchFlags(line, onBranch()).map((flag) => flag.clash
    ? `<span class="sp-f crit" title="Two branches change this line, or main changed it since: merge one, then rebase the other"><i></i>${esc(flag.text)}</span>`
    : `<span class="sp-f br"><i></i>${esc(flag.text)}${flag.branch ? ` <button class="sp-link br" type="button" data-act="view-branch" data-branch="${esc(flag.branch)}">${esc(flag.title)}</button>` : ""}</span>`).join("");
}

/** The branch picker of the inline branch forms: open branches + "+ New branch…". */
function branchPickHtml(id) {
  const chosen = st.viewing || st.lastBranch || openBranches()[0]?.id || NEW_BRANCH;
  return `<select class="select sp-bsel" id="${id}" aria-label="Branch" data-act-change="branch-pick">${openBranches().map((b) =>
    `<option value="${esc(b.id)}"${b.id === chosen ? " selected" : ""}>${esc(b.title)}</option>`).join("")}<option value="${NEW_BRANCH}"${chosen === NEW_BRANCH ? " selected" : ""}>+ New branch…</option></select>
    <input class="note-input sp-bnew" id="${id}New" placeholder="New branch name" autocomplete="off" aria-label="New branch name"${chosen === NEW_BRANCH ? "" : " hidden"}>`;
}

const BRANCH_FORM_WORDS = {
  change: ["Change to", "The approved line stays as it is until this branch is merged."],
  remove: ["", "The line goes when this branch is merged; until then it stays."],
  build: ["", "Build this line as it is: link its code and add tests in the branch's code, then merge."],
  add: ["New line", "It becomes an approved line when this branch is merged."],
  "build-node": ["", "Every approved line here (and in its sub-specs) that is not built yet goes in the branch."],
  "remove-node": ["", "The whole card goes when this branch is merged."],
};

/** "Change / Remove / Build / Add in a branch…": the approved words, the new words, a branch picker. */
function branchFormHtml(mode, target) {
  const [label, note] = BRANCH_FORM_WORDS[mode];
  const words = target.line ? `${target.line.kw} ${target.line.text}` : "";
  const data = `data-mode="${mode}" data-folder="${esc(target.folder)}" data-card="${esc(target.card)}"${target.line ? ` data-line="${esc(target.line.id)}"` : ""}`;
  return `<form class="sp-bedit" data-form="br-edit" ${data}>
    ${target.line ? `<label class="sp-small">Now (approved)</label><p class="sp-bwas">${rich(words)}</p>` : target.title ? `<p class="sp-bwas"><b>${esc(target.title)}</b></p>` : ""}
    ${label ? `<label class="sp-small" for="spBrText">${label}</label><textarea class="note-input" id="spBrText" rows="2" placeholder="WHEN trigger → result" required>${mode === "change" ? esc(words) : ""}</textarea>` : ""}
    <div class="sp-row"><span class="sp-small">In branch</span>${branchPickHtml("spBrPick")}<span class="grow"></span>
      <button class="sp-btn" type="button" data-act="edit-cancel">Cancel</button><button class="sp-btn br" type="submit">Add to branch</button></div>
    <p class="sp-small sp-bnote">${note}</p></form>`;
}

/** The before/after pair's marked words, by edit id (a change shows its changed words lit). */
function changeMarks(lines) {
  const marks = {};
  for (const line of lines) {
    if (line.diff !== "before") continue;
    const after = lines.find((l) => l.diff === "after" && l.edit === line.edit);
    if (after) marks[line.edit] = SpecBranches.wordDiff(line.text, after.text);
  }
  return marks;
}

/** A diff row of the branch view: Before / After / Removed / Added (the shared row look). */
function diffLineHtml(line, marks) {
  const pair = marks[line.edit];
  const text = pair ? (line.diff === "before" ? pair.before : pair.after) : line.text;
  if (st.editing === `br-words:${line.edit}`) {
    return `<li class="sp-line d-add">${`<span class="sp-mark sp-dmark">+</span><span class="sp-kw k-${line.kw}">${line.kw}</span>`}<div class="sp-body">
      <form class="sp-form" data-form="br-words" data-edit="${esc(line.edit)}"><textarea class="note-input" id="spBrWords" rows="2" aria-label="Line text">${esc(`${line.kw} ${line.text}`)}</textarea>
      <div class="sp-row"><button class="sp-btn br" type="submit">Save</button><button class="sp-btn" type="button" data-act="edit-cancel">Cancel</button></div></form></div><span class="sp-acts"></span></li>`;
  }
  const flags = [...(line.diff === "after" || line.diff === "added" ? flagsOf(line).filter((f) => f.kind !== "idea") : []),
    ...(line.edit_ai && line.diff !== "before" ? [{ kind: "idea", text: "AI draft: merging approves it", tip: "The AI wrote this edit; approving the merge approves it" }] : [])];
  const flagRow = flags.length || line.clash || line.others?.length
    ? `<div class="sp-flagrow">${flags.map((f) => `<span class="sp-f ${f.kind}" title="${esc(f.tip || "")}"><i></i>${esc(f.text)}</span>`).join("")}${branchFlagsHtml(line)}</div>` : "";
  const acts = line.diff === "before" ? "" : dots("edit", `data-branch="${esc(st.viewing)}" data-edit="${esc(line.edit)}"`, "Edit menu");
  return SpecBranches.rowHtml({ diff: line.diff, kw: line.kw, text }, rich, { acts, flags: flagRow, data: lineData(line) });
}

function lineHtml(line, marks = {}) {
  if (line.diff && line.diff !== "build") return diffLineHtml(line, marks);
  const key = lineKey(line);
  const flags = flagsOf(line);
  const opened = st.open.has(key);
  const branchFlagRow = branchFlagsHtml(line);
  const branchForm = ["change", "remove", "build"].find((mode) => st.editing === `br-${mode}:${key}`);
  const target = commentTarget(line.folder, line.card, line.id);
  const chips = Comments.chipsHtml(target);
  const body = st.editing === `line:${key}` ? editLineHtml(line)
    : `<div class="sp-ltext">${line.diff === "build" ? `<span class="sp-tobuild" title="In this branch: build it as it is">to build</span>` : ""}${rich(line.text)}</div>`
      + (flags.length || branchFlagRow || chips ? `<div class="sp-flagrow">${flags.map((f) => flagHtml(f, line)).join("")}${branchFlagRow}${chips}</div>` : "")
      + (branchForm ? branchFormHtml(branchForm, { folder: line.folder, card: line.card, line }) : "")
      + (opened && line.open_question ? askHtml(line) : "")
      + (opened && line.suggest.length ? suggestHtml(line) : "")
      + (opened && line.remove ? removeNoteHtml("line", line.why, lineData(line), ["line-approve", "line-reject"]) : "");
  const approve = line.approved || proposes(line) ? ""
    : `<button class="sp-approve" type="button" data-act="line-approve" ${lineData(line)}${line.open_question ? ` disabled title="Answer the question first"` : ""}>Approve</button>`;
  const mark = picking() && canBuild(line)
    ? `<input type="checkbox" class="sp-lpick" data-act="line-pick" ${lineData(line)} aria-label="Pick to build"${st.picked.has(key) ? " checked" : ""}>` : markHtml(line);
  return `<li class="sp-line${line.diff === "build" ? " d-build" : ""}" ${lineData(line)} ${wordsData(`${line.kw} ${line.text}`, st.data.keywords)}>${mark}<span class="sp-kw k-${line.kw}">${line.kw}</span>
    <div class="sp-body">${body}</div>
    <span class="sp-acts">${Comments.bubbleHtml(target)}${approve}${dots("line", lineData(line), "Line menu")}</span>
    ${Comments.threadsHtml(target, { words: `${line.kw} ${line.text}`, keywords: st.data.keywords })}</li>`;
}

// ---------- a spec or rule ----------

function editNodeHtml(folder, item) {
  const isTerm = folder === "glossary";
  return `<form class="sp-form" data-form="edit-node" ${nodeData(folder, item.id)}>
    <label class="sp-small" for="spNodeTitle">${isTerm ? "Word" : "Title"}</label>
    <input class="note-input" id="spNodeTitle" value="${esc(item.title)}" autocomplete="off" required>
    <label class="sp-small" for="spNodeText">${isTerm ? "Its one meaning" : "Why it exists (one sentence)"}</label>
    <textarea class="note-input" id="spNodeText" rows="2">${esc(item.text)}</textarea>
    <div class="sp-row"><button class="sp-btn pri" type="submit">Save</button><button class="sp-btn" type="button" data-act="edit-cancel">Cancel</button></div></form>`;
}

function addLineHtml(node) {
  return `<form class="sp-form sp-inline" data-form="add-line" ${nodeData(node.folder, node.id)}>
    <select class="select" aria-label="Keyword">${st.data.keywords.map((k) => `<option>${k}</option>`).join("")}</select>
    <input class="note-input" id="spAdd-${esc(node.folder)}-${esc(node.id)}" placeholder="trigger → result" autocomplete="off" required aria-label="Line text">
    <button class="sp-btn pri" type="submit">Add</button><button class="sp-btn" type="button" data-act="edit-cancel">Cancel</button></form>`;
}

function subSpecHtml(node) {
  return `<form class="sp-form sp-inline" data-form="sub-spec" data-card="${esc(node.id)}">
    <input class="note-input" id="spSubTitle" placeholder="Sub-spec title" autocomplete="off" required aria-label="Sub-spec title">
    <button class="sp-btn pri" type="submit">Add</button><button class="sp-btn" type="button" data-act="edit-cancel">Cancel</button></form>`;
}

/** The hover Approve for a title and why that wait for a person: an AI's new card or title-and-why
 *  edit in this branch (approves the edit), or an old AI draft card on main. */
function titleApproveHtml(item) {
  const edit = item.diff === "added" && item.ai ? item.edit : item.reword?.ai ? item.reword.edit : null;
  const attrs = edit ? `data-act="br-edit-approve" data-branch="${esc(st.viewing)}" data-edit="${esc(edit)}"`
    : item.ai ? (item.folder === "glossary" ? `data-act="term-approve" data-card="${esc(item.id)}"` : `data-act="node-accept" ${nodeData(item.folder, item.id)}`) : "";
  const what = item.folder === "glossary" ? "the word and its meaning" : "the title and why";
  return attrs ? `<button class="sp-approve" type="button" ${attrs} title="Approve ${what}">Approve</button>` : "";
}

/** A branch's title-and-why edit on its card: Before / After rows (title, then the why). */
function rewordHtml(item) {
  if (!item.reword) return "";
  const rows = SpecBranches.pure.editRows({ kind: "change-card", folder: item.folder, ...item.reword });
  return `<ul class="sp-lines sp-reword">${rows.map((row) => SpecBranches.rowHtml(row, rich, {})).join("")}</ul>`;
}

function nodeHtml(node, depth = 0) {
  const key = nodeKey(node.folder, node.id);
  const marks = changeMarks(node.lines);
  const target = commentTarget(node.folder, node.id);
  const lines = node.lines.filter((l) => lineMatches(l, st.filter, st.query)
    || (st.filter === "need" && !st.query && Comments.waitsForMe(commentTarget(l.folder, l.card, l.id))));
  const kids = (node.children || []).map((c) => nodeHtml(c, depth + 1)).filter(Boolean);
  const titleHit = st.query && node.title.toLowerCase().includes(st.query.toLowerCase()) && st.filter === "all";
  const asked = (!!node.remove || Comments.waitsForMe(target)) && st.filter === "need";
  if (filtering() && !lines.length && !kids.length && !titleHit && !asked) return "";
  const drafts = draftsUnder(node);
  const flags = nodeFlags(node);
  const removal = node.remove
    ? `<div class="sp-flagrow sp-nflags"><button class="sp-f idea" type="button" data-act="node-open" ${nodeData(node.folder, node.id)} title="${esc(node.remove)}"><i></i><u>AI asks to remove this ${ONE[node.folder]}</u></button></div>`
      + (st.open.has(key) ? removeNoteHtml(ONE[node.folder], node.remove, nodeData(node.folder, node.id), ["node-remove", "node-keep"]) : "") : "";
  const chips = Comments.chipsHtml(target);
  const head = st.editing === `node:${key}` ? editNodeHtml(node.folder, node)
    : `<p class="sp-swhy">${esc(node.text)}</p>${rewordHtml(node)}${removal}${flags.length || chips ? `<div class="sp-flagrow sp-nflags">${flags.map((f) => flagHtml(f)).join("")}${chips}</div>` : ""}`
      + Comments.threadsHtml(target, { words: node.title, lost: Comments.lostUnder(target) });
  const nodeForm = ["add", "build-node", "remove-node"].find((mode) => st.editing === `br-${mode}:${key}`);
  const working = st.editing === `node:${key}` || st.adding === `line:${key}` || st.adding === `sub:${node.id}` || !!nodeForm;
  const folded = isFolded(key) && !working;
  const edits = node.edits || 0;
  const state = onBranch() && edits ? `<span class="sp-b">${edits} edit${edits > 1 ? "s" : ""}</span>`
    : drafts ? `<span class="ai">${drafts} draft${drafts > 1 ? "s" : ""}</span>` : "all approved";
  const branchTag = node.diff === "added" ? `<span class="sp-st built">New in this branch</span>` : node.diff === "removed" ? `<span class="sp-st conflict">Removed in this branch</span>` : "";
  const addInBranch = depth === 0 && node.diff !== "removed" && !nodeForm && !filtering()
    ? `<button class="sp-addline" type="button" data-act="br-add-line" ${nodeData(node.folder, node.id)}>${onBranch() ? "+ Add a line to this branch" : "+ Add a line in a branch"}</button>` : "";
  return `<section class="sp-spec${folded ? " folded" : ""}${node.diff ? ` d-card-${node.diff}` : ""}" data-key="${esc(key)}" data-fold="${esc(key)}" data-d="${depth}">
    <div class="sp-shead" data-d="${Math.min(depth, 2)}" ${wordsData(node.title)}>${foldTitleHtml(key, `<h2 class="sp-stitle" title="${esc(node.title)}">${esc(node.title)}</h2>`, folded, filtering())}
      ${branchTag}<span class="sp-sstate"><span class="sp-open-state">${state}</span><span class="sp-fold-state">${esc(foldSummary(node))}</span></span>
      <span class="sp-acts">${Comments.bubbleHtml(target, `this ${ONE[node.folder]}`)}${titleApproveHtml(node)}${dots("spec", nodeData(node.folder, node.id), `${ONE[node.folder]} menu`)}</span></div>
    ${head}
    ${lines.length ? `<ul class="sp-lines">${lines.map((line) => lineHtml(line, marks)).join("")}</ul>` : ""}
    ${st.adding === `line:${key}` ? addLineHtml(node) : ""}
    ${nodeForm ? branchFormHtml(nodeForm, { folder: node.folder, card: node.id, title: nodeForm === "add" ? "" : node.title }) : addInBranch}
    ${st.adding === `sub:${node.id}` && node.folder === "specs" ? subSpecHtml(node) : ""}
    ${kids.join("")}
  </section>`;
}

function termHtml(term) {
  const key = nodeKey("glossary", term.id);
  if (st.editing === `node:${key}`) return `<div class="sp-gedit">${editNodeHtml("glossary", term)}</div>`;
  const removal = term.remove ? removeNoteHtml("word", term.remove, nodeData("glossary", term.id), ["node-remove", "node-keep"]) : "";
  const tag = term.diff === "added" ? ` <span class="sp-st built">New in this branch</span>` : term.diff === "removed" ? ` <span class="sp-st conflict">Removed in this branch</span>` : "";
  const target = commentTarget("glossary", term.id);
  const chips = Comments.chipsHtml(target);
  const threads = Comments.threadsHtml(target, { words: term.text });
  return `<dt>${markHtml(term)}<span>${esc(term.title)}${tag}</span></dt><dd ${wordsData(term.text)}><span>${esc(term.text) || `<span class="sp-small">No meaning written yet</span>`}${rewordHtml({ ...term, folder: "glossary" })}${removal}${chips ? `<span class="sp-flagrow">${chips}</span>` : ""}</span>
    <span class="sp-acts">${Comments.bubbleHtml(target, "this word")}${titleApproveHtml({ ...term, folder: "glossary" })}${dots("term", nodeData("glossary", term.id), "Word menu")}</span></dd>${threads ? `<dd class="sp-gthread">${threads}</dd>` : ""}`;
}

function newCardHtml(folder) {
  if (st.adding !== `new:${folder}`) return "";
  const word = ONE[folder];
  return `<form class="sp-form sp-newcard" data-form="new-card" data-folder="${folder}">
    <h3>New ${word}</h3>
    <input class="note-input" id="spNew-${folder}" placeholder="${folder === "glossary" ? "The word" : folder === "rules" ? "Rule name, e.g. Danger asks first" : "What it is, e.g. Timer list"}" autocomplete="off" required aria-label="Title">
    ${folder === "glossary" ? `<input class="note-input" id="spNew-${folder}-text" placeholder="Its one meaning" autocomplete="off" aria-label="Meaning">` : ""}
    <div class="sp-row"><button class="sp-btn pri" type="submit">Add</button><button class="sp-btn" type="button" data-act="edit-cancel">Cancel</button></div></form>`;
}

// ---------- page parts ----------

const DOT = ["", `<span class="sp-f warn dot"><i></i></span>`, `<span class="sp-f ask dot"><i></i></span>`, `<span class="sp-f crit dot"><i></i></span>`];

function outlineItem(node, at) {
  const key = nodeKey(node.folder, node.id);
  const edits = onBranch() ? node.edits || 0 : node.lines.filter((l) => l.pending?.length).length;
  return `<li><a href="#" data-act="pick" data-key="${esc(key)}" class="${key === at ? "sel" : ""}"><span class="t">${esc(node.title)}</span>${edits ? `<span class="sp-bc" title="${onBranch() ? "Edits in this branch" : "Lines with edits waiting in a branch"}">${edits}</span>` : ""}${commentCountHtml(commentTarget(node.folder, node.id))}${DOT[worstOf(node)]}</a>${
    node.children.length ? `<ul>${node.children.map((c) => outlineItem(c, at)).join("")}</ul>` : ""}</li>`;
}

/** The outline's open-comment count of a card (accent when one waits for you). */
function commentCountHtml(target) {
  const { count, waits } = Comments.cardCount(target);
  if (!count) return "";
  return `<span class="sp-ccnt${waits ? " wt" : ""}" title="${count} open comment thread${count === 1 ? "" : "s"}${waits ? ", one waits for you" : ", for the AI"}">${count}</span>`;
}

function renderOutline(at) {
  const d = st.data;
  const newWords = d.glossary.filter((t) => t.diff === "added").length;
  const shared = (key, label, worst) => `<li><a href="#" data-act="pick" data-key="${key}" class="${at === key ? "sel" : ""}"><span class="t">${label}</span>${DOT[worst]}</a></li>`;
  $("spOutline").innerHTML = `<h2>Program</h2>${d.tree.length ? `<ul>${d.tree.map((n) => outlineItem(n, at)).join("")}</ul>` : `<p class="sp-small">No specs yet.</p>`}
    <h2>Shared</h2><ul>${shared("@rules", `Rules (${d.rules.length})`, Math.max(0, ...d.rules.map(worstOf)))
      .replace("</span></a>", `</span>${commentCountHtml("rule:")}</a>`)}${shared("@glossary", `Glossary (${d.glossary.length})`, 0)
      .replace("</span></a>", `</span>${newWords ? `<span class="sp-bc" title="New words in this branch">+${newWords}</span>` : ""}${commentCountHtml("term:")}</a>`)}</ul>`;
  const options = [];
  for (const root of d.tree) {
    (function add(node, depth) {
      const key = nodeKey(node.folder, node.id);
      options.push(`<option value="${esc(key)}"${key === at ? " selected" : ""}>${"  ".repeat(depth)}${depth ? "· " : ""}${esc(node.title)}</option>`);
      node.children.forEach((c) => add(c, depth + 1));
    })(root, 0);
  }
  options.push(`<option value="@rules"${at === "@rules" ? " selected" : ""}>Rules</option><option value="@glossary"${at === "@glossary" ? " selected" : ""}>Glossary</option>`);
  $("spPick").innerHTML = options.join("");
}

const FILTER_WORDS = { need: "what needs me", crit: "must fix", warn: "worth a look", unbuilt: "not built", stale: "code changed" };

function renderView(at) {
  const d = st.data;
  const nothing = (what) => `<p class="sp-swhy sp-empty">${filtering() ? "Nothing here matches." : what}</p>`;
  const showing = st.filter !== "all" && st.filter !== "need"
    ? ` <span class="sp-showing">· Showing only ${FILTER_WORDS[st.filter]} <button type="button" data-act="filter" data-filter="all">Show all</button></span>` : "";
  let crumb, html;
  if (st.query) {
    crumb = "Search: every spec and rule";
    html = [...d.tree, ...d.rules].map((n) => nodeHtml(n)).join("") || nothing("");
  } else if (at === "@glossary") {
    crumb = "Shared · Glossary";
    const terms = d.glossary.filter((t) => st.filter === "all" || (st.filter === "need" && (t.ai || t.remove)));
    const folded = isFolded(GLOSSARY_FOLD);
    html = newCardHtml("glossary") + `<section class="sp-spec${folded ? " folded" : ""}" data-fold="${GLOSSARY_FOLD}" data-d="0"><div class="sp-shead" data-d="0">${foldTitleHtml(GLOSSARY_FOLD, `<h2 class="sp-stitle">Glossary</h2>`, folded, filtering())}
      <span class="sp-sstate"><span class="sp-fold-state">${d.glossary.length} word${d.glossary.length === 1 ? "" : "s"}</span></span></div>
      <p class="sp-swhy">One meaning per word. Lines use them as [[word]]; hover a dotted word to see it.</p>
      ${terms.length ? `<dl class="sp-gloss">${terms.map(termHtml).join("")}</dl>` : nothing("No words yet.")}</section>`;
  } else if (at === "@rules") {
    crumb = "Shared · Rules";
    html = newCardHtml("rules") + `<p class="sp-swhy">Rules are true everywhere in the program. Lines name them as [[Rule name]].</p>`
      + (d.rules.map((n) => nodeHtml(n)).join("") || nothing("No rules yet: things like \"deleting asks first\" that hold on every screen."));
  } else {
    const [folder, card] = at.split("/");
    const node = findNode(folder, card);
    crumb = node.path.slice(0, -1).join(" › ") || "Program";
    html = newCardHtml("specs") + (nodeHtml(node) || nothing(""));
  }
  if (!d.tree.length && at !== "@glossary" && at !== "@rules" && !st.query) html = newCardHtml("specs") + nothing("No specs yet. Add one from the page menu, or ask the AI to draft them from the code (`coderstanding spec ... --line`).");
  $("spCrumb").innerHTML = esc(crumb) + showing;
  $("spView").innerHTML = (st.adding === "branch" ? SpecBranches.newBranchHtml("br-create-view") : "") + html;
}

/** The Viewing bar: main (the approved specs) or the branch the reader shows; where new edits go. */
function renderBranchBar() {
  const bar = $("spBBar");
  const branch = st.data.branch;
  bar.classList.toggle("on", !!branch);
  const pick = `<button class="sp-bpick" type="button" data-menu="viewing" aria-haspopup="menu" aria-label="Viewing: ${esc(branch ? branch.title : "main")}">${SpecBranches.BRANCH_ICON}<span>${esc(branch ? branch.title : "main")}</span>${SpecBranches.DOWN}</button>`;
  if (!branch) {
    const n = st.data.pending_lines || 0;
    bar.innerHTML = `<span class="sp-small">Viewing</span><span class="sp-acts">${pick}</span><span class="sp-small grow">The approved specs: what the program does now.${n ? ` <b class="sp-b">${n} line${n === 1 ? "" : "s"}</b> ${n === 1 ? "has" : "have"} edits waiting in a branch.` : ""}</span>`;
    return;
  }
  const state = SpecBranches.statePill(branch);
  bar.innerHTML = `<span class="sp-small">Viewing</span><span class="sp-acts">${pick}</span><span class="sp-st ${state.cls}">${esc(state.text)}</span>
    <span class="sp-small grow">${branch.edits} edit${branch.edits === 1 ? "" : "s"}. New edits go here.</span>
    <span class="sp-key"><span><i class="a"></i>added</span><span><i class="d"></i>removed</span></span>
    <button class="sp-btn sm" type="button" data-act="br-open" data-branch="${esc(branch.id)}">Open branch</button>`;
}

/** The Specs | Branches switch and its open-branch count. */
function renderTabs() {
  const branches = st.view !== "specs";
  $("spTabSpecs").setAttribute("aria-selected", !branches);
  $("spTabBranches").setAttribute("aria-selected", branches);
  const open = openBranches().length;
  $("spBranchCount").textContent = open ? String(open) : "";
  $("spSpecsView").hidden = branches;
  $("spBranchesView").hidden = !branches;
  $("tabSpecs").querySelector(".sp-top").classList.toggle("sp-on-branches", branches);
}

/** The pick bar while ticking lines to build: how many, a branch, Add to branch. */
function renderPickBar() {
  const bar = $("spPickBar");
  const count = [...st.picked].length;
  bar.hidden = !picking() || !count;
  if (bar.hidden) return;
  bar.innerHTML = `<form class="sp-pickform" data-form="br-pick"><span class="grow">${count} picked to build</span>
    <button class="sp-btn ghost" type="button" data-act="pick-clear">Clear</button>${branchPickHtml("spPickPick")}
    <button class="sp-btn br" type="submit">Add to branch</button></form>`;
}

function renderSummary() {
  const c = summaryCounts(st.data);
  const sep = `<span class="sep">·</span>`;
  $("spSummary").innerHTML = `<b>${c.lines}</b> lines${sep}<b>${c.approved}</b> approved${sep}<b>${c.drafts}</b> draft${c.drafts === 1 ? "" : "s"} wait for you`
    + (c.questions ? `${sep}<b class="ask">${c.questions}</b> question${c.questions === 1 ? "" : "s"}` : "")
    + (c.removals ? `${sep}<b class="ask">${c.removals}</b> removal${c.removals === 1 ? "" : "s"} asked` : "")
    + (c.mustFix ? `${sep}<b class="crit">${c.mustFix}</b> must fix` : "")
    + commentSummaryHtml(sep);
  const need = st.filter === "need";
  $("spNeedNote").innerHTML = needNoteHtml();
  $("spNeedNote").hidden = !$("spNeedNote").innerHTML;
  $("spNeed").classList.toggle("on", need);
  $("spNeed").setAttribute("aria-pressed", need);
  $("spUnbuilt").classList.toggle("on", picking());
  $("spUnbuilt").setAttribute("aria-pressed", picking());
  $("spApp").textContent = window.CoderApps?.current || "";
}

/** "· 3 comments open: 2 for the AI, 1 waits for you" (specs, rules and words). */
function commentSummaryHtml(sep) {
  const c = Comments.counts();
  if (!c.open) return "";
  const parts = [c.forAi ? `<b class="cm">${c.forAi}</b> for the AI` : "", c.forPerson ? `<b class="wt">${c.forPerson}</b> wait${c.forPerson === 1 ? "s" : ""} for you` : ""].filter(Boolean);
  return `${sep}<b class="cm">${c.open}</b> comment${c.open === 1 ? "" : "s"} open: ${parts.join(", ")}`;
}

/** Under the summary while "Only what needs me" is on: which comment threads show. */
function needNoteHtml() {
  const c = Comments.counts();
  if (st.filter !== "need" || !c.open) return "";
  return `Showing what needs you: ${c.forPerson ? `${c.forPerson} comment thread${c.forPerson === 1 ? " waits" : "s wait"} for you (an AI reply to read)` : "no comment thread waits for you"}.${c.forAi ? " Comments for the AI are hidden." : ""}`;
}

function renderLimits() {
  const d = st.data;
  $("spLimitRows").innerHTML = Object.entries(d.limit_text).map(([name, text]) => `
    <label class="sp-setrow" for="spLimit-${name}"><span>${esc(text)}</span>
      <input id="spLimit-${name}" type="number" min="1" max="999" value="${d.limits[name]}" data-limit="${name}"></label>`).join("");
  $("spHowWords").value = d.how_words.join(", ");
}

// ---------- collapse: cards fold to their header, remembered per app in this browser ----------

const foldStoreKey = () => `${FOLD_KEY}:${window.CoderApps?.current || ""}`;

function loadFolded() {
  const app = window.CoderApps?.current || "";
  if (st.foldApp === app) return;
  st.foldApp = app;
  st.folded = new Set();
  try { for (const key of JSON.parse(localStorage.getItem(foldStoreKey()) || "[]")) st.folded.add(key); } catch { /* private window or damaged value */ }
}

const viewingKey = () => `${VIEWING_KEY}:${window.CoderApps?.current || ""}`;
let viewingApp = null;

function loadViewing() {
  const app = window.CoderApps?.current || "";
  if (viewingApp === app) return;
  viewingApp = app;
  st.picked.clear();
  try { st.viewing = localStorage.getItem(viewingKey()) || null; } catch { st.viewing = null; }
}

/** Show main (null) or a branch in the reader; remembered per app in this browser. */
function setViewing(id, reload = true) {
  st.viewing = id || null;
  st.editing = st.adding = null;
  try { id ? localStorage.setItem(viewingKey(), id) : localStorage.removeItem(viewingKey()); } catch { /* private window */ }
  if (reload) { st.view = "specs"; return load(); }
}

function setView(view) {
  st.view = view;
  st.editing = st.adding = null;
  render();
  $("tabSpecs").scrollTop = 0;
}

function saveFolded() {
  try { localStorage.setItem(foldStoreKey(), JSON.stringify([...st.folded])); } catch { /* private window */ }
}

/** Searching and filters open every card they show, so a match is never hidden in a folded card. */
const isFolded = (key) => st.folded.has(key) && !filtering();

/** Fold or unfold one card in place (no redraw: focus and scroll stay). */
function toggleFold(key) {
  if (filtering()) return;
  st.folded.has(key) ? st.folded.delete(key) : st.folded.add(key);
  saveFolded();
  const section = $("spView").querySelector(`.sp-spec[data-fold="${CSS.escape(key)}"]`);
  const folded = st.folded.has(key);
  section?.classList.toggle("folded", folded);
  section?.querySelector(":scope > .sp-shead .sp-fold")?.setAttribute("aria-expanded", !folded);
  section?.querySelector(":scope > .sp-shead .sp-fold")?.setAttribute("title", folded ? "Expand" : "Collapse");
  markCurrent();
}

/** Fold (or unfold) many cards at once: every card, or the cards under one. */
function setFolded(keys, folded) {
  for (const key of keys) folded ? st.folded.add(key) : st.folded.delete(key);
  saveFolded();
  render();
}

const foldKeysOf = (nodes) => [...walkNodes(nodes)].map((node) => nodeKey(node.folder, node.id));
const allFoldKeys = () => [...foldKeysOf([...st.data.tree, ...st.data.rules]), GLOSSARY_FOLD];

/** The chevron button and the title it sits beside; clicking either folds the card. */
function foldTitleHtml(key, titleHtml, folded, locked) {
  return `<div class="grow" ${locked ? "" : `data-act="fold" data-key="${esc(key)}"`}>
    <button class="sp-fold" type="button" data-act="fold" data-key="${esc(key)}" aria-expanded="${!folded}" title="${locked ? "Open while you search or filter" : folded ? "Expand" : "Collapse"}"
      aria-label="Fold this card"${locked ? " disabled" : ""}>${CHEVRON}</button>${titleHtml}</div>`;
}

function render() {
  if (!st.data) return;
  closeMenu();
  renderTabs();
  if (st.view !== "specs") { SpecBranches.render(st.view).then(renderTabs); return; }
  const at = branch();
  renderBranchBar();
  renderPickBar();
  renderSummary();
  renderOutline(at);
  renderView(at);
  watchScroll(at);
}

// ---------- pin headers and scroll-spy (IntersectionObserver only) ----------

let pinned = true;
let bandWatch = null, headWatch = null;
const inBand = new Set();

function setPin(on) {
  pinned = on;
  $("spPin").checked = on;
  $("spReader").classList.toggle("pin", on);
  try { localStorage.setItem(PIN_KEY, on ? "1" : "0"); } catch { /* private window */ }
  markCurrent();
}

/** Watch the shown sections: those crossing a thin band near the top are the one you read and its
 *  parents; headers crossing their sticky top re-check which are stuck. Callbacks run only when
 *  something crosses, never per scroll frame. */
function watchScroll(at) {
  bandWatch?.disconnect();
  headWatch?.disconnect();
  inBand.clear();
  st.here = null;
  const root = $("tabSpecs");
  bandWatch = new IntersectionObserver((entries) => {
    for (const e of entries) e.isIntersecting ? inBand.add(e.target) : inBand.delete(e.target);
    markCurrent();
  }, { root, rootMargin: "-13% 0px -86% 0px" });
  headWatch = new IntersectionObserver(() => markCurrent(), { root, threshold: [0, 1], rootMargin: "-1px 0px 0px 0px" });
  for (const section of $("spView").querySelectorAll(".sp-spec[data-key]")) bandWatch.observe(section);
  for (const head of $("spView").querySelectorAll(".sp-spec[data-key] > .sp-shead")) headWatch.observe(head);
  markCurrent(at);
}

function markCurrent(at = null) {
  if (!st.data) return;
  at ||= branch();
  const root = $("tabSpecs");
  for (const head of root.querySelectorAll(".sp-shead.stuck")) head.classList.remove("stuck", "last");
  const sections = [...inBand].filter((s) => s.isConnected).sort((a, b) => a.dataset.d - b.dataset.d);
  if (pinned && sections.length) {
    const top = root.getBoundingClientRect().top;
    let last = null;
    for (const section of sections) {
      const head = section.querySelector(":scope > .sp-shead");
      const headTop = head.getBoundingClientRect().top - top;
      if (headTop <= parseFloat(getComputedStyle(head).top) + 1 && section.getBoundingClientRect().top - top < headTop - 1) {
        head.classList.add("stuck");
        last = head;
      }
    }
    last?.classList.add("last");
  }
  const here = sections.length ? sections[sections.length - 1].dataset.key : (at.startsWith("@") ? null : at);
  if (here === st.here) return;
  st.here = here;
  for (const link of $("spOutline").querySelectorAll("a.here")) link.classList.remove("here");
  if (here) $("spOutline").querySelector(`a[data-key="${CSS.escape(here)}"]`)?.classList.add("here");
}

// ---------- "…" menus ----------

let menuButton = null;

const present = (item) => item !== false;
const COPY_ADDRESS = { label: "Copy address", act: "copy-address", title: "Copy where this is (a location ref, not its text): paste it to an AI to talk about it" };

/** The items of one "…" menu: {label, act, key?, data?, disabled?, title?, danger?, check?}, {head},
 *  {confirm, act}; null = a separator, false = not shown here. */
function menuItems(kind, data) {
  const sep = null;
  if (kind === "page") {
    const quick = st.data.queue.filter((i) => i.group === "quick").length; // a branch's AI edits
    const filter = (key, label) => ({ label, act: "filter", data: { filter: key }, check: st.filter === key });
    return [
      { label: "Limits…", act: "limits" }, { label: "Copy for AI", act: "copy", title: "Copy every spec, rule and word as slim text for an AI (the same as coderstanding specs --lines)" },
      { label: "Reload", act: "reload" }, sep,
      { label: "Add a spec", act: "new-card", data: { folder: "specs" } }, { label: "Add a rule", act: "new-card", data: { folder: "rules" } },
      { label: "Add a word", act: "new-card", data: { folder: "glossary" } }, sep,
      { label: "Collapse all", act: "fold-all", disabled: filtering(), title: filtering() ? "Cards stay open while you search or filter" : "" }, { label: "Expand all", act: "unfold-all" }, sep,
      onBranch() ? { label: `Approve every AI edit in this branch (${quick})`, act: "approve-quick", disabled: !quick, title: "The AI's draft edits become yours; merging still applies them" } : false, onBranch() ? sep : false,
      { head: "Show" }, filter("all", "Everything"), filter("need", "Only what needs me"), filter("crit", "Must fix"),
      filter("warn", "Worth a look"), filter("unbuilt", "Not built"), filter("stale", "Code changed"),
    ];
  }
  if (kind === "line") {
    const line = findLine(data.folder, data.card, data.line);
    if (!line) return [];
    if (st.confirming) return [{ confirm: "Delete this line?", act: "line-delete" }];
    return [
      line.approved ? false : proposes(line) ? { label: "Review the AI's proposal", act: "line-open", key: "A" }
        : { label: "Approve", act: "line-approve", key: "A", disabled: line.open_question, title: line.open_question ? "Answer the question first" : "" },
      line.ai && !line.approved && !proposes(line) ? { label: "Reject the AI's line", act: "line-reject" } : false,
      { label: "Edit words now", act: "line-edit", key: "E", title: "Change the approved words on main, right away" },
      { label: "Comment…", act: "comment", key: "C", title: "A note, or ask the AI to remove or change it" },
      sep, ...lineBranchItems(line), sep,
      COPY_ADDRESS,
      { label: "Details", act: "line-details", key: "D" },
      { label: "Show in graph", act: "show-graph", key: "G", disabled: !line.focus.length, title: line.focus.length ? "" : "No code linked" },
      line.stale.length || line.recheck ? { label: "Still true", act: "line-still-true", title: "The line still says what the code does" } : false,
      sep, { label: "Delete line…", act: "ask-delete", danger: true },
    ].filter(present);
  }
  if (kind === "spec") {
    const node = findNode(data.folder, data.card);
    if (!node) return [];
    const word = ONE[node.folder];
    if (st.confirming) return [{ confirm: `Delete this ${word}${node.folder === "specs" && node.children.length ? " (its sub-specs move up)" : ""}?`, act: "node-delete" }];
    return [
      { label: "Approve all drafts", act: "branch", disabled: !node.rollup.need, title: "Approve everything waiting here and under it (lines with an open question stay)" },
      node.ai ? { label: "Approve title and why", act: "node-accept" } : false,
      { label: "Add a line", act: "add-line" },
      { label: onBranch() ? "Add a line to this branch…" : "Add a line in a branch…", act: "br-add-line", cls: "brx" },
      [...walkNodes([node])].some((n) => n.lines.some(canBuild)) ? { label: "Build in a branch…", act: "br-build-node", cls: "brx", title: "Every approved line here that is not built yet" } : false,
      node.diff ? false : { label: "Remove in a branch…", act: "br-remove-node", cls: "brx" },
      node.folder === "specs" ? { label: "Add a sub-spec", act: "sub-spec" } : false,
      node.children.length ? { label: "Collapse children", act: "fold-children", disabled: filtering() } : false,
      { label: "Comment…", act: "comment", key: "C" },
      { label: "Edit title and why", act: "node-edit" }, { label: "Details", act: "node-details" }, COPY_ADDRESS,
      sep, { label: `Delete ${word}…`, act: "ask-delete", danger: true },
    ].filter(present);
  }
  if (kind === "viewing") {
    const view = (id, label, extra = "") => ({ label: `${label}${extra}`, act: "view-branch", data: { branch: id || "" }, check: (st.viewing || "") === (id || "") });
    return [{ head: "View" }, view(null, "main", " (approved)"),
      ...openBranches().map((b) => view(b.id, b.title, ` · ${SpecBranches.statePill(b).text}`)),
      sep, { label: "+ New branch…", act: "br-new-view", cls: "brx" }, { label: "All branches", act: "sp-tab", data: { tab: "branches" } }];
  }
  if (kind === "edit") return SpecBranches.editMenuItems(data.branch, data.edit);
  if (kind === "term") {
    const term = findTerm(data.card);
    if (!term) return [];
    if (st.confirming) return [{ confirm: term.ai ? "Reject this word?" : "Delete this word?", act: "node-delete" }];
    return [
      term.ai ? { label: "Approve", act: "term-approve" } : false,
      { label: "Comment…", act: "comment", key: "C" },
      { label: "Edit", act: "node-edit" }, COPY_ADDRESS, sep, { label: term.ai ? "Reject…" : "Delete word…", act: "ask-delete", danger: true },
    ].filter(present);
  }
  return [];
}

/** A line's spec-branch items: change, remove or build it in a branch (or take it out of this one). */
function lineBranchItems(line) {
  const here = onBranch() ? "this branch" : "a branch";
  return [
    { label: `Change in ${here}…`, act: "br-change", key: "B", cls: "brx" },
    { label: `Remove in ${here}…`, act: "br-remove", cls: "brx" },
    canBuild(line) ? { label: `Build in ${here}…`, act: "br-build", cls: "brx", title: "Approved but not built yet: build it as it is" } : false,
    line.diff === "build" ? { label: "Take out of this branch", act: "br-edit-drop", data: { branch: st.viewing, edit: line.edit } } : false,
  ].filter(present);
}

function menuHtml(kind, data) {
  const attrs = (extra = {}) => Object.entries({ ...data, ...extra }).map(([k, v]) => `data-${k}="${esc(v)}"`).join(" ");
  return menuItems(kind, data).map((item) => {
    if (!item) return "<hr>";
    if (item.head) return `<div class="sp-mhead">${item.head}</div>`;
    if (item.confirm) {
      return `<div class="sp-mconfirm">${esc(item.confirm)}<div class="sp-row"><button class="sp-btn danger" type="button" role="menuitem" data-act="${item.act}" ${attrs()}>Delete</button>
        <button class="sp-btn" type="button" role="menuitem" data-act="menu-keep">Keep</button></div></div>`;
    }
    return `<button type="button" role="menuitem${item.check !== undefined ? "radio" : ""}"${item.check !== undefined ? ` aria-checked="${item.check}"` : ""} class="${item.danger ? "del" : item.cls || ""}"
      data-act="${item.act}" ${attrs(item.data)}${item.key ? ` data-key="${item.key}"` : ""}${item.disabled ? " disabled" : ""}${item.title ? ` title="${esc(item.title)}"` : ""}>${
      item.check !== undefined ? `<span class="sp-tick">${item.check ? "✓" : ""}</span>` : ""}${esc(item.label)}${item.key ? `<span class="key">${item.key}</span>` : ""}</button>`;
  }).join("");
}

function openMenu(button) {
  closeMenu(true);
  const { folder = "", card = "", line = "", branch = "", edit = "" } = button.dataset;
  const data = Object.fromEntries(Object.entries({ folder, card, line, branch, edit }).filter(([, v]) => v));
  const menu = document.createElement("div");
  menu.className = "sp-menu";
  menu.setAttribute("role", "menu");
  menu.innerHTML = menuHtml(button.dataset.menu, data);
  button.after(menu);
  button.setAttribute("aria-expanded", "true");
  menuButton = button;
  menu.querySelector("button:not(:disabled)")?.focus();
}

function closeMenu(keepConfirm = false) {
  if (!keepConfirm) st.confirming = false;
  for (const menu of $("tabSpecs").querySelectorAll(".sp-menu")) menu.remove();
  menuButton?.removeAttribute("aria-expanded");
  menuButton = null;
}

function onMenuKey(event) {
  const menu = event.target.closest(".sp-menu");
  if (!menu) return false;
  const items = [...menu.querySelectorAll("button:not(:disabled)")];
  const at = items.indexOf(document.activeElement);
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    items[(at + (event.key === "ArrowDown" ? 1 : items.length - 1)) % items.length]?.focus();
  } else if (event.key === "Escape") {
    const button = menuButton;
    closeMenu();
    button?.focus();
  } else if (/^[a-z]$/i.test(event.key) && !event.ctrlKey && !event.metaKey && !event.altKey) {
    const item = items.find((b) => b.dataset.key === event.key.toUpperCase());
    if (!item) return false;
    item.click();
  } else return false;
  event.preventDefault();
  return true;
}

// ---------- Details modal ----------

const tag = (kind, text) => `<span class="sp-tag ${kind}">${esc(text)}</span>`;

function approvalHtml(item) {
  if (item.approved || (!item.ai && !item.draft)) return `${tag("ok", "Approved")} ${item.by ? `by ${esc(item.by)}` : ""}`;
  if (item.ai) return `${tag("ai", "AI draft")} by ${esc(item.by || "the AI")}, waits for you`;
  return `${tag("", "Your draft")} approve it when it is right`;
}

/** The focus ids of one link (a link may stand for several boxes; a lost link has none). */
const focusOfLink = (line, link) => line.focus.filter((f) => f === link || f.endsWith(`.${link}`) || f.endsWith(link));

function lineDetailsHtml(line, node) {
  const [rc, rt, tip] = REALITY[line.reality];
  const links = line.links.map((link) => {
    const lost = line.unknown_links.includes(link);
    const graph = !lost && focusOfLink(line, link).length
      ? ` <button class="sp-link" type="button" data-act="show-graph" ${lineData(line)} data-link="${esc(link)}">Show in graph</button>` : "";
    return `<dt>Link</dt><dd><span class="sp-code${lost ? " lost" : ""}"${lost ? ` title="Not in the code any more"` : ""}>${esc(link)}</span>${graph}</dd>`;
  }).join("");
  const notes = line.issues.map((i) => `<dt>${i.sev === "crit" ? "Must fix" : "Worth a look"}</dt><dd><b>${esc(FLAG_WORDS[i.label] || i.label)}</b>: ${esc(i.tip)}</dd>`)
    .concat(line.ask ? [`<dt>Question</dt><dd>${esc(line.ask)}${line.answer ? `<div class="sp-small">You said: <b>${esc(line.answer)}</b></div>` : ""}</dd>`] : [])
    .concat(line.suggest.length ? [`<dt>Rewording</dt><dd>${line.suggest.map(esc).join("<br>")}${line.why ? `<div class="sp-small">${esc(line.why)}</div>` : ""}</dd>`] : [])
    .concat(line.remove ? [`<dt>Removal</dt><dd>The AI asks to remove this line.${line.why ? `<div class="sp-small">${esc(line.why)}</div>` : ""}${removeButtons(lineData(line), ["line-approve", "line-reject"])}</dd>`] : []);
  const stale = line.stale.length || line.recheck;
  return `<header><h2 id="spDialogTitle">Line details</h2><button class="sp-dots" type="button" data-close aria-label="Close">✕</button></header>
    <p class="sp-small sp-dpath">${esc(node.path.join(" › "))} · <span class="sp-code" title="Stays the same when you reword it">${esc(line.id)}</span></p>
    <p class="sp-quote"><span class="sp-kw k-${line.kw}">${line.kw}</span>${rich(line.text)}</p>
    <section><h3>State</h3><dl class="sp-kv">
      <dt>Approval</dt><dd>${approvalHtml(line)}</dd>
      <dt>Code</dt><dd>${tag(rc, rt)} <span class="sp-small">${tip}</span></dd>
      <dt>Tests</dt><dd>${line.tests.length ? line.tests.map((t) => `<div class="sp-code">${esc(t)}</div>`).join("") : `<span class="sp-small">No test covers this line yet.</span>`}</dd>
    </dl></section>
    <section><h3>Where the code is</h3>${links ? `<dl class="sp-kv">${links}</dl>` : `<p class="sp-small">No code linked.</p>`}
      ${line.stale.length ? `<p>${tag("warn", "Code changed since you approved")}</p><p class="sp-small">The code of <span class="sp-code">${esc(line.stale.join(", "))}</span> changed after you approved. Check that the line is still true.</p>` : ""}
      ${line.recheck ? `<p>${tag("warn", "Recheck")}</p><p class="sp-small">The line changed after it was built: the code may not match it any more.</p>` : ""}</section>
    <section><h3>Flags and AI notes</h3>${notes.length ? `<dl class="sp-kv">${notes.join("")}</dl>` : `<p class="sp-small">Nothing to note.</p>`}</section>
    <div class="sp-mrow">${stale ? `<button class="sp-btn" type="button" data-act="line-still-true" ${lineData(line)}>Still true</button>` : ""}
      <button class="sp-btn" type="button" data-act="line-edit" ${lineData(line)}>Edit words</button>
      <button class="sp-btn" type="button" data-close>Close</button>
      ${line.approved || proposes(line) ? "" : `<button class="sp-btn pri" type="button" data-act="line-approve" ${lineData(line)}${line.open_question ? ` disabled title="Answer the question first"` : ""}>Approve</button>`}</div>`;
}

function nodeDetailsHtml(node) {
  const word = ONE[node.folder];
  const r = node.rollup;
  const flags = nodeFlags(node);
  return `<header><h2 id="spDialogTitle">${word[0].toUpperCase()}${word.slice(1)} details</h2><button class="sp-dots" type="button" data-close aria-label="Close">✕</button></header>
    <p class="sp-small sp-dpath">${esc(node.path.join(" › "))} · <span class="sp-code">${esc(node.id)}</span></p>
    <div class="sp-quote"><b>${esc(node.title)}</b><div>${esc(node.text)}</div></div>
    <section><h3>State</h3><dl class="sp-kv">
      <dt>Approval</dt><dd>${node.ai ? `${tag("ai", "AI draft")} <span class="sp-small">AI fields: ${esc(node.ai_fields.join(", "))}</span>` : approvalHtml(node)}</dd>
      ${node.importance ? `<dt>Importance</dt><dd>${esc(node.importance)}</dd>` : ""}${node.priority ? `<dt>Work priority</dt><dd>${esc(node.priority)}</dd>` : ""}
      <dt>Lines</dt><dd>${r.lines} here and under it · ${draftsUnder(node)} drafts · ${r.built} built · ${r.tested} tested</dd>
    </dl></section>
    ${node.remove ? `<section><h3>AI notes</h3><dl class="sp-kv"><dt>Removal</dt><dd>The AI asks to remove this ${word}.<div class="sp-small">${esc(node.remove)}</div>${removeButtons(nodeData(node.folder, node.id), ["node-remove", "node-keep"])}</dd></dl></section>` : ""}
    <section><h3>Flags</h3>${flags.length ? `<dl class="sp-kv">${flags.map((f) => `<dt>${f.kind === "crit" ? "Must fix" : "Worth a look"}</dt><dd><b>${esc(f.text)}</b>: ${esc(f.tip)}</dd>`).join("")}</dl>` : `<p class="sp-small">Nothing to note.</p>`}</section>
    <div class="sp-mrow"><button class="sp-btn" type="button" data-act="node-edit" ${nodeData(node.folder, node.id)}>Edit title and why</button>
      <button class="sp-btn" type="button" data-close>Close</button>
      ${node.ai ? `<button class="sp-btn" type="button" data-act="node-accept" ${nodeData(node.folder, node.id)}>Approve title and why</button>` : ""}
      ${r.need ? `<button class="sp-btn pri" type="button" data-act="branch" ${nodeData(node.folder, node.id)}>Approve all drafts</button>` : ""}</div>`;
}

function openDialog(html) {
  const dialog = $("spDialog");
  dialog.innerHTML = html;
  if (!dialog.open) dialog.showModal();
  dialog.querySelector("[data-close]")?.focus();
}

// ---------- actions ----------

async function showInGraph(focus) {
  if (!focus?.length) return;
  await showTab("graph");
  state.focus = focus;
  state.crumbs = [];
  await loadView();
  fitFocus();
}

async function copyForAi() {
  try {
    const text = await (await CoderApps.requestBlob("/api/specpage.txt")).text();
    await navigator.clipboard.writeText(text);
    toast("Copied the specs as text for an AI");
  } catch (error) {
    toast(`Could not copy: ${error.message}`, true);
  }
}

/** Re-draw, then focus and show the form an action just opened. */
/** "…" → Comment…: the comment box under that line, spec or word. */
function commentOn({ folder, card, line }) {
  const found = line ? findLine(folder, card, line) : folder === "glossary" ? findTerm(card) : findNode(folder, card);
  if (!found) return;
  st.folded.delete(nodeKey(folder, card));
  Comments.compose(commentTarget(folder, card, line), line ? `${found.kw} ${found.text}` : folder === "glossary" ? found.text : found.title,
    line ? st.data.keywords : null);
}

/** Draw again after a comment write, keeping the field you type in focused. */
function redrawKeepingDraft() {
  const key = document.activeElement?.dataset?.cdraft;
  render();
  if (key) $("tabSpecs").querySelector(`[data-cdraft="${CSS.escape(key)}"]`)?.focus();
}

function renderAndFocus(selector) {
  render();
  const field = selector && $("tabSpecs").querySelector(selector);
  if (!field) return;
  field.scrollIntoView({ block: "nearest" });
  field.focus();
}

async function onClick(event) {
  const tab = $("tabSpecs");
  const menuOpener = event.target.closest("[data-menu]");
  if (menuOpener && tab.contains(menuOpener)) {
    const again = menuOpener === menuButton;
    closeMenu();
    if (!again) openMenu(menuOpener);
    return;
  }
  const dialog = event.target.closest("dialog");
  if (dialog && (event.target === dialog || event.target.closest("[data-close]"))) { dialog.close(); return; }
  if (Comments.click(event)) { closeMenu(); return; }
  const el = event.target.closest("[data-act]");
  if (!el || !tab.contains(el)) { if (!event.target.closest(".sp-menu")) closeMenu(); return; }
  if (el.disabled) return;
  event.preventDefault();
  if (dialog?.id === "spDialog" && !el.closest("[data-form='br-batch']")) dialog.close();
  const act = el.dataset.act;
  const { folder, card } = el.dataset;
  if (act !== "ask-delete") closeMenu();
  switch (act) {
    case "comment": return commentOn(el.dataset);
    case "filter":
      st.filter = st.filter === el.dataset.filter && el.dataset.filter !== "all" ? "all" : el.dataset.filter;
      return render();
    case "fold": return toggleFold(el.dataset.key);
    case "fold-all": return setFolded(allFoldKeys(), true);
    case "unfold-all": return setFolded(allFoldKeys(), false);
    case "fold-children": return setFolded(foldKeysOf(findNode(folder, card).children), true);
    case "pick":
      st.branch = el.dataset.key;
      st.folded.delete(el.dataset.key);
      saveFolded();
      st.editing = st.adding = null;
      render();
      tab.scrollTop = 0;
      return;
    case "ask-delete":
      st.confirming = true;
      { const button = menuButton; closeMenu(true); openMenu(button); }
      return;
    case "menu-keep": return;
    case "line-open": {
      const key = lineKey({ folder, card, id: el.dataset.line });
      st.open.has(key) ? st.open.delete(key) : st.open.add(key);
      return renderAndFocus(st.open.has(key) ? `.sp-line[data-folder="${folder}"][data-card="${CSS.escape(card)}"][data-line="${el.dataset.line}"] .sp-note input` : null);
    }
    case "line-edit":
      st.editing = `line:${lineKey({ folder, card, id: el.dataset.line })}`;
      return renderAndFocus("#spEditText");
    case "node-edit":
      st.editing = `node:${nodeKey(folder, card)}`;
      return renderAndFocus("#spNodeTitle");
    case "edit-cancel":
      st.editing = st.adding = null;
      return render();
    case "add-line":
      st.adding = `line:${nodeKey(folder, card)}`;
      return renderAndFocus(`#spAdd-${CSS.escape(folder)}-${CSS.escape(card)}`);
    case "sub-spec":
      st.adding = `sub:${card}`;
      return renderAndFocus("#spSubTitle");
    case "new-card":
      st.adding = `new:${folder}`;
      if (folder !== "specs") st.branch = folder === "rules" ? "@rules" : "@glossary";
      tab.scrollTop = 0;
      return renderAndFocus(`#spNew-${folder}`);
    case "line-details": {
      const line = findLine(folder, card, el.dataset.line);
      if (line) openDialog(lineDetailsHtml(line, findNode(folder, card)));
      return;
    }
    case "node-details": {
      const node = findNode(folder, card);
      if (node) openDialog(nodeDetailsHtml(node));
      return;
    }
    case "line-approve": {
      const l = readLine(el);
      const removing = findLine(l.folder, l.card, l.line)?.remove;
      st.open.delete(`${l.folder}/${l.card}/${l.line}`);
      return write(send(linePath(l.folder, l.card, l.line, "approve"), "POST", {}), removing ? "Line removed" : "Approved");
    }
    case "line-reject": {
      const l = readLine(el);
      const line = findLine(l.folder, l.card, l.line);
      st.open.delete(`${l.folder}/${l.card}/${l.line}`);
      return write(send(linePath(l.folder, l.card, l.line, "reject"), "POST", {}), line?.remove ? "Kept the line" : line?.suggest.length ? "Kept your wording" : "Rejected the AI's line");
    }
    case "line-still-true": {
      const l = readLine(el);
      return write(send(linePath(l.folder, l.card, l.line, "still-true"), "POST", {}), "Marked still true for the code as it is now");
    }
    case "line-delete": {
      const l = readLine(el);
      return write(send(linePath(l.folder, l.card, l.line), "DELETE"), "Line deleted");
    }
    case "branch":
      return write(send("/api/specpage/approve", "POST", { branch: card, folder }),
        (a) => `Approved ${a.approved.length}` + (a.skipped.length ? `; ${a.skipped.length} still wait for your answer` : ""));
    case "approve-quick":
      return write(send(`/api/branches/${enc(st.viewing)}/approve`, "POST", {}), "Approved the AI's edits");
    case "term-approve":
      return write(send(`/api/glossary/${enc(card)}/accept`, "POST", {}), "Word approved");
    case "node-accept":
      return write(send(`/api/${folder}/${enc(card)}/accept`, "POST", {}), "Approved");
    case "node-open": {
      const key = nodeKey(folder, card);
      st.open.has(key) ? st.open.delete(key) : st.open.add(key);
      return render();
    }
    case "node-remove":
      st.open.delete(nodeKey(folder, card));
      if (st.branch === nodeKey(folder, card)) st.branch = null;
      return write(send(`/api/${folder}/${enc(card)}/accept`, "POST", {}), `${ONE[folder][0].toUpperCase()}${ONE[folder].slice(1)} removed`);
    case "node-keep":
      st.open.delete(nodeKey(folder, card));
      return write(send(`/api/${folder}/${enc(card)}/keep`, "POST", {}), "Kept");
    case "node-delete":
      if (st.branch === nodeKey(folder, card)) st.branch = null;
      return write(send(`/api/${folder}/${enc(card)}`, "DELETE"), folder === "glossary" ? "Word removed" : "Deleted");
    case "show-graph": {
      const line = findLine(folder, card, el.dataset.line);
      return showInGraph(el.dataset.link ? focusOfLink(line, el.dataset.link) : line?.focus);
    }
    case "limits":
      renderLimits();
      $("spLimitsDialog").showModal();
      $("spLimitRows").querySelector("input")?.focus();
      return;
    case "copy": return copyForAi();
    case "copy-address": {
      const ref = CoderRefs.formatRef(CoderApps.current, CoderRefs.target.specItem(folder, card, el.dataset.line));
      return copyRefs([ref], () => toast(`Copied address: ${ref}`));
    }
    case "reload": SpecBranches.invalidate(); return load();
    case "sp-tab":
      if (el.dataset.tab === "branches") SpecBranches.invalidate();
      return setView(el.dataset.tab === "branches" ? "branches" : "specs");
    case "view-branch": return setViewing(el.dataset.branch || null);
    case "br-change": case "br-remove": case "br-build":
      st.editing = `${act}:${lineKey({ folder, card, id: el.dataset.line })}`;
      return renderAndFocus(act === "br-change" ? "#spBrText" : "#spBrPick");
    case "br-add-line": case "br-build-node": case "br-remove-node":
      st.editing = `${act === "br-add-line" ? "br-add" : act}:${nodeKey(folder, card)}`;
      st.folded.delete(nodeKey(folder, card));
      return renderAndFocus(act === "br-add-line" ? "#spBrText" : "#spBrPick");
    case "br-cancel":
      st.adding = null;
      SpecBranches.state.adding = false;
      return render();
    case "br-new-view":
      st.adding = "branch";
      return renderAndFocus("#spBrTitle");
    case "br-edit-words":
      st.editing = `br-words:${el.dataset.edit}`;
      return renderAndFocus("#spBrWords");
    case "line-pick": {
      const key = lineKey({ folder, card, id: el.dataset.line });
      el.checked ? st.picked.add(key) : st.picked.delete(key);
      return renderPickBar();
    }
    case "pick-clear": st.picked.clear(); return render();
    default:
      if (act.startsWith("br-")) return SpecBranches.act(act, el);
  }
}

/** The branch a branch form picked; "+ New branch…" starts one first (as a Draft). */
async function pickedBranch(selectId) {
  const value = $(selectId).value;
  if (value !== NEW_BRANCH) return value;
  const title = $(`${selectId}New`).value.trim();
  if (!title) { toast("Name the new branch", true); $(`${selectId}New`).focus(); return null; }
  const made = await write(send("/api/branches", "POST", { title }), null, true);
  return made?.id || null;
}

/** Send one branch edit (or several), then show where it went. */
async function addToBranch(selectId, body) {
  const id = await pickedBranch(selectId);
  if (!id) return null;
  const answer = await write(send(`/api/branches/${enc(id)}/edits`, "POST", body), null, true);
  if (!answer) return null;
  st.lastBranch = id;
  st.editing = null;
  toast(`Added to “${answer.title}”`);
  SpecBranches.invalidate();
  await load();
  return answer;
}

const BRANCH_EDIT_BODY = {
  change: (form) => ({ kind: "change", line: form.dataset.line, after: $("spBrText").value }),
  remove: (form) => ({ kind: "remove", line: form.dataset.line }),
  build: (form) => ({ kind: "build", line: form.dataset.line }),
  add: () => ({ kind: "add", after: $("spBrText").value }),
  "build-node": () => ({ kind: "build", whole: true }),
  "remove-node": () => ({ kind: "remove-card" }),
};

async function onSubmit(event) {
  const form = event.target.closest("form[data-form]");
  if (!form || !$("tabSpecs").contains(form)) return;
  if (form.closest("#spDialog") && form.dataset.form.startsWith("br-")) { event.preventDefault(); return SpecBranches.submit(form.dataset.form, form); }
  event.preventDefault();
  const { folder, card, line } = form.dataset;
  switch (form.dataset.form) {
    case "answer": {
      const answer = form.querySelector("input").value.trim();
      if (!answer) return;
      return write(send(linePath(folder, card, line, "answer"), "POST", { answer }), "Answer saved; the AI rewords the line for you to approve");
    }
    case "add-line": {
      const text = form.querySelector("input").value.trim();
      if (!text) return;
      st.adding = null;
      return write(send(linePath(folder, card), "POST", { kw: form.querySelector("select").value, text }), "Added. You wrote it, so it is approved");
    }
    case "edit-line": {
      const links = $("spEditLinks").value.split(",").map((t) => t.trim()).filter(Boolean);
      st.editing = null;
      return write(send(linePath(folder, card, line), "PUT", { kw: $("spEditKw").value, text: $("spEditText").value, links }), "Saved");
    }
    case "edit-node": {
      st.editing = null;
      return write(send(`/api/${folder}/${enc(card)}`, "PUT", { title: $("spNodeTitle").value, text: $("spNodeText").value }), "Saved");
    }
    case "new-card": {
      const title = $(`spNew-${folder}`).value.trim();
      if (!title) return;
      const body = { title };
      if (folder === "glossary") body.text = $(`spNew-${folder}-text`)?.value || "";
      st.adding = null;
      const answer = await write(send(`/api/${folder}`, "POST", body), `Added ${ONE[folder]} ${title}`);
      if (answer && folder === "specs" && answer.id) { st.branch = nodeKey("specs", answer.id); render(); }
      return answer;
    }
    case "sub-spec": {
      const title = $("spSubTitle").value.trim();
      if (!title) return;
      st.adding = null;
      return write(send("/api/specs", "POST", { title, parent: card }), `Added ${title}`);
    }
    case "br-edit":
      return addToBranch("spBrPick", { folder, card, ...BRANCH_EDIT_BODY[form.dataset.mode](form) });
    case "br-pick": {
      const items = [...st.picked].map((key) => { const [f, c, l] = key.split("/"); return { folder: f, card: c, line: l }; });
      const answer = await addToBranch("spPickPick", { items });
      if (answer) { st.picked.clear(); render(); }
      return answer;
    }
    case "br-words": {
      st.editing = null;
      const answer = await write(send(`/api/branches/${enc(st.viewing)}/edits/${enc(form.dataset.edit)}`, "PUT", { after: $("spBrWords").value }), "Saved in the branch", true);
      SpecBranches.invalidate();
      await load();
      return answer;
    }
    default:
      if (form.dataset.form === "br-create-view") st.adding = null;
      return SpecBranches.submit(form.dataset.form, form);
  }
}

async function saveLimits() {
  const limits = {};
  for (const input of $("spLimitRows").querySelectorAll("input[data-limit]")) {
    const value = parseInt(input.value, 10);
    if (value > 0) limits[input.dataset.limit] = value;
  }
  const how_words = $("spHowWords").value.split(",").map((w) => w.trim()).filter(Boolean);
  $("spLimitsDialog").close();
  await write(send("/api/specpage/limits", "PUT", { limits, how_words }), "Limits saved");
}

let searchTimer = 0;
function bind() {
  const tab = $("tabSpecs");
  SpecBranches.init({
    send, toast, rich, render, setView, setViewing, reload: load,
    write: (promise, done, quiet) => write(promise, done, quiet),
    view: () => st.view, viewing: () => st.viewing,
    editOf: (id) => [...walkNodes(st.data?.tree || []), ...walkNodes(st.data?.rules || [])].flatMap((n) => n.lines)
      .map((l) => l.edit === id ? st.data.branch?.edit_list.find((e) => e.id === id) : null).find(Boolean),
  });
  tab.addEventListener("change", (event) => {  // "+ New branch…" in a branch picker asks for its name
    const pick = event.target.closest(".sp-bsel");
    if (!pick) return;
    const named = $(`${pick.id}New`);
    named.hidden = pick.value !== NEW_BRANCH;
    if (!named.hidden) named.focus();
  });
  tab.addEventListener("click", onClick);
  tab.addEventListener("submit", onSubmit);
  Comments.init({ redraw: redrawKeepingDraft, toast });
  tab.addEventListener("input", Comments.input);
  tab.addEventListener("change", Comments.input);
  tab.addEventListener("keydown", (event) => {
    if (onMenuKey(event) || Comments.key(event)) return;
    if (event.key === "Escape" && (st.editing || st.adding) && !event.target.closest("dialog")) { st.editing = st.adding = null; render(); }
  });
  document.addEventListener("click", (event) => { if (menuButton && event.target.isConnected && !tab.contains(event.target)) closeMenu(); });
  $("spSearch").addEventListener("input", (event) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { st.query = event.target.value.trim(); render(); }, 120);
  });
  $("spPick").addEventListener("change", (event) => { st.branch = event.target.value; render(); tab.scrollTop = 0; });
  $("spPin").addEventListener("change", (event) => setPin(event.target.checked));
  $("spLimitsForm").addEventListener("submit", (event) => { event.preventDefault(); saveLimits(); });
  let saved = "1";
  try { saved = localStorage.getItem(PIN_KEY) ?? "1"; } catch { /* private window */ }
  setPin(saved === "1");
}

return { enter, reveal, load, state: st, pure: { flagsOf, worstOf, needsMe, lineMatches, summaryCounts, draftsUnder, foldSummary } };
})();

if (typeof module !== "undefined") module.exports = SpecPage.pure;
