/** How long the app waits for the API before giving up. */
const ORDINARY = 30_000;
// Longer than the server's own AI deadline, twice over: a pair of essays is graded one after the other.
const SLOW = 400_000;

const SLOW_POSTS =
  /^\/api\/(writing\/evaluate|speaking\/sessions\/\d+\/(turns|audio-turn)|settings\/ai\/test|planner\/(generate|checkpoint)|vocab-course\/(day\/\d+\/cloze\/generate|paragraph)|listening\/\d+\/part\/\d+\/audio-manifest|factory\/|vocab\/active-check|backup\/)/;

export function timeoutFor(path: string, method = "GET"): number {
  if (method.toUpperCase() === "GET") return path.startsWith("/api/backup/") ? SLOW : ORDINARY;
  return SLOW_POSTS.test(path) ? SLOW : ORDINARY;
}
