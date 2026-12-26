import assert from "node:assert/strict";
import { test } from "node:test";
import { timeoutFor } from "../src/lib/requestTimeout.ts";

test("ordinary requests give up after half a minute", () => {
  assert.equal(timeoutFor("/api/writing/mocks"), 30_000);
  assert.equal(timeoutFor("/api/planner/tasks/4/toggle", "POST"), 30_000);
});

test("AI grading and slow jobs are given longer than the server's own deadline", () => {
  for (const path of [
    "/api/writing/evaluate",
    "/api/writing/evaluate-pair",
    "/api/speaking/sessions/3/turns",
    "/api/settings/ai/test-chain",
    "/api/planner/generate-phased-plan",
    "/api/vocab-course/day/2/cloze/generate",
    "/api/listening/1/part/2/audio-manifest",
    "/api/factory/build-from-open-source",
    "/api/backup/restore",
  ]) {
    assert.ok(timeoutFor(path, "POST") >= 400_000, path);
  }
});

test("checking a sentence with the AI gets the long wait too", () => {
  assert.ok(timeoutFor("/api/vocab/active-check", "POST") >= 400_000);
});
