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
  // Currency is aggregated as exact 18-place fixed-point integers.
  // Never add JS floats to produce broker-reported accounting totals.
  const USD_SCALE = 10n ** 18n;
  function signedUSD(value) {
    if (typeof value !== "string" || !/^[+-]?\d+(?:\.\d{1,18})?$/.test(value))
      throw new RangeError("Invalid signed wallet amount");
    const sign = value[0] === "-" ? -1n : 1n;
    const body = /^[+-]/.test(value) ? value.slice(1) : value;
    const [whole, fractional = ""] = body.split(".");
    return sign * (BigInt(whole) * USD_SCALE +
      BigInt(fractional.padEnd(18, "0")));
  }
  function usdString(value) {
    const minus = value < 0n ? "-" : "";
    const abs = value < 0n ? -value : value;
    const fractional = (abs % USD_SCALE).toString().padStart(18, "0")
      .replace(/0+$/, "");
    return minus + (abs / USD_SCALE).toString() +
      (fractional ? "." + fractional : "");
  }
  function aggregateWalletDays(days, range, asOf) {
    const withheld = (status) => Object.freeze({
      status, posted_net_usd:null, gross_cashflow_usd:null,
      fees_usd:null, funding_usd:null, covered_days:0, partial:false
    });
    if (!Array.isArray(days) || !range) return withheld("missing_coverage");
    const start = Date.parse(range.startUTC), end = Date.parse(range.endExclusiveUTC);
    const signedEnd = Date.parse(asOf);
    if (![start, end, signedEnd].every(Number.isFinite) ||
        start >= end || start > signedEnd) return withheld("missing_coverage");
    const cutoff = Math.min(end, signedEnd + 1);
    let cursor = start;
    const selected = [];
    for (const day of days) {
      const begin = Date.parse(day?.start), finish = Date.parse(day?.end_exclusive);
      if (!Number.isFinite(begin) || !Number.isFinite(finish))
        return withheld("missing_coverage");
      if (begin < start || begin >= cutoff) continue;
      const target = Math.min(begin + DAY, cutoff);
      // The broker timestamp may contain sub-millisecond microseconds;
      // JS Date parsing truncates those, hence a 1 ms tolerance.
      if (begin !== cursor || Math.abs(finish - target) > 1 ||
          Boolean(day.partial) !== (target < begin + DAY))
        return withheld("missing_coverage");
      selected.push(day);
      cursor = target;
    }
    if (cursor !== cutoff || !selected.length)
      return withheld("missing_coverage");
    if (selected.some(day => day.status !== "verified_posted_cashflow"))
      return withheld("unclassified_postings");
    const columns = ["posted_net_usd","gross_cashflow_usd",
      "fees_usd","funding_usd"];
    try {
      const totals = Object.fromEntries(columns.map(key => [key,
        usdString(selected.reduce((value, day) =>
          value + signedUSD(day[key]), 0n))]));
      return Object.freeze({status:"verified_posted_cashflow",
        ...totals, covered_days:selected.length,
        partial:cutoff < end});
    } catch (_) {
      return withheld("invalid_amount");
    }
  }
  function aggregateTradeCohorts(cohorts, range) {
    const unavailable = (status) => Object.freeze({
      status, verifiedTrades:null, recordedAttempts:null,
      unverifiedOrOpen:null, noOrder:null, verifiedWins:null,
      verifiedLosses:null, verifiedSubsetNetUSD:null, verifiedWinRatePct:null
    });
    if (cohorts?.status !== "complete_bounded_receipt_history" ||
        cohorts?.date_basis !== "fire_request_recorded_at_ist" ||
        cohorts?.is_account_net_realized_pnl !== false ||
        !Array.isArray(cohorts.days)) return unavailable("unverified_coverage");
    const start = Date.parse(range?.startUTC);
    const end = Date.parse(range?.endExclusiveUTC);
    const evidenceStart = Date.parse(cohorts.window_start);
    const evidenceEnd = Date.parse(cohorts.as_of);
    if (![start,end,evidenceStart,evidenceEnd].every(Number.isFinite) ||
        start < Math.max(evidenceStart, BASELINE) ||
        start > evidenceEnd || end <= start ||
        !Number.isFinite(Date.parse(cohorts.official_inception)) ||
        Date.parse(cohorts.official_inception) !== BASELINE)
      return unavailable("missing_coverage");
    const cutoff = Math.min(end, evidenceEnd+1);
    let recorded = 0, verified = 0, unknown = 0, noOrder = 0;
    let wins = 0, losses = 0, total = 0n;
    const seen = new Set();
    try {
      for (const day of cohorts.days) {
        const label = day.date_ist;
        const utc = parseISTDay(label);
        if (seen.has(label)) return unavailable("invalid_cohort");
        seen.add(label);
        if (utc < start || utc >= cutoff) continue;
        const counts = ["recorded_attempts", "verified_closed_trades",
          "verified_wins", "verified_losses", "unverified_or_open",
          "no_order"].map(key=>day[key]);
        if (counts.some(x=>!Number.isSafeInteger(x)||x<0))
          return unavailable("invalid_cohort");
        const [attempts,closed,w,l,u,n] = counts;
        if (closed + u + n !== attempts || w + l > closed)
          return unavailable("invalid_cohort");
        recorded += attempts; verified += closed; wins += w;
        losses += l; unknown += u; noOrder += n;
        if (closed > 0) total += signedUSD(day.verified_subset_net_usd);
        else if (day.verified_subset_net_usd !== null)
          return unavailable("invalid_cohort");
      }
    } catch (_) {
      return unavailable("invalid_cohort");
    }
    return Object.freeze({
      status:"complete_bounded_receipt_history",
      recordedAttempts:recorded, verifiedTrades:verified,
      unverifiedOrOpen:unknown, noOrder, verifiedWins:wins,
      verifiedLosses:losses,
      verifiedSubsetNetUSD:verified?usdString(total):null,
      verifiedWinRatePct:verified?100*wins/verified:null,
      partial:cutoff<end,
      dateBasis:"fire_request_recorded_at_ist"
    });
  }
  return Object.freeze({parseISTDay, dayLabel, resolveRange, filterRows, verifiedSubset, aggregateWalletDays, aggregateTradeCohorts});
});
