// Keeps an unfinished Reading, Listening or Speaking attempt in the browser so a reload does not lose it.
// The clock is stored as seconds remaining, so it stands still while the page is closed.

export type AttemptModule = "reading" | "listening";

export interface AttemptDraft {
  mode: "full" | "part";
  part: number;
  answers: Record<string, string>;
  flagged: Record<number, boolean>;
  secondsLeft: number;
  /** Reading only: notes by passage id. */
  notes?: Record<string, string>;
  /** Listening only. */
  playedParts?: Record<number, boolean>;
  inFinalReview?: boolean;
  reviewSecondsLeft?: number;
}

export interface OpenAttempt {
  testId: number;
  mode: "full" | "part";
  part: number;
}

type DraftStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

const PREFIX = "ielts_eats_attempt_v1_";
const draftKey = (module: AttemptModule, testId: number) => `${PREFIX}${module}_${testId}`;
const openKey = (module: AttemptModule) => `${PREFIX}${module}_last`;

// Reading `window.localStorage` itself can throw when storage is blocked, so it is looked up lazily.
function quietly<T>(storage: DraftStorage | undefined, action: (s: DraftStorage) => T, fallback: T): T {
  try {
    return action(storage ?? window.localStorage);
  } catch {
    return fallback;
  }
}

const read = (module: AttemptModule, key: string, storage?: DraftStorage) =>
  quietly(storage, (s) => JSON.parse(s.getItem(key) ?? "null"), null);

const hasWork = (d: AttemptDraft) =>
  Object.values(d.answers).some((a) => a.trim()) ||
  Object.values(d.flagged).some(Boolean) ||
  Object.values(d.notes ?? {}).some((n) => n.trim()) ||
  Object.values(d.playedParts ?? {}).some(Boolean);

export function saveAttempt(module: AttemptModule, testId: number, draft: AttemptDraft, storage?: DraftStorage): void {
  quietly(
    storage,
    (s) => {
      s.setItem(openKey(module), JSON.stringify({ testId, mode: draft.mode, part: draft.part }));
      if (hasWork(draft)) s.setItem(draftKey(module, testId), JSON.stringify(draft));
      else s.removeItem(draftKey(module, testId));
    },
    undefined
  );
}

export function loadAttempt(module: AttemptModule, testId: number, storage?: DraftStorage): AttemptDraft | null {
  const d = read(module, draftKey(module, testId), storage);
  return d && typeof d.answers === "object" && typeof d.secondsLeft === "number" ? (d as AttemptDraft) : null;
}

export function lastAttempt(module: AttemptModule, storage?: DraftStorage): OpenAttempt | null {
  const o = read(module, openKey(module), storage);
  return o && Number.isInteger(o.testId) ? (o as OpenAttempt) : null;
}

/**
 * The saved place to go back to for this address: the last one on a plain visit, or when the address
 * names that same sitting without saying which passage or part (as it does during a full test).
 */
export function attemptToReopen(module: AttemptModule, address: URLSearchParams, storage?: DraftStorage): OpenAttempt | null {
  const saved = lastAttempt(module, storage);
  const partKey = module === "reading" ? "passage" : "part";
  if (!["pool", "testId", "mockNumber", "mode", partKey].some((k) => address.has(k))) return saved;
  const same =
    !address.has(partKey) && Number(address.get("testId")) === saved?.testId && address.get("mode") === saved?.mode;
  return same ? saved : null;
}

export function clearAttempt(module: AttemptModule, testId: number, storage?: DraftStorage): void {
  quietly(
    storage,
    (s) => {
      s.removeItem(draftKey(module, testId));
      if (lastAttempt(module, s)?.testId === testId) s.removeItem(openKey(module));
    },
    undefined
  );
}

export function resumeSeconds(draft: AttemptDraft | null, mode: "full" | "part", part: number, fullSeconds: number): number {
  const sameClock = draft && draft.mode === mode && (mode === "full" || draft.part === part);
  return sameClock ? draft.secondsLeft : fullSeconds;
}

/** Unsent Speaking answers of one topic, and the question that was open. */
export interface SpeakingDraft {
  /** Answer by question, keyed "part-question". */
  answers: Record<string, string>;
  /** Part 2 preparation notes. */
  notes: string;
  /** Time spent speaking each answer, keyed like `answers`. */
  seconds?: Record<string, number>;
  part: 1 | 2 | 3;
  question: number;
}

const SPEAKING_PREFIX = "ielts_eats_speaking_v1_";
const SPEAKING_LAST = `${SPEAKING_PREFIX}last`;

export const hasSpeakingWork = (d: SpeakingDraft) =>
  Boolean(d.notes.trim()) || Object.values(d.answers).some((a) => a.trim());

export function saveSpeaking(topicId: number, draft: SpeakingDraft, storage?: DraftStorage): void {
  quietly(
    storage,
    (s) => {
      if (hasSpeakingWork(draft)) {
        s.setItem(`${SPEAKING_PREFIX}${topicId}`, JSON.stringify(draft));
        s.setItem(SPEAKING_LAST, String(topicId));
      } else {
        s.removeItem(`${SPEAKING_PREFIX}${topicId}`);
        if (s.getItem(SPEAKING_LAST) === String(topicId)) s.removeItem(SPEAKING_LAST);
      }
    },
    undefined
  );
}

export function loadSpeaking(topicId: number, storage?: DraftStorage): SpeakingDraft | null {
  const d = quietly(storage, (s) => JSON.parse(s.getItem(`${SPEAKING_PREFIX}${topicId}`) ?? "null"), null);
  const usable =
    d && d.answers && typeof d.answers === "object" && typeof d.notes === "string" &&
    [1, 2, 3].includes(d.part) && Number.isInteger(d.question) && d.question >= 0;
  return usable ? (d as SpeakingDraft) : null;
}

export function lastSpeakingTopic(storage?: DraftStorage): number | null {
  const id = Number(quietly(storage, (s) => s.getItem(SPEAKING_LAST), null));
  return Number.isInteger(id) && id > 0 ? id : null;
}
