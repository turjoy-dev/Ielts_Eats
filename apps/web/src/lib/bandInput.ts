/** A band typed by the learner, or null when it is blank or not a real IELTS band (0 to 9 in half steps). */
export function readBand(text: string): number | null {
  const trimmed = text.trim();
  if (!/^\d(\.\d+)?$/.test(trimmed)) return null;
  const band = Number(trimmed);
  return band <= 9 && Number.isInteger(band * 2) ? band : null;
}
