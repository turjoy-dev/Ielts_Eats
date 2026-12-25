// The API stores times in UTC; show them on the learner's own calendar date (YYYY-MM-DD).
export function localDay(timestamp: string | null | undefined): string {
  if (!timestamp) return "";
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(timestamp);
  const moment = new Date(hasZone ? timestamp : `${timestamp}Z`);
  if (Number.isNaN(moment.getTime())) return "";
  const two = (n: number) => String(n).padStart(2, "0");
  return `${moment.getFullYear()}-${two(moment.getMonth() + 1)}-${two(moment.getDate())}`;
}
