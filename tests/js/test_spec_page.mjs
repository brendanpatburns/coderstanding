// Specs tab, pure part: flags, roll-ups, filters, the summary sentence. Run: node --test tests/js/test_spec_page.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { flagsOf, worstOf, needsMe, lineMatches, summaryCounts, draftsUnder } = createRequire(import.meta.url)("../../viewer/spec_page.js");

const line = (extra = {}) => ({ id: "l1", kw: "WHEN", text: "you tap → it starts", links: [], approved: true, ai: false, draft: false,
  needs_you: false, open_question: false, ask: "", suggest: [], issues: [], reality: "none", stale: [], recheck: false, ...extra });
const node = (lines, children = [], issues = []) => ({ lines, children, issues });

test("a line's flags: issues by weight word, question and rewording", () => {
  const flags = flagsOf(line({ issues: [{ sev: "crit", label: "Over complex", tip: "3 conditions" }, { sev: "warn", label: "Stale", tip: "changed" }],
    open_question: true, ask: "How many?", suggest: ["WHEN x → y"] }));
  assert.deepEqual(flags.map((f) => [f.kind, f.text]), [["crit", "Over complex"], ["warn", "Code changed since you approved"],
    ["ask", "Question for you"], ["idea", "AI has a rewording"]]);
  assert.deepEqual(flagsOf(line()), []);
});

test("the outline dot is the worst flag under a node, its own issues too", () => {
  assert.equal(worstOf(node([line()])), 0);
  assert.equal(worstOf(node([line()], [node([line({ issues: [{ sev: "warn", label: "Wordy", tip: "" }] })])])), 1);
  assert.equal(worstOf(node([line({ open_question: true })], [node([line({ suggest: ["x"] })])])), 2);
  assert.equal(worstOf(node([line()], [], [{ sev: "crit", label: "Too deep", tip: "" }])), 3);
});

test("only what needs me: drafts and flagged lines; other filters and search", () => {
  assert.equal(needsMe(line()), false);
  assert.equal(needsMe(line({ approved: false, ai: true })), true);
  assert.equal(needsMe(line({ issues: [{ sev: "warn", label: "Wordy", tip: "" }] })), true);
  assert.equal(lineMatches(line(), "need", ""), false);
  assert.equal(lineMatches(line({ reality: "planned" }), "unbuilt", ""), true);
  assert.equal(lineMatches(line({ recheck: true }), "stale", ""), true);
  assert.equal(lineMatches(line(), "all", "tap starts"), true);
  assert.equal(lineMatches(line(), "all", "tap stops"), false);
});

test("the summary counts every spec and rule line", () => {
  const data = { tree: [node([line(), line({ approved: false, open_question: true })], [node([line({ approved: false, issues: [{ sev: "crit", label: "x", tip: "" }] })])])],
    rules: [node([line()])] };
  assert.deepEqual(summaryCounts(data), { lines: 4, approved: 2, drafts: 2, questions: 1, mustFix: 1, removals: 0 });
  assert.equal(summaryCounts({ ...data, ai_edits: 3 }).drafts, 5); // the AI's branch edits wait for you too
  assert.equal(draftsUnder(data.tree[0]), 2);
});

test("a removal request is a quiet flag, needs me, and is counted", () => {
  const asked = line({ remove: true, why: "the code does not do this" });
  assert.deepEqual(flagsOf(asked).map((f) => [f.kind, f.text, f.tip]), [["idea", "AI asks to remove this", "the code does not do this"]]);
  assert.equal(needsMe(asked), true);
  const data = { tree: [{ ...node([asked, line()]), remove: "merged" }], rules: [], glossary: [{ remove: "dup" }, {}] };
  assert.equal(summaryCounts(data).removals, 3);
});

test("a folded card's summary: lines, what needs you, sub-specs", () => {
  const { foldSummary } = createRequire(import.meta.url)("../../viewer/spec_page.js");
  assert.equal(foldSummary(node([line()])), "1 line");
  assert.equal(foldSummary(node([line(), line({ approved: false, ai: true })], [node([]), node([])])), "2 lines · 1 need you · 2 sub-specs");
  assert.equal(foldSummary(node([])), "0 lines");
});
