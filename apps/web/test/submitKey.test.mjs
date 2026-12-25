import assert from "node:assert/strict";
import { test } from "node:test";

const { submitKey, forgetSubmitKey } = await import("../src/lib/submitKey.ts");

const memory = () => {
  const m = new Map();
  return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, v), removeItem: (k) => void m.delete(k) };
};

test("a retry of the same work keeps its key, even after a reload", () => {
  const s = memory();
  const key = submitKey("/api/reading/tests/1/submit", { answers: { 1: "TRUE" } }, s);
  assert.match(key, /^[\w-]{16,100}$/);
  assert.equal(submitKey("/api/reading/tests/1/submit", { answers: { 1: "TRUE" } }, s), key);
});

test("different answers or a different test get their own key", () => {
  const s = memory();
  const key = submitKey("/a", { answers: { 1: "TRUE" } }, s);
  assert.notEqual(submitKey("/a", { answers: { 1: "FALSE" } }, s), key);
  assert.notEqual(submitKey("/b", { answers: { 1: "TRUE" } }, s), key);
});

test("once a submission is saved, sitting the test again is a new attempt", () => {
  const s = memory();
  const key = submitKey("/a", "x", s);
  forgetSubmitKey("/a", "x", s);
  assert.notEqual(submitKey("/a", "x", s), key);
});

test("a key is dropped after a day", () => {
  const s = memory();
  const key = submitKey("/a", "x", s, 0);
  assert.equal(submitKey("/a", "x", s, 23 * 3600_000), key);
  assert.notEqual(submitKey("/a", "x", s, 25 * 3600_000), key);
});

test("blocked or damaged storage still gives a key that a retry reuses", () => {
  const blocked = {
    getItem: () => { throw new Error("blocked"); },
    setItem: () => { throw new Error("blocked"); },
    removeItem: () => { throw new Error("blocked"); },
  };
  assert.equal(submitKey("/blocked", "x", blocked), submitKey("/blocked", "x", blocked));

  const damaged = memory();
  damaged.setItem("ielts_eats_pending_submits_v1", "{oops");
  assert.ok(submitKey("/damaged", "x", damaged));
});
