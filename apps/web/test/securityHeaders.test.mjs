import assert from "node:assert/strict";
import { test } from "node:test";
import config from "../next.config.ts";

test("pages may only load their own files and talk to the local API", async () => {
  const [{ headers }] = await config.headers();
  const policy = headers.find((h) => h.key === "Content-Security-Policy").value;
  const rule = Object.fromEntries(policy.split(";").map((part) => [part.trim().split(" ")[0], part.trim()]));
  assert.equal(rule["default-src"], "default-src 'self'");
  assert.ok(rule["script-src"] && !rule["script-src"].includes("unsafe-eval") && !rule["script-src"].includes("http"));
  assert.equal(rule["connect-src"], "connect-src 'self' http://127.0.0.1:8000");
  assert.ok(rule["media-src"].includes("http://127.0.0.1:8000"));
  assert.equal(rule["frame-ancestors"], "frame-ancestors 'none'");
});
