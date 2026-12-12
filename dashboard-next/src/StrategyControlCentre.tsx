import React, { useState } from "react";

export const STRATEGIES = [
  ["mark_trend_pullback", "Trend Pullback"],
  ["mark_swing_continuation", "Swing Continuation"],
  ["mark_structure_breakout", "Structure Breakout"],
  ["mark_volatility_expansion", "Volatility Compression & Expansion"],
  ["mark_vwap_mean_reversion", "VWAP Mean Reversion"],
  ["mark_opening_range_breakout", "Opening Range Breakout"],
] as const;
export type Family = typeof STRATEGIES[number][0];
export type Mode = "enabled" | "shadow" | "paused";
export type Policy = {
  version: "gold-v22-policy.1"; revision: number;
  modes: Record<Family, Mode>;
};
export type Metrics = {
  closed_episodes: number; verified: number; unknown: number;
  wins: number; losses: number; breakeven: number;
  verified_net_pnl: string | null; win_rate: string | null;
  gross_pnl: string | null; fees: string | null; funding: string | null;
  profit_factor: string | null; profit_factor_status: string;
  expectancy: string | null; maximum_drawdown: string | null;
  last_signal: {closed_at:number;direction:"LONG"|"SHORT"} | null;
};
export type Report = {
  symbol: "XAUTUSD"; environment: "demo"; currency: "USD";
  start: number; end: number;
  strategies: Record<Family | "historical_or_unknown", Metrics>;
  verified_net_pnl: string | null; warnings: string[];
  severity: "warning" | "none"; execution_effect: "none";
  mode: "executed" | "shadow";
};
export type Range = {start: number; end: number};
export type ModeRequest = {family: Family; mode: Mode; expected_revision: number};

const NEW = new Set<Family>([
  "mark_volatility_expansion", "mark_vwap_mean_reversion", "mark_opening_range_breakout",
]);
const MODES: Mode[] = ["enabled", "shadow", "paused"];
const LABEL: Record<Mode, string> = {enabled:"Enabled",shadow:"Shadow",paused:"Paused"};
const money = (x: string | null | undefined) =>
  x != null && /^-?\d+(\.\d+)?(?:[eE][+-]?\d+)?$/.test(x) && Number.isFinite(Number(x))
    ? new Intl.NumberFormat("en-US",{style:"currency",currency:"USD",maximumFractionDigits:6}).format(Number(x)) : "—";
const percent = (x: string | null | undefined) =>
  x != null && /^(?:0(?:\.\d+)?|1(?:\.0+)?)$/.test(x)
    ? (Number(x)*100).toFixed(1)+"%" : "—";

export const REPORTING_EPOCH = Date.parse("2026-12-01T00:00:00+05:30")/1000;
export function dateRange(from: string,to: string): Range | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(from) || !/^\d{4}-\d{2}-\d{2}$/.test(to)) return null;
  // Inclusive calendar dates, fixed IST (UTC+05:30), end exclusive.
  const a = Date.parse(from+"T00:00:00+05:30"), b = Date.parse(to+"T00:00:00+05:30");
  if (!Number.isFinite(a) || !Number.isFinite(b) || a>b || a/1000<REPORTING_EPOCH ||
      new Date(a+19800000).toISOString().slice(0,10)!==from ||
      new Date(b+19800000).toISOString().slice(0,10)!==to) return null;
  return {start:a/1000,end:b/1000+86400};
}
function istDay(now: number): string {
  return new Date(now*1000+19800000).toISOString().slice(0,10);
}
export function presetRange(days: number, now: number): Range {
  const startToday = Date.parse(istDay(now)+"T00:00:00+05:30")/1000;
  return {start:Math.max(REPORTING_EPOCH,startToday-(days-1)*86400),end:startToday+86400};
}

type Props = {
  policy: Policy | null; report: Report | null; range: Range;
  now: number; policyFresh: boolean; analyticsLoading?: boolean;
  analyticsError?: boolean; readOnly?: boolean; preview?: boolean;
  performanceMode?: "executed" | "shadow";
  onRange: (range: Range) => void;
  // Parent must use trusted authenticated API, then refresh confirmed policy.
  // No optimistic state update or live endpoint embedded here.
  onModeRequest?: (request: ModeRequest) => Promise<void>;
};

export function StrategyControlCentre(p: Props) {
  const [pending,setPending] = useState<Family | null>(null);
  const [error,setError] = useState<string | null>(null);
  const [from,setFrom] = useState("");
  const [to,setTo] = useState("");
  const [customError,setCustomError] = useState(false);
  const coherent = p.report?.symbol==="XAUTUSD" && p.report.environment==="demo" &&
    p.report.currency==="USD" && p.report.start===p.range.start && p.report.end===p.range.end &&
    p.report.mode===(p.performanceMode??"executed");
  const report = coherent && !p.analyticsError && !p.analyticsLoading ? p.report : null;
  const enabled = p.policy ? STRATEGIES.filter(([id])=>p.policy?.modes[id]==="enabled").length : null;
  const locked = !!(p.preview || p.readOnly || !p.policyFresh || !p.policy || !p.onModeRequest || pending);
  async function change(family:Family,mode:Mode) {
    if (locked || !p.policy || !p.onModeRequest || (NEW.has(family)&&mode==="enabled")) return;
    if(p.policy.modes[family]===mode) return;
    setPending(family);setError(null);
    try { await p.onModeRequest({family,mode,expected_revision:p.policy.revision}); }
    catch {setError("Mode update not confirmed. Refresh policy before retrying.");}
    finally {setPending(null);}
  }
  return <section aria-label="Gold strategy control centre" className="rounded-xl border border-slate-800 bg-[#07090F] p-4 text-slate-100 sm:p-6">
    <header className="mb-5">
      <p className="text-xs uppercase tracking-widest text-violet-300">NexusTrade AI · Gold V2.2 · Demo</p>
      <h2 className="mt-1 text-xl font-semibold">Strategy Control Centre</h2>
      <p className="mt-2 text-sm text-slate-400">{p.preview?"Preview only — no live connection.":!p.policyFresh?"Strategy policy unavailable or stale — controls locked.":"Confirmed policy revision "+p.policy?.revision}</p>
    </header>
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
      <div className="rounded-lg bg-[#0F1420] p-3"><p className="text-xs text-slate-400">Strategies</p><p className="text-2xl">6</p></div>
      <div className="rounded-lg bg-[#0F1420] p-3"><p className="text-xs text-slate-400">Enabled in policy</p><p className="text-2xl">{enabled??"—"}</p></div>
      <div className="col-span-2 rounded-lg bg-[#0F1420] p-3 sm:col-span-1"><p className="text-xs text-slate-400">Verified account P&amp;L · USD</p><p className="text-2xl tabular-nums">{money(report?.verified_net_pnl)}</p></div>
    </div>
    <div className="my-4 flex flex-wrap gap-2" aria-label="Reporting period">
      {[[1,"Today"],[7,"7 days"],[30,"30 days"]].map(([n,label])=>
        <button key={n} type="button" className="rounded-md border border-slate-700 px-3 py-2 text-sm" onClick={()=>p.onRange(presetRange(Number(n),p.now))}>{label}</button>)}
    </div>
    <form className="mb-4 flex flex-wrap items-end gap-2 text-sm" onSubmit={e=>{e.preventDefault();const r=dateRange(from,to);setCustomError(!r);if(r)p.onRange(r);}}>
      <label>From (IST)<input className="block rounded border border-slate-700 bg-slate-900 p-2" type="date" min="2026-12-01" value={from} onChange={e=>setFrom(e.target.value)} required/></label>
      <label>Through (IST)<input className="block rounded border border-slate-700 bg-slate-900 p-2" type="date" min="2026-12-01" value={to} onChange={e=>setTo(e.target.value)} required/></label>
      <button type="submit" className="rounded bg-violet-700 px-3 py-2">Apply</button>
      {customError&&<p role="alert" className="text-amber-300">Invalid date range.</p>}
    </form>
    {(!report || report.warnings.length>0)&&<aside role="status" className="mb-4 rounded-lg border border-amber-500/40 p-3 text-sm text-amber-300">
      <p>{p.analyticsLoading?"Loading analytics…":!report?"Analytics unavailable for this period.": "Reporting evidence warnings: "+report.warnings.length}</p>
      <p className="mt-1">Financial reporting warnings do not control autonomous execution.</p>
      {report?.warnings.length ? <details><summary>Reporting details</summary><ul>{report.warnings.map((w,i)=><li key={i} className="break-all">{w}</li>)}</ul></details>:null}
    </aside>}
    {error&&<p role="alert" className="mb-4 text-amber-300">{error}</p>}
    <div className="grid gap-3 lg:grid-cols-2">
      {STRATEGIES.map(([id,name])=>{
        const m=report?.strategies[id], mode=p.policy?.modes[id];
        return <article key={id} className="rounded-xl border border-[#1E2638] bg-[#0F1420] p-4">
          <div className="flex items-start justify-between gap-2"><h3 className="font-medium">{name}</h3><span className="text-xs text-slate-300">{mode?LABEL[mode]:"Unknown"}</span></div>
          <div className="my-4 grid grid-cols-3 gap-2 tabular-nums">
            <div><p className="text-xs text-slate-400">Net P&amp;L</p><p className="font-semibold">{money(m?.verified_net_pnl)}</p></div>
            <div><p className="text-xs text-slate-400">Win rate</p><p className="font-semibold">{percent(m?.win_rate)}</p></div>
            <div><p className="text-xs text-slate-400">Closed trades</p><p className="font-semibold">{m?.closed_episodes??"—"}</p></div>
          </div>
          <dl className="my-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
            {[["Gross P&L",money(m?.gross_pnl)],["Fees (signed)",money(m?.fees)],
              ["Funding (signed)",money(m?.funding)],["Profit factor",m?.profit_factor!=null?Number(m.profit_factor).toFixed(2):m?.profit_factor_status==="no_losses"?"No losses":"—"],
              ["Expectancy / trade",money(m?.expectancy)],["Max drawdown (USD)",money(m?.maximum_drawdown)]].map(([label,value])=>
              <div key={label} className="min-w-0"><dt className="text-xs text-slate-400">{label}</dt><dd className="mt-1 break-words tabular-nums">{value}</dd></div>)}
          </dl>
          <p className="my-2 text-xs text-slate-400">Last signal: {m?.last_signal?m.last_signal.direction+" · "+new Date(m.last_signal.closed_at*1000).toLocaleString("en-IN",{timeZone:"Asia/Kolkata"}):"Unavailable"}</p>
          <p className="text-xs text-slate-400">{m?m.verified+" verified · "+m.unknown+" unknown · "+m.wins+" wins · "+m.losses+" losses · "+m.breakeven+" breakeven":"No verified report for this period."}</p>
          <div className="mt-3 flex gap-2" aria-label={name+" strategy mode"}>
            {MODES.map(v=><button key={v} type="button" aria-pressed={mode===v} disabled={locked||(NEW.has(id)&&v==="enabled")} onClick={()=>void change(id,v)} className={"flex-1 rounded border px-2 py-2 text-xs disabled:opacity-50 "+(mode===v?"border-violet-400 bg-violet-950":"border-slate-700")}>{LABEL[v]}</button>)}
          </div>
          {NEW.has(id)&&<p className="mt-2 text-xs text-slate-400">Research-only until separately validated and approved.</p>}
        </article>;
      })}
    </div>
    <p className="mt-4 text-sm text-slate-400">Historical/unallocated verified P&amp;L: {money(report?.strategies.historical_or_unknown?.verified_net_pnl)}. Existing-position management is independent of strategy entry mode.</p>
    <p className="mt-2 text-xs text-slate-500">Win rate includes verified breakeven trades. Showing {p.performanceMode??"executed"} results only. Metrics use verified closed trades; unknown records are shown separately. Missing values are not zero.</p>
  </section>;
}
