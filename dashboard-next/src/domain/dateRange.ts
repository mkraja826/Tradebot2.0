export type Preset = 'today' | '7d' | '30d' | 'custom' | 'since-launch';
export type DateRange = { start: number; endExclusive: number };
const DAY = 86400000;
const IST = 19800000;
export const LAUNCH = Date.UTC(2026, 11, 1) - IST;
function dayStart(now: number): number {
  return Math.floor((now + IST) / DAY) * DAY - IST;
}
function parseDay(value: string): number {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) throw new Error('Invalid date');
  const time = Date.parse(value + 'T00:00:00+05:30');
  if (!Number.isFinite(time) || new Date(time + IST).toISOString().slice(0,10) !== value) throw new Error('Invalid date');
  return time;
}
export function resolveRange(preset: Preset, now = Date.now(), custom?: {from: string; to: string}): DateRange {
  const today = dayStart(now);
  const endExclusive = today + DAY;
  if (preset === 'custom') {
    if (!custom) throw new Error('Select both dates');
    const start = parseDay(custom.from);
    const end = parseDay(custom.to) + DAY;
    if (start < LAUNCH || start >= end || end > endExclusive) throw new Error('Invalid date range');
    return {start, endExclusive: end};
  }
  return {start: Math.max(LAUNCH, preset === 'since-launch' ? LAUNCH : today - (preset === 'today' ? 0 : preset === '7d' ? 6 : 29) * DAY), endExclusive};
}
export function inRange(timestamp: number, range: DateRange): boolean {
  return Number.isFinite(timestamp) && timestamp >= range.start && timestamp < range.endExclusive;
}
