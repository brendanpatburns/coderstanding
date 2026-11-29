// Spec branches, pure part: word diff, state pills, edit counts, branch flags. Run: node --test tests/js/test_spec_branches.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { wordDiff, markTags, plainWord, statePill, editsText, ago, branchFlags, editRows } = createRequire(import.meta.url)("../../viewer/spec_branches.js");
const lit = (text, tag) => markTags(text, tag);

test("word diff lights only the changed words, never the arrow", () => {
  const marks = wordDiff("you press Start → it shows Material Preview", "you press Start → it shows the last selected [[preview mode]]");
  assert.equal(lit(marks.before, "del"), "you press Start → it shows <del>Material Preview</del>");
  assert.equal(lit(marks.after, "ins"), "you press Start → it shows <ins>the last selected [[preview mode]]</ins>");
  const arrow = wordDiff("a → b", "c → d");
  assert.equal(lit(arrow.after, "ins"), "<ins>c</ins> → <ins>d</ins>");
  assert.equal(plainWord("\u0001preview mode\u0002"), "preview mode");
  assert.deepEqual(wordDiff("same words", "same words"), { before: "same words", after: "same words" });
});

test("state pills: a clash shows on top, built reads ready to merge in the list", () => {
  assert.deepEqual(statePill({ shown: "built", clashes: [] }, true), { text: "Built · ready to merge", cls: "built" });
  assert.deepEqual(statePill({ shown: "built", clashes: [] }), { text: "Built", cls: "built" });
  assert.deepEqual(statePill({ shown: "draft", clashes: [{}] }), { text: "Draft · clash", cls: "conflict" });
});

test("edit counts in words", () => {
  const base = { changed: 0, removed: 0, added: 0, build: 0, new: 0, gone: 0 };
  assert.equal(editsText({ edits: 2, counts: { ...base, removed: 1, added: 1 }, cards: ["Speed and safety"] }), "1 removed, 1 added in Speed and safety");
  assert.equal(editsText({ edits: 5, counts: { ...base, changed: 1, removed: 1, added: 2, new: 1 }, cards: ["My VR app", "Desk", "Glossary"] }), "5 edits in 2 specs + 1 word");
  assert.equal(editsText({ edits: 0, counts: base, cards: [] }), "no edits yet");
});

test("ago", () => {
  const now = new Date("2026-11-26T12:00");
  assert.equal(ago("2026-11-26 11:55", now), "5 minutes ago");
  assert.equal(ago("2026-11-24 12:00", now), "2 days ago");
  assert.equal(ago("2026-11-26 12:00", now), "just now");
});

test("branch flags on main and on a branch", () => {
  const one = { pending: [{ branch: "vr", title: "Remember", kind: "remove", clash: false }], clash: false };
  assert.deepEqual(branchFlags(one), [{ text: "Removing in", branch: "vr", title: "Remember" }]);
  const two = { pending: [{ branch: "a", kind: "change" }, { branch: "b", kind: "change" }], clash: true };
  assert.deepEqual(branchFlags(two).map((f) => f.text), ["Changing in 2 branches", "Branches clash"]);
  assert.deepEqual(branchFlags({ others: [{ branch: "b", kind: "change" }], clash: false }, true).map((f) => f.text), ["Also changing in 1 other branch"]);
  assert.deepEqual(branchFlags({ pending: [] }), []);
});

test("an edit's rows for the branch page", () => {
  const rows = editRows({ kind: "change", before: "WHEN a → b", after: "WHEN a → c", ai: true });
  assert.deepEqual(rows.map((r) => [r.diff, r.kw]), [["before", "WHEN"], ["after", "WHEN"]]);
  assert.equal(lit(rows[1].text, "ins"), "a → <ins>c</ins>");
  assert.deepEqual(editRows({ kind: "build", before: "ALWAYS x" }), [{ diff: "build", kw: "ALWAYS", text: "x" }]);
  assert.equal(editRows({ kind: "new-card", folder: "glossary", title: "word", text: "meaning" })[0].kw, "WORD");
});
