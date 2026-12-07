// Read-only projection of the existing sanitized_vm_health response.
// Does not establish artifact trust, readiness or authorization.
const units = [
  ['recover-btc-v3-demo.service', 'BTC demo'],
  ['recover-gold-v2-mark-demo.service', 'Gold demo'],
  ['recover-options-monitor.service', 'Options monitor'],
  ['recover-options-unified.service', 'Options unified'],
] as const;
const states = new Set(['running','scheduled','inactive','failed','activating','deactivating','reloading','unknown']);
const obj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
function pct(v: unknown): number | null {
  if (!obj(v)) return null;
  const n = v.used_percent;
  return typeof n === 'number' && Number.isFinite(n) && n >= 0 && n <= 100 ? n : null;
}
export function adminHealth(raw: unknown, nowMs: number) {
  const fresh = obj(raw) && raw.source === 'sanitized_vm_health' && raw.available === true && raw.stale === false && typeof raw.generated === 'number' && Number.isFinite(raw.generated) && Number.isFinite(nowMs) && nowMs / 1000 - raw.generated >= -10 && nowMs / 1000 - raw.generated <= 130 && Array.isArray(raw.services);
  const rows: unknown[] = fresh && obj(raw) && Array.isArray(raw.services) ? raw.services : [];
  return {
    fresh,
    observedAt: fresh && obj(raw) ? raw.generated as number : null,
    disk: fresh && obj(raw) ? pct(raw.storage) : null,
    memory: fresh && obj(raw) ? pct(raw.memory) : null,
    services: units.map(([unit, label]) => {
      const matches = rows.filter((r): r is Record<string, unknown> => obj(r) && r.unit === unit);
      const state = matches.length === 1 && typeof matches[0].status === 'string' && states.has(matches[0].status) ? matches[0].status : 'unknown';
      return {unit, label, state};
    }),
    releaseEvidence: 'NOT_VERIFIED' as const,
    backupEvidence: 'NOT_VERIFIED' as const,
    authorization: 'NOT_EVALUATED' as const,
  };
}
