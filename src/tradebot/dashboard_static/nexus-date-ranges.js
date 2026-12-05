"use strict";
/* NexusTrade date-range helpers. Pure, presentation-only, no broker calls. */
(function(root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.NexusTradeDateRanges = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function() {
  const DAY = 86400000;
  const IST_OFFSET = 330 * 60000;
  const BASELINE = Date.parse("2026-11-30T18:30:00.000Z"); // Dec 1, 00:00 IST
  function validDate(date) {
    return date instanceof Date && Number.isFinite(date.getTime());
  }
  function parseISTDay(value) {
    if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value))
      throw new RangeError("Expected YYYY-MM-DD");
    const [year, month, day] = value.split("-").map(Number);
    const utc = Date.UTC(year, month - 1, day);
    const date = new Date(utc);
    if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 ||
        date.getUTCDate() !== day) throw new RangeError("Invalid calendar day");
    return utc - IST_OFFSET;
  }
  function dayLabel(instant) {
    const date = new Date(instant + IST_OFFSET);
    if (!validDate(date)) throw new RangeError("Invalid timestamp");
    return date.toISOString().slice(0, 10);
  }
  function resolveRange(selection, now = Date.now()) {
    if (!Number.isFinite(now)) throw new RangeError("Invalid current time");
    const todayStart = parseISTDay(dayLabel(now));
    let start, endExclusive;
    if (selection.kind === "7d" || selection.kind === "30d") {
      const days = selection.kind === "7d" ? 7 : 30;
      start = todayStart - (days - 1) * DAY;
      endExclusive = todayStart + DAY;
    } else if (selection.kind === "custom") {
      start = parseISTDay(selection.start);
      endExclusive = parseISTDay(selection.end) + DAY;
    } else throw new RangeError("Unsupported date range");
    if (start >= endExclusive || endExclusive > todayStart + DAY)
      throw new RangeError("Invalid or future date range");
    // History before the agreed analytics baseline is not included.
    start = Math.max(start, BASELINE);
    if (start >= endExclusive) throw new RangeError("Range precedes analytics baseline");
    return Object.freeze({startUTC: new Date(start).toISOString(),
      endExclusiveUTC: new Date(endExclusive).toISOString(),
      startIST: dayLabel(start), endIST: dayLabel(endExclusive - 1),
      timezone: "Asia/Kolkata"});
  }
  function filterRows(rows, range) {
    if (!Array.isArray(rows)) throw new TypeError("Expected rows");
    const start = Date.parse(range.startUTC), end = Date.parse(range.endExclusiveUTC);
    return rows.filter(row => {
      const stamp = typeof row?.time === "string" ? Date.parse(row.time) : NaN;
      return Number.isFinite(stamp) && stamp >= start && stamp < end;
    });
  }
  function verifiedSubset(rows) {
    const verified = rows.filter(row => row?.is_net_realized_pnl === true &&
      row.reconciliation_status === "broker_reconciled" &&
      row.net_realized_pnl_usd !== null && row.net_realized_pnl_usd !== undefined &&
      row.net_realized_pnl_usd !== "" &&
      Number.isFinite(Number(row.net_realized_pnl_usd)));
    const total = verified.reduce((sum, row) => sum + Number(row.net_realized_pnl_usd), 0);
    const wins = verified.filter(row => Number(row.net_realized_pnl_usd) > 0).length;
    return {verifiedTrades: verified.length, netUSD: verified.length ? total : null,
      winRatePct: verified.length ? 100 * wins / verified.length : null,
      unverifiedRows: rows.length - verified.length};
  }
  return Object.freeze({parseISTDay, dayLabel, resolveRange, filterRows, verifiedSubset});
});
