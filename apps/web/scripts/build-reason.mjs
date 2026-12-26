// Tells whether the app has to be built again: there is no build yet, or the code is newer than the build.
import { readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const SOURCES = [
  "src",
  "public",
  "package.json",
  "package-lock.json",
  "next.config.ts",
  "postcss.config.mjs",
  "tsconfig.json",
  ".env",
  ".env.local",
  ".env.production",
];

const modified = (path) => statSync(path, { throwIfNoEntry: false })?.mtimeMs ?? null;

/** First path changed after `since`. A folder counts too: its time changes when a file in it is deleted. */
function changedSince(path, since) {
  const stat = statSync(path, { throwIfNoEntry: false });
  if (!stat) return null;
  if (stat.mtimeMs > since) return path;
  if (!stat.isDirectory()) return null;
  for (const name of readdirSync(path)) {
    const found = changedSince(join(path, name), since);
    if (found) return found;
  }
  return null;
}

/** Why a build is needed, or null when the current one is up to date. */
export function buildReason(webDir) {
  const built = modified(join(webDir, ".next", "BUILD_ID"));
  if (built === null) return "first start";
  for (const source of SOURCES) {
    const changed = changedSince(join(webDir, source), built);
    if (changed) return `${relative(webDir, changed)} changed`;
  }
  return null;
}
