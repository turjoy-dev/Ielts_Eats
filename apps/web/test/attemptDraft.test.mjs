import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import {
  attemptToReopen,
  clearAttempt,
  lastAttempt,
  lastSpeakingTopic,
  loadAttempt,
  loadSpeaking,
  resumeSeconds,
  saveAttempt,
  saveSpeaking,
} from "../src/lib/attemptDraft.ts";

function memoryStorage() {
  const map = new Map();
  return {
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
}

const attempt = (over = {}) => ({
  mode: "full",
  part: 0,
  answers: { 1: "TRUE" },
  flagged: {},
  secondsLeft: 1500,
  ...over,
});

let store;
beforeEach(() => {
  store = memoryStorage();
});

test("a saved attempt comes back as it was", () => {
  saveAttempt("reading", 7, attempt({ flagged: { 3: true } }), store);
  assert.deepEqual(loadAttempt("reading", 7, store), attempt({ flagged: { 3: true } }));
});

test("reading and listening attempts do not overwrite each other", () => {
  saveAttempt("reading", 7, attempt(), store);
  assert.equal(loadAttempt("listening", 7, store), null);
});

test("the open test is remembered, even before anything is answered", () => {
  saveAttempt("reading", 7, attempt(), store);
  saveAttempt("reading", 9, attempt({ mode: "part", part: 2, answers: {} }), store);

  assert.deepEqual(lastAttempt("reading", store), { testId: 9, mode: "part", part: 2 });
  assert.equal(loadAttempt("reading", 9, store), null);
  assert.ok(loadAttempt("reading", 7, store), "the other test keeps its draft");
});

test("a finished listening part is kept even with no answers", () => {
  saveAttempt("listening", 2, attempt({ answers: {}, playedParts: { 1: true } }), store);
  assert.deepEqual(loadAttempt("listening", 2, store).playedParts, { 1: true });
});

test("clearing removes the draft and forgets the open test", () => {
  saveAttempt("reading", 7, attempt(), store);
  clearAttempt("reading", 7, store);

  assert.equal(loadAttempt("reading", 7, store), null);
  assert.equal(lastAttempt("reading", store), null);
});

test("the clock resumes only in the same mode and part", () => {
  const draft = attempt({ mode: "part", part: 1, secondsLeft: 420 });

  assert.equal(resumeSeconds(draft, "part", 1, 1200), 420);
  assert.equal(resumeSeconds(draft, "part", 2, 1200), 1200);
  assert.equal(resumeSeconds(draft, "full", 1, 3600), 3600);
  assert.equal(resumeSeconds(null, "full", 0, 3600), 3600);
});

test("damaged or unavailable storage never throws", () => {
  store.setItem("ielts_eats_attempt_v1_reading_7", "{not json");
  store.setItem("ielts_eats_attempt_v1_reading_last", '{"testId":"x"}');
  assert.equal(loadAttempt("reading", 7, store), null);
  assert.equal(lastAttempt("reading", store), null);

  const broken = {
    getItem: () => {
      throw new Error("blocked");
    },
    setItem: () => {
      throw new Error("full");
    },
    removeItem: () => {
      throw new Error("blocked");
    },
  };
  assert.doesNotThrow(() => saveAttempt("reading", 7, attempt(), broken));
  assert.doesNotThrow(() => clearAttempt("reading", 7, broken));
  assert.equal(loadAttempt("reading", 7, broken), null);
});

test("passage notes come back, even when nothing is answered yet", () => {
  saveAttempt("reading", 7, attempt({ answers: {}, notes: { p1: "paragraph C: dates" } }), store);
  assert.deepEqual(loadAttempt("reading", 7, store).notes, { p1: "paragraph C: dates" });
});

const speaking = (over = {}) => ({ answers: { "2-1": "I moved to Dhaka" }, notes: "", part: 2, question: 1, ...over });

test("an unsent speaking answer comes back with its question", () => {
  saveSpeaking(4, speaking({ notes: "keywords" }), store);
  assert.deepEqual(loadSpeaking(4, store), speaking({ notes: "keywords" }));
  assert.equal(lastSpeakingTopic(store), 4);
  assert.equal(loadSpeaking(5, store), null);
});

test("a speaking set with nothing written is not kept", () => {
  saveSpeaking(4, speaking(), store);
  saveSpeaking(4, speaking({ answers: { "2-1": "  " } }), store);
  assert.equal(loadSpeaking(4, store), null);
  assert.equal(lastSpeakingTopic(store), null);
});

test("looking at an empty set does not forget the one with an unsent answer", () => {
  saveSpeaking(4, speaking(), store);
  saveSpeaking(9, speaking({ answers: {} }), store);
  assert.equal(lastSpeakingTopic(store), 4);
});

test("damaged speaking drafts are ignored", () => {
  store.setItem("ielts_eats_speaking_v1_4", '{"answers":null}');
  assert.equal(loadSpeaking(4, store), null);
  store.setItem("ielts_eats_speaking_v1_4", '{"answers":{},"notes":"x","part":7,"question":0}');
  assert.equal(loadSpeaking(4, store), null);
});

test("reloading a full test returns to the passage that was open", () => {
  saveAttempt("reading", 7, attempt({ part: 2 }), store);
  const at = (address) => attemptToReopen("reading", new URLSearchParams(address), store);
  assert.equal(at("").part, 2);
  assert.equal(at("pool=full_mock&testId=7&mode=full").part, 2);
  assert.equal(at("pool=full_mock&testId=8&mode=full"), null); // another test
  assert.equal(at("testId=7&mode=part&passage=1"), null); // the address says where to go
});
