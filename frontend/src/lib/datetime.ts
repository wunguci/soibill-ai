/** "14:02:11 · 29/11/2026" from an ISO time with an offset, read as written (no time zone conversion).
 * Anything that is not in that shape is returned unchanged. */
export function formatDateTime(value: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/.exec(value);
  if (!m) return value;
  const time = m[6] ? `${m[4]}:${m[5]}:${m[6]}` : `${m[4]}:${m[5]}`;
  return `${time} · ${m[3]}/${m[2]}/${m[1]}`;
}
