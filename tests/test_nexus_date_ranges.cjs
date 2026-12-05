"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {parseISTDay, resolveRange, filterRows, verifiedSubset} =
  require("../src/tradebot/dashboard_static/nexus-date-ranges.js");

test("IST midnight aligns with UTC previous day 18:30", () => {
  assert.equal(new Date(parseISTDay("2026-12-01")).toISOString(),
    "2026-11-30T18:30:00.000Z");
});
test("invalid calendar days are rejected", () => {
  for (const value of ["2026-02-29", "2026-13-01", "01-12-2026", "2026-12-00"])
    assert.throws(() => parseISTDay(value), RangeError);
});
test("7-day range clips at December 1 baseline", () => {
  const range = resolveRange({kind:"7d"}, Date.parse("2026-12-05T06:30:00Z"));
  assert.equal(range.startIST, "2026-12-01");
  assert.equal(range.endIST, "2026-12-05");
  assert.equal(range.endExclusiveUTC, "2026-12-05T18:30:00.000Z");
});
test("30-day range clips at baseline", () => {
  const range = resolveRange({kind:"30d"}, Date.parse("2026-12-05T06:30:00Z"));
  assert.equal(range.startIST, "2026-12-01");
});
test("custom date range includes last IST day, excludes following midnight", () => {
  const range = resolveRange({kind:"custom",start:"2026-12-01",end:"2026-12-03"},
    Date.parse("2026-12-05T06:30:00Z"));
  const rows = [
    {time:"2026-11-30T18:29:59.999Z"},
    {time:"2026-11-30T18:30:00Z"},
    {time:"2026-12-03T18:29:59.999Z"},
    {time:"2026-12-03T18:30:00Z"},
    {time:"invalid"}
  ];
  assert.deepEqual(filterRows(rows,range),[rows[1],rows[2]]);
});
test("future and inverted ranges are rejected", () => {
  const now = Date.parse("2026-12-05T06:30:00Z");
  assert.throws(()=>resolveRange({kind:"custom",start:"2026-12-06",end:"2026-12-07"},now));
  assert.throws(()=>resolveRange({kind:"custom",start:"2026-12-04",end:"2026-12-02"},now));
});
test("verified profitability excludes unverified, missing and nonfinite values", () => {
  const rows = [
    {is_net_realized_pnl:true,reconciliation_status:"broker_reconciled",net_realized_pnl_usd:"12.5"},
    {is_net_realized_pnl:true,reconciliation_status:"broker_reconciled",net_realized_pnl_usd:"-2.5"},
    {is_net_realized_pnl:true,reconciliation_status:"broker_reconciled",net_realized_pnl_usd:null},
    {is_net_realized_pnl:true,reconciliation_status:"broker_reconciled",net_realized_pnl_usd:"NaN"},
    {is_net_realized_pnl:false,reconciliation_status:"broker_reconciled",net_realized_pnl_usd:500}
  ];
  assert.deepEqual(verifiedSubset(rows),{verifiedTrades:2,netUSD:10,winRatePct:50,unverifiedRows:3});
});
test("empty evidence produces unknown P&L, not zero", () => {
  assert.deepEqual(verifiedSubset([]),{verifiedTrades:0,netUSD:null,winRatePct:null,unverifiedRows:0});
});
