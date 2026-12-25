// Gives each piece of submitted work one key until the API confirms it is saved. If the reply is lost and the
// learner submits again, even after a reload, the API sees the same key and does not save a second attempt.

type KeyStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type Pending = Record<string, { key: string; at: number }>;

const STORE = "ielts_eats_pending_submits_v1";
const KEEP_MS = 24 * 60 * 60 * 1000;

// Used when browser storage is blocked.
let fallback: Pending = {};

function load(storage?: KeyStorage): Pending {
  try {
    const saved = JSON.parse((storage ?? window.localStorage).getItem(STORE) ?? "{}");
    return { ...fallback, ...(saved && typeof saved === "object" ? saved : {}) };
  } catch {
    return { ...fallback };
  }
}

function save(pending: Pending, storage?: KeyStorage): void {
  try {
    const target = storage ?? window.localStorage;
    if (Object.keys(pending).length) target.setItem(STORE, JSON.stringify(pending));
    else target.removeItem(STORE);
    fallback = {};
  } catch {
    fallback = pending;
  }
}

// 53-bit hash (cyrb53), so essays are not copied into storage.
function hash(text: string): string {
  let a = 0xdeadbeef;
  let b = 0x41c6ce57;
  for (let i = 0; i < text.length; i++) {
    const c = text.charCodeAt(i);
    a = Math.imul(a ^ c, 2654435761);
    b = Math.imul(b ^ c, 1597334677);
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
  return (4294967296 * (2097151 & b) + (a >>> 0)).toString(36);
}

const workId = (path: string, work: unknown) => `${path}#${hash(JSON.stringify(work))}`;

// crypto.randomUUID is missing on plain-http addresses other than localhost; getRandomValues is not.
const newKey = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) => n.toString(16).padStart(2, "0")).join("");

/** `work` is what the learner did. Leave out anything that changes between tries, such as time spent. */
export function submitKey(path: string, work: unknown, storage?: KeyStorage, now = Date.now()): string {
  const id = workId(path, work);
  const pending = Object.fromEntries(Object.entries(load(storage)).filter(([, p]) => now - p.at < KEEP_MS));
  pending[id] ??= { key: newKey(), at: now };
  save(pending, storage);
  return pending[id].key;
}

export function forgetSubmitKey(path: string, work: unknown, storage?: KeyStorage): void {
  const pending = load(storage);
  delete pending[workId(path, work)];
  save(pending, storage);
}
