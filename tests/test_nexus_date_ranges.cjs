"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {parseISTDay, resolveRange, filterRows, verifiedSubset, aggregateWalletDays, aggregateTradeCohorts} =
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

function walletDay(date, start, end, posted, partial=false) {
  return {
    date_ist:date, start, end_exclusive:end,
    partial, status:"verified_posted_cashflow",
    posted_net_usd:posted, gross_cashflow_usd:posted,
    fees_usd:"0", funding_usd:"0",
  };
}
test("exact decimal wallet totals cover selected IST days, not experiments", () => {
  const range=resolveRange({kind:"custom",start:"2026-12-01",end:"2026-12-02"},
    Date.parse("2026-12-05T12:00:00Z"));
  const days=[
    walletDay("2026-12-01","2026-11-30T18:30:00.000Z",
      "2026-12-01T18:30:00.000Z","0.1"),
    walletDay("2026-12-02","2026-12-01T18:30:00.000Z",
      "2026-12-02T18:30:00.000Z","0.2")];
  assert.deepEqual(aggregateWalletDays(days,range,"2026-12-05T12:00:00Z"),{
    status:"verified_posted_cashflow",posted_net_usd:"0.3",
    gross_cashflow_usd:"0.3",fees_usd:"0",funding_usd:"0",
    covered_days:2,partial:false});
  assert.equal(aggregateWalletDays([days[1]],range,"2026-12-05T12:00:00Z")
    .status,"missing_coverage");
  assert.equal(aggregateWalletDays([{...days[0],status:"unclassified_postings"},
    days[1]],range,"2026-12-05T12:00:00Z").posted_net_usd,null);
  assert.equal(aggregateWalletDays([{...days[0],posted_net_usd:"NaN"},
    days[1]],range,"2026-12-05T12:00:00Z").status,"invalid_amount");
});
test("current incomplete IST day is included but identified as partial", () => {
  const asOf="2026-12-02T12:00:00.000Z";
  const range=resolveRange({kind:"custom",start:"2026-12-01",end:"2026-12-02"},
    Date.parse(asOf));
  const rows=[
    walletDay("2026-12-01","2026-11-30T18:30:00.000Z",
      "2026-12-01T18:30:00.000Z","5"),
    walletDay("2026-12-02","2026-12-01T18:30:00.000Z",
      "2026-12-02T12:00:00.000001Z","-2",true)];
  const out=aggregateWalletDays(rows,range,asOf);
  assert.equal(out.status,"verified_posted_cashflow");
  assert.equal(out.posted_net_usd,"3");
  assert.equal(out.covered_days,2);
  assert.equal(out.partial,true);
  assert.equal(aggregateWalletDays(rows.slice(0,1),range,asOf).status,
    "missing_coverage");
});

function cohort(date, net, counts={}) {
  return {date_ist:date, recorded_attempts:counts.recorded??1,
    verified_closed_trades:counts.verified??1,
    verified_wins:counts.wins??1, verified_losses:counts.losses??0,
    unverified_or_open:counts.unknown??0, no_order:counts.noOrder??0,
    verified_subset_net_usd:net};
}
test("signed trade cohort reporting excludes experiments and sums decimals exactly",()=>{
  const now=Date.parse("2026-12-05T12:00:00Z");
  const range=resolveRange({kind:"custom",start:"2026-12-01",end:"2026-12-02"},now);
  const evidence={
    status:"complete_bounded_receipt_history",
    window_start:"2026-11-29T18:30:00Z",
    as_of:"2026-12-05T12:00:00Z",
    official_inception:"2026-11-30T18:30:00Z",
    date_basis:"fire_request_recorded_at_ist",
    is_account_net_realized_pnl:false,
    days:[cohort("2026-11-30","999"),
      cohort("2026-12-01","0.1"),
      cohort("2026-12-02","0.2"),
      cohort("2026-12-03",null,{recorded:1,verified:0,wins:0,unknown:1})]
  };
  const result=aggregateTradeCohorts(evidence,range);
  assert.equal(result.status,"complete_bounded_receipt_history");
  assert.equal(result.verifiedSubsetNetUSD,"0.3");
  assert.equal(result.verifiedTrades,2);
  assert.equal(result.verifiedWinRatePct,100);
  assert.equal(result.recordedAttempts,2);
  assert.equal(result.dateBasis,"fire_request_recorded_at_ist");
  const beyond=resolveRange({kind:"custom",start:"2026-11-30",end:"2026-12-05"},now);
  assert.equal(beyond.startIST,"2026-12-01");
  assert.equal(aggregateTradeCohorts({...evidence,window_start:"2026-12-02T00:00:00Z"},
    range).status,"missing_coverage");
  assert.equal(aggregateTradeCohorts({...evidence,status:"incomplete_receipt_history"},
    range).verifiedSubsetNetUSD,null);
  assert.equal(aggregateTradeCohorts({...evidence,
    days:[cohort("2026-12-01","5"),cohort("2026-12-01","7")]},
    range).status,"invalid_cohort");
});
test("unknown and no-order FIRE requests are not fabricated as wins",()=>{
  const range=resolveRange({kind:"custom",start:"2026-12-01",end:"2026-12-01"},
    Date.parse("2026-12-05T12:00:00Z"));
  const evidence={status:"complete_bounded_receipt_history",
    window_start:"2026-11-30T18:30:00Z",as_of:"2026-12-05T12:00:00Z",
    official_inception:"2026-11-30T18:30:00Z",
    date_basis:"fire_request_recorded_at_ist",
    is_account_net_realized_pnl:false,
    days:[cohort("2026-12-01",null,
      {recorded:2,verified:0,wins:0,unknown:1,noOrder:1})]};
  const result=aggregateTradeCohorts(evidence,range);
  assert.equal(result.recordedAttempts,2);
  assert.equal(result.verifiedTrades,0);
  assert.equal(result.unverifiedOrOpen,1);
  assert.equal(result.noOrder,1);
  assert.equal(result.verifiedSubsetNetUSD,null);
  assert.equal(result.verifiedWinRatePct,null);
  assert.equal(aggregateTradeCohorts({...evidence,
    days:[cohort("2026-12-01","9",
      {recorded:1,verified:0,wins:0,unknown:1})]},
    range).status,"invalid_cohort");
});
