// Newest-answer-wins guard. Run: node --test tests/js/test_newest_loader.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { create } = createRequire(import.meta.url)("../../viewer/newest_loader.js");

const later = (ms, value) => new Promise((resolve) => setTimeout(() => resolve(value), ms));

/** A load as the viewer writes it: answers that are not the newest are dropped. */
async function load(loader, shown, delay, value, { fail = false } = {}) {
  const isNewest = loader.begin();
  try {
    await later(delay);
    if (fail) throw new Error(value);
    if (!isNewest()) return;
    shown.push(value);
  } catch (error) {
    if (!isNewest()) return;
    shown.push(`error:${error.message}`);
  }
}

test("a single request is the newest", async () => {
  const shown = [];
  await load(create(), shown, 1, "only");
  assert.deepEqual(shown, ["only"]);
});

test("an older, slower answer does not overwrite the newer one", async () => {
  const loader = create();
  const shown = [];
  await Promise.all([load(loader, shown, 30, "first"), load(loader, shown, 1, "second")]);
  assert.deepEqual(shown, ["second"]);
});

test("a stale error is dropped too", async () => {
  const loader = create();
  const shown = [];
  await Promise.all([load(loader, shown, 30, "old", { fail: true }), load(loader, shown, 1, "new")]);
  assert.deepEqual(shown, ["new"]);
});

test("the newest error still shows", async () => {
  const loader = create();
  const shown = [];
  await Promise.all([load(loader, shown, 1, "old"), load(loader, shown, 10, "new", { fail: true })]);
  assert.deepEqual(shown, ["error:new"]);
});

test("loaders do not affect each other", async () => {
  const shown = [];
  await Promise.all([load(create(), shown, 10, "a"), load(create(), shown, 1, "b")]);
  assert.deepEqual(shown, ["b", "a"]);
});
