import assert from "node:assert/strict";
import { test } from "node:test";
import { readBand } from "../src/lib/bandInput.ts";

test("real bands are read", () => {
  assert.equal(readBand("6.5"), 6.5);
  assert.equal(readBand(" 7 "), 7);
  assert.equal(readBand("0"), 0);
  assert.equal(readBand("9.0"), 9);
});

test("a blank or impossible band is not turned into a number", () => {
  for (const text of ["", "  ", "abc", "-1", "9.5", "65", "6.3", "1e1"]) assert.equal(readBand(text), null, text);
});
