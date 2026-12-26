import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, test } from "node:test";
import { buildReason } from "../scripts/build-reason.mjs";

const at = (path, seconds) => utimesSync(path, seconds, seconds);
let web;

beforeEach(() => {
  web = mkdtempSync(join(tmpdir(), "ielts-web-"));
  mkdirSync(join(web, "src", "app"), { recursive: true });
  mkdirSync(join(web, ".next"));
  writeFileSync(join(web, "src", "app", "page.tsx"), "");
  writeFileSync(join(web, "package.json"), "{}");
  writeFileSync(join(web, ".next", "BUILD_ID"), "x");
  for (const p of ["src/app/page.tsx", "package.json", "src/app", "src"]) at(join(web, p), 1000);
  at(join(web, ".next", "BUILD_ID"), 2000);
});
afterEach(() => rmSync(web, { recursive: true, force: true }));

test("an up-to-date build is reused", () => {
  assert.equal(buildReason(web), null);
});

test("a fresh copy without a build is built", () => {
  rmSync(join(web, ".next"), { recursive: true });
  assert.match(buildReason(web), /first/i);
});

test("a changed file means a new build", () => {
  at(join(web, "src", "app", "page.tsx"), 3000);
  assert.match(buildReason(web), /page\.tsx/);
});

test("a deleted file or a changed package list means a new build", () => {
  at(join(web, "src", "app"), 3000);
  assert.ok(buildReason(web));
  at(join(web, "src", "app"), 1000);
  at(join(web, "package.json"), 3000);
  assert.ok(buildReason(web));
});
