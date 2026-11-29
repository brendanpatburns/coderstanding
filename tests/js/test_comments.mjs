// Comments panel logic: threads, open counts per target and per code line, safe Markdown.
// Run: node --test tests/js/test_comments.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const C = createRequire(import.meta.url)("../../viewer/comments.js");

const LIST = [  // the server's (thread, time) order
  { id: "a", thread: "a", target: "tour:t", resolved: null },
  { id: "b", thread: "b", target: "tour:t#k1", line: 12, resolved: null },
  { id: "c", thread: "b", target: "tour:t#k1", parent: "b", resolved: null },
  { id: "d", thread: "d", target: "tour:t#k1", line: 12, resolved: { by: "ana" } },
  { id: "e", thread: "e", target: "tour:t#k2", resolved: null },
];

test("threads group replies under their first comment", () => {
  const threads = C.threadsOf(LIST);
  assert.deepEqual(threads.map((t) => [t.root.id, t.replies.map((r) => r.id)]),
    [["a", []], ["b", ["c"]], ["d", []], ["e", []]]);
});

test("open counts per target and per line skip resolved threads", () => {
  assert.deepEqual(C.openCounts(LIST), { "tour:t": 1, "tour:t#k1": 1, "tour:t#k2": 1 });
  assert.deepEqual(C.lineCounts(LIST, C.stepTarget("t", "k1")), { 12: 1 });
  assert.deepEqual(C.lineCounts(LIST, "tour:t#k2"), {});
});

test("Markdown is escaped first, then code, bold, links and breaks", () => {
  const html = C.mdHtml("**Rename** `hp` in [[Player#hit]]\n<b>no</b>\n\nnext");
  assert.equal(html, '<p><b>Rename</b> <code>hp</code> in <span class="wl" data-target="Player#hit" role="link" tabindex="0" title="Select Player#hit">Player#hit</span><br>&lt;b&gt;no&lt;/b&gt;</p><p>next</p>');
});

test("spec comment counts split by who an open thread waits for; kinds filter", () => {
  const list = [
    { id: "s1", thread: "s1", target: "spec:a#l1", kind: "spec", waits: "ai", resolved: null },
    { id: "s2", thread: "s2", target: "term:w", kind: "term", waits: "person", resolved: null },
    { id: "s3", thread: "s3", target: "spec:a", kind: "spec", waits: null, resolved: { by: "ana" } },
    { id: "t1", thread: "t1", target: "tour:t", kind: "tour", waits: "ai", resolved: null },
  ];
  assert.deepEqual(C.waitCounts(list, ["spec", "rule", "term"]), { open: 2, forAi: 1, forPerson: 1 });
  assert.deepEqual(C.waitCounts(list), { open: 3, forAi: 2, forPerson: 1 });
});

test("an item covers its parts, a kind prefix every item; a write replaces the item's comments", () => {
  assert.ok(C.under("spec:a#l2", "spec:a") && C.under("spec:a", "spec:a") && !C.under("spec:ab", "spec:a"));
  assert.ok(C.under("rule:x#l1", "rule:") && !C.under("spec:x", "rule:"));
  const old = [{ id: "1", target: "spec:a#l1" }, { id: "2", target: "spec:b" }];
  assert.deepEqual(C.mergeItem(old, "spec:a", [{ id: "3", target: "spec:a" }]).map((c) => c.id), ["2", "3"]);
});
