import assert from "node:assert/strict";
import { test } from "node:test";

process.env.TZ = "Asia/Dhaka";
const { localDay } = await import("../src/lib/localDay.ts");

test("a UTC timestamp is shown on the learner's date", () => {
  assert.equal(localDay("2026-05-04T20:00:00+00:00"), "2026-05-05");
  assert.equal(localDay("2026-05-04T20:00:00Z"), "2026-05-05");
});

test("a timestamp without a zone is UTC, as the API stores it", () => {
  assert.equal(localDay("2026-05-04T20:00:00.123456"), "2026-05-05");
});

test("missing or unreadable values give an empty string", () => {
  assert.equal(localDay(undefined), "");
  assert.equal(localDay("soon"), "");
});
