// Runs before `npm run start`: builds the app when it has to be built.
import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { buildReason } from "./build-reason.mjs";

const webDir = dirname(dirname(fileURLToPath(import.meta.url)));
const reason = buildReason(webDir);
if (reason) {
  console.log(`Building the app (${reason}). This takes about a minute...`);
  const next = join(webDir, "node_modules", "next", "dist", "bin", "next");
  const { status } = spawnSync(process.execPath, [next, "build"], { cwd: webDir, stdio: "inherit" });
  if (status !== 0) {
    console.error("The build failed. Run `npm install` in apps/web and try again.");
    process.exit(1);
  }
}
