// Keeps an unfinished Reading or Listening attempt in the browser so a reload does not lose it.
// The clock is stored as seconds remaining, so it stands still while the page is closed.

export type AttemptModule = "reading" | "listening";

export interface AttemptDraft {
  mode: "full" | "part";
  part: number;
  answers: Record<string, string>;
  flagged: Record<number, boolean>;
  secondsLeft: number;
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
