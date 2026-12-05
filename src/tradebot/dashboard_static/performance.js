"use strict";
// Signed financial evidence dashboard, read-only. No model calls or order writes.
(() => {
  const root = document.getElementById("performance-grid");
  const sync = document.getElementById("performance-sync");
  const short = document.getElementById("performance-24h");
  const long = document.getElementById("performance-7d");
  if (!root || !sync || !short || !long) return;

  let period="last_24h", current=null, tradeRange=null;
  let walletSelection=Object.freeze({kind:"7d"});
  const wallet7=document.getElementById("nexus-wallet-7d");
  const wallet30=document.getElementById("nexus-wallet-30d");
  const walletStart=document.getElementById("nexus-wallet-start");
  const walletEnd=document.getElementById("nexus-wallet-end");
  const walletApply=document.getElementById("nexus-wallet-apply");
  const walletStatus=document.getElementById("nexus-wallet-status");
  const rangeStart=document.getElementById("nexus-trade-start");
  const rangeEnd=document.getElementById("nexus-trade-end");
  const applyRange=document.getElementById("nexus-trade-apply");
  const resetRange=document.getElementById("nexus-trade-reset");
  const rangeStatus=document.getElementById("nexus-trade-filter-status");
  const elem=(tag,cls,content)=>{
    const x=document.createElement(tag);
    if (cls)x.className=cls;
    if (content!==undefined && content!==null)x.textContent=String(content);
    return x;
  };
  const amount=(value)=>{
    if (value===null || value===undefined || value==="")return "—";
    const number=Number(value);
    if (!Number.isFinite(number))return "—";
    const abs=Math.abs(number);
    return (number<0?"−":"") + "$"+
      new Intl.NumberFormat("en-US",{minimumFractionDigits:2,
        maximumFractionDigits:4}).format(abs);
  };
  const timeLabel=(value)=>{
    const d=new Date(value);
    if (!value || Number.isNaN(d.getTime()))return "—";
    return d.toLocaleString("en-IN",{timeZone:"UTC",day:"2-digit",
      month:"short",hour:"2-digit",minute:"2-digit",hour12:false})+" UTC";
  };
  const cell=(label,value,description)=>{
    const box=elem("div","perf-stat");
    box.append(elem("small","",label),elem("strong","",value));
    if(description)box.append(elem("span","",description));
    return box;
  };
  const title=(name,text)=>{
    const e=elem("div","perf-section-title");
    e.append(elem("strong","",name),elem("span","",text));
    return e;
  };
  const row=(name,data)=>{
    const r=elem("div","perf-trade");
    const first=elem("div","perf-trade-main");
    first.append(elem("strong","",(data.direction||"NO DIRECTION")+" · "+
      (data.contracts==null?"—":data.contracts+" contracts")));
    first.append(elem("span","",timeLabel(data.time)));
    const second=elem("div","perf-trade-outcome");
    if(data.is_net_realized_pnl===true &&
       data.reconciliation_status==="broker_reconciled"){
      second.append(elem("strong","perf-verified",amount(data.net_realized_pnl_usd)));
      second.append(elem("small","", "Broker-reconciled net USD"));
    } else if(data.reconciliation_status==="no_order"){
      second.append(elem("strong","perf-no-order","NO ORDER"));
      second.append(elem("small","", "Recorded attempt did not execute"));
    } else {
      second.append(elem("strong","perf-unverified","NOT VERIFIED"));
      const explanation=data.reason==="overlapping_external_postings"?
        "Overlapping broker postings; individual net P&L not verified":
        data.reason==="unattributed_wallet_posting"?
        "Wallet postings lack a unique trade reference; net P&L unknown":
        String(data.reason||"Pending broker evidence").replace(/_/g," ");
      second.append(elem("small","",explanation.slice(0,96)));
    }
    r.append(first,second);
    return r;
  };
  const card=(name,data,stale=false,activity=null)=>{
    const box=elem("article","performance-card "+(name==="GOLD"?"perf-gold":"perf-btc"));
    const header=elem("div","perf-card-heading");
    header.append(elem("h3","",name==="BTC"?"BTCUSD · BTC V3.1":"XAUTUSD · Gold V2"),
      elem("span","perf-label",name+" isolated DEMO"));
    box.append(header);
    if(activity?.status==="available"){
      box.append(elem("div","perf-footer",
        "Recorded attempts: "+activity.recorded_attempts+
        " · rejected: "+activity.rejected_attempts+
        " · broker-verified flat: "+activity.verified_flat_attempts+
        " · latest: "+timeLabel(activity.latest_at)+
        " (receipt status only; not trade P&L)"));
    }
    if(stale){
      box.append(elem("div","perf-unavailable",
        "Signed broker performance is older than the freshness window. "+
        "Financial figures are withheld while refreshed evidence is requested."));
      return box;
    }
    if(!data || data.status!=="complete_broker_window"){
      box.append(elem("div","perf-unavailable",
        "Signed broker history unavailable. Performance values are not zero."));
      return box;
    }
    // Official reporting starts at Dec 1, 00:00 IST. Never present
    // rolling wallet windows crossing inception as official performance.
    const inception=Date.parse("2026-11-30T18:30:00.000Z");
    const asOf=Date.parse(data.as_of);
    const windowStart=Date.parse(data.window_start);
    const periodStart=period==="last_24h" ? asOf-86400000 : windowStart;
    const inceptionCovered=Number.isFinite(periodStart) &&
      Number.isFinite(asOf) && periodStart>=inception;
    const p=data.wallet?.[period]||{};
    const valid=inceptionCovered &&
      p.status==="verified_posted_cashflow" &&
      p.posted_net_usd!==null && p.posted_net_usd!==undefined;
    const figures=elem("div","perf-stats");
    figures.append(
      cell("POSTED NET CASHFLOW",valid?amount(p.posted_net_usd):"—",
        "Account wallet · not strategy trade P&L"),
      cell("GROSS TRADING CASHFLOW",valid?amount(p.gross_cashflow_usd):"—",
        "Signed settlement postings"),
      cell("PAID FEES / REBATES",valid?amount(p.fees_usd):"—",
        "Signed amounts; negative = cost"),
      cell("FUNDING CASHFLOW",valid?amount(p.funding_usd):"—",
        "Signed amounts, not estimated"));
    box.append(figures);
    // Distinct accounting bases: a trade request recorded before Dec 1 is
    // experimental even if it closes after Dec 1. Broker wallet postings
    // belong to the posting date and may include those carry-in settlements.
    box.append(elem("p","perf-footer",
      "Official trade cohorts: FIRE requests recorded from 1 Dec 2026 IST "+
      "(pre-inception requests excluded even if they close later). "+
      "Wallet reports: signed postings from 1 Dec, which may include "+
      "carry-in settlements, open-position fees and funding. "+
      "These two results must not be compared as equal P&L."));
    const inceptionWallet=data.official_since_inception_wallet;
    if(inceptionWallet?.status==="verified_posted_cashflow" &&
       inceptionWallet.posted_net_usd!=null){
      box.append(title("Official period · since 1 Dec 2026 IST",
        "Signed postings by booking time · carry-in may be included · not strategy P&L"));
      const inceptionStats=elem("div","perf-stats");
      inceptionStats.append(
        cell("POSTED NET SINCE INCEPTION",amount(inceptionWallet.posted_net_usd),
          "Isolated account wallet · not verified strategy profit"),
        cell("GROSS TRADING CASHFLOW",amount(inceptionWallet.gross_cashflow_usd),
          "Signed broker postings since 1 Dec"),
        cell("FEES / REBATES",amount(inceptionWallet.fees_usd),
          "Signed wallet fee movements"),
        cell("FUNDING",amount(inceptionWallet.funding_usd),
          "Signed funding postings"));
      box.append(inceptionStats);
    }else{
      box.append(elem("p","perf-unavailable",
        data.official_since_inception_status==="complete_signed_history"
          ? "Complete signed history contains unclassified postings; "+
            "official wallet totals are withheld."
          : "Complete official inception-to-date broker wallet history "+
            "is not available; no total is inferred."));
    }
    // Selected-period wallet data comes from every IST day in complete
    // signed history. Unknown days or missing coverage withhold all totals.
    const periodApi=window.NexusTradeDateRanges;
    if(periodApi?.aggregateWalletDays && periodApi?.resolveRange){
      try{
        const selectedRange=periodApi.resolveRange(walletSelection,
          Date.parse(data.as_of));
        const selectedWallet=periodApi.aggregateWalletDays(
          data.official_since_inception_status==="complete_signed_history"
            ? data.official_ist_daily_wallet:null,
          selectedRange,data.as_of);
        box.append(title("Official selected wallet period",
          selectedRange.startIST+" – "+selectedRange.endIST+
          " IST · signed broker account cashflow only"));
        if(selectedWallet.status==="verified_posted_cashflow"){
          const selectedStats=elem("div","perf-stats");
          selectedStats.append(
            cell("SELECTED NET CASHFLOW",amount(selectedWallet.posted_net_usd),
              "Account wallet postings, NOT strategy P&L"),
            cell("SELECTED GROSS CASHFLOW",amount(selectedWallet.gross_cashflow_usd),
              "Complete signed broker period"),
            cell("SELECTED FEES / REBATES",amount(selectedWallet.fees_usd),
              "Signed wallet movements"),
            cell("SELECTED FUNDING",amount(selectedWallet.funding_usd),
              "Signed funding postings"));
          box.append(selectedStats);
          box.append(elem("p","perf-footer",
            selectedWallet.covered_days+" IST calendar day(s) · "+
            (selectedWallet.partial
              ? "Latest day is partial through signed broker timestamp"
              : "Complete selected calendar period")+
            " · no cross-account totals"));
        }else{
          box.append(elem("p","perf-unavailable",
            "Selected-period wallet figures withheld ("+
            String(selectedWallet.status).replace(/_/g," ")+
            "). Missing or unclassified signed history is never treated as zero."));
        }
      }catch(_){
        box.append(elem("p","perf-unavailable",
          "Selected-period wallet report unavailable for signed as-of date."));
      }
    }
    // Trade cohort totals use recorded FIRE request date, not close date.
    // The signed seven-day broker reconciliation is the sole authority;
    // longer selected periods are withheld if they exceed complete coverage.
    if(periodApi?.aggregateTradeCohorts && periodApi?.resolveRange){
      const heading=title("Verified trade request cohorts",
        "Recorded request date (IST), NOT realized P&L booked that day");
      box.append(heading);
      try{
        const selectedRange=periodApi.resolveRange(walletSelection,
          Date.parse(data.as_of));
        const cohort=periodApi.aggregateTradeCohorts(
          data.official_trade_cohorts,selectedRange);
        if(cohort.status==="complete_bounded_receipt_history"){
          const cohortStats=elem("div","perf-subset");
          cohortStats.append(
            cell("RECORDED ATTEMPTS",cohort.recordedAttempts,
              "Local FIRE request records in selected dates"),
            cell("VERIFIED CLOSED TRADES",cohort.verifiedTrades,
              "Orders, fills and wallet fully reconciled"),
            cell("VERIFIED COHORT NET",amount(cohort.verifiedSubsetNetUSD),
              "Only verified subset · not total daily or account profit"),
            cell("VERIFIED COHORT WIN RATE",
              cohort.verifiedWinRatePct==null?"—":
                cohort.verifiedWinRatePct.toFixed(1)+"%",
              "Verified closed trades only"),
            cell("UNVERIFIED / STILL OPEN",cohort.unverifiedOrOpen,
              "No assumed profit/loss"),
            cell("NO ORDER",cohort.noOrder,
              "Recorded attempt without an order"));
          box.append(cohortStats);
          box.append(elem("p","perf-footer",
            "Trade cohort grouped by request recorded time in IST; "+
            "NOT the date of actual realized P&L. "+
            "No total account profitability is inferred."));
        }else{
          box.append(elem("p","perf-unavailable",
            "Selected trade cohort profitability withheld ("+
            String(cohort.status).replace(/_/g," ")+
            "). Complete signed FIRE receipts and broker history for "+
            "the selected dates are required."));
        }
      }catch(_){
        box.append(elem("p","perf-unavailable",
          "Selected trade cohort unavailable for these dates."));
      }
    }
    if(data.official_trade_history_status &&
       !["complete_signed_official_trade_cohorts","complete_official_receipts"]
          .includes(data.official_trade_history_status)){
      box.append(elem("p","perf-footer",
        "Extended FIRE evidence: "+
        String(data.official_trade_history_status)
          .replace(/[^a-z_]/g,"").replace(/_/g," ")+
        ". Recent seven-day results remain independent."));
    }
    const istDays=data.official_ist_daily_wallet;
    if(data.official_since_inception_status==="complete_signed_history" &&
       Array.isArray(istDays) && istDays.length > 0 && istDays.length <= 31){
      const daily=elem("details","perf-more nexus-daily-history");
      daily.append(elem("summary","",
        "View "+istDays.length+" daily signed wallet records (IST)"));
      const list=elem("div","perf-trade-list");
      istDays.slice().reverse().forEach(day=>{
        const entry=elem("div","perf-trade");
        const description=elem("div","perf-trade-main");
        description.append(elem("strong","",day.date_ist+" · IST"));
        description.append(elem("span","",day.partial?
          "Current day · partial through signed as-of":"Complete IST day"));
        const financial=elem("div","perf-trade-outcome");
        const verified=day.status==="verified_posted_cashflow";
        financial.append(elem("strong",verified?"perf-verified":"perf-unverified",
          verified?amount(day.posted_net_usd):"WITHHELD"));
        financial.append(elem("small","",
          verified?"Signed account-wallet cashflow · not trade P&L":
            "Unclassified broker wallet postings"));
        entry.append(description,financial);
        list.append(entry);
      });
      daily.append(list);
      box.append(daily);
    }
    if(!inceptionCovered)box.append(elem("p","perf-unavailable",
      "Official cash-flow totals withheld: this rolling period overlaps "+
      "experimental activity before 1 Dec 2026 IST. "+
      "See the separate inception-to-date section for official totals."));
    else if(!valid)box.append(elem("p","perf-unavailable",
      "Signed wallet categories are incomplete; totals intentionally withheld."));
    // Rolling trade aggregates are not inception-clipped by the broker
    // collector. Withhold them while their seven-day window crosses Dec 1.
    if(windowStart>=inception){
    box.append(title("Verified closed-trade results","Last 7 days · audited subset"));
    const subset=elem("div","perf-subset");
    subset.append(
      cell("RECONCILED TRADES",data.broker_reconciled_closed_trades??"—",
        "All order, fill and funding checks passed"),
      cell("NET REALIZED · VERIFIED SUBSET",
        amount(data.verified_subset_net_usd),"Not whole-account P&L"),
      cell("VERIFIED SUBSET WIN RATE",
        data.verified_subset_win_rate_pct==null?"—":
        Number(data.verified_subset_win_rate_pct).toFixed(1)+"%",
        "Withheld without reconciled closed trades"),
      cell("UNVERIFIED / STILL OPEN",
        data.unverified_or_open_trades??"—",
        "These have no assumed profit or loss"));
    box.append(subset);
    }else{
      box.append(elem("p","perf-unavailable",
        "Official seven-day trade aggregates withheld: the signed "+
        "broker window includes pre-December experimental activity."));
    }
    box.append(title("Trade-by-trade verification",
      (data.signed_fill_count??"—")+" signed fills · "+
      (data.signed_wallet_posting_count??"—")+" wallet postings"));
    // Never apply a previously selected range to a refreshed, shorter history.
    // Rendering only accepts signed, complete account evidence.
    const allTrades=data.trade_rows||[];
    const trades=tradeRange && window.NexusTradeDateRanges
      ? window.NexusTradeDateRanges.filterRows(allTrades,tradeRange) : allTrades;
    if(tradeRange)box.append(elem("p","perf-footer",
      "Trade list filtered: "+tradeRange.startIST+" to "+tradeRange.endIST+
      " IST. Wallet totals and seven-day summary above are NOT date-filtered."));
    const tradeRowsComplete=data.history_truncated!==true &&
      Number.isSafeInteger(data.fire_trade_count_in_window) &&
      data.fire_trade_count_in_window===allTrades.length;
    if(tradeRange && !tradeRowsComplete){
      box.append(elem("p","perf-unavailable",
        "Filtered trade profitability withheld: broker report contains only a "+
        "limited trade-row sample or truncated receipt history. "+
        "Showing matching rows for inspection only."));
    }
    if(tradeRange && trades.length && tradeRowsComplete){
      const subset=window.NexusTradeDateRanges.verifiedSubset(trades);
      const filtered=elem("div","perf-subset");
      filtered.append(
        cell("FILTERED VERIFIED TRADES",subset.verifiedTrades,
          "Reconciled rows in selected dates; not complete account history"),
        cell("FILTERED VERIFIED NET",amount(subset.netUSD),
          "Verified subset only; not whole-account P&L"),
        cell("FILTERED VERIFIED WIN RATE",
          subset.winRatePct===null?"—":subset.winRatePct.toFixed(1)+"%",
          "Reconciled rows only"),
        cell("FILTERED UNVERIFIED ROWS",subset.unverifiedRows,
          "Excluded from net and win-rate calculations"));
      box.append(title("Selected trade-row subset",
        "Not a complete wallet or account performance report"));
      box.append(filtered);
    }
    const ambiguous=trades.filter(v=>v.reason==="overlapping_external_postings").length;
    if(ambiguous)box.append(elem("p","perf-unavailable",
      ambiguous+" closed trades await independent broker wallet attribution. "+
      "No good/bad verdict or trade P&L has been inferred."));
    const unlinked=trades.filter(v=>v.reason==="unattributed_wallet_posting").length;
    if(unlinked)box.append(elem("p","perf-unavailable",
      unlinked+" closed trades contain wallet postings without provable "+
      "trade ownership. Net results remain unknown, never zero."));
    if(!trades.length)box.append(elem("div","perf-empty",tradeRange
      ? "No recorded FIRE trade rows in the selected period (not proof of zero broker activity)"
      : "No FIRE activity in the seven-day window"));
    else{
      const list=elem("div","perf-trade-list");
      trades.slice(0,4).forEach(v=>list.append(row(name,v)));
      box.append(list);
      if(trades.length>4){
        const more=elem("details","perf-more");
        more.append(elem("summary","","Show "+(trades.length-4)+" older trades"));
        trades.slice(4,40).forEach(v=>more.append(row(name,v)));
        box.append(more);
      }
    }
    const footer=elem("div","perf-footer");
    footer.append(elem("span","", "Complete signed 7-day history · "+
      timeLabel(data.as_of)),
      elem("span","","Profitability not established"));
    box.append(footer);
    return box;
  };

  function render(){
    short.setAttribute("aria-pressed",String(period==="last_24h"));
    long.setAttribute("aria-pressed",String(period==="last_7d"));
    root.replaceChildren();
    const accounts=current?.accounts||{};
    const activity=current?.attempt_activity||{};
    const stale=current?.stale===true;
    for(const name of ["BTC","GOLD"])
      root.append(card(name,accounts[name],stale,activity[name]));
    const count=["BTC","GOLD"].filter(k=>
      accounts[k]?.status==="complete_broker_window").length;
    const status=current?.refresh_status==="refreshing"?
      "Refreshing signed histories":stale?
      "Waiting for fresh signed histories":"Signed histories";
    sync.textContent=status+" · "+(stale?0:count)+"/2 fresh · "+
      (current?.checked_at?timeLabel(current.checked_at):
      "No completed broker history yet");
    sync.dataset.state=!stale&&count===2?"ok":"warn";
  }
  short.addEventListener("click",()=>{period="last_24h";render();});
  long.addEventListener("click",()=>{period="last_7d";render();});

  if(wallet7 && wallet30 && walletStart && walletEnd &&
     walletApply && walletStatus){
    const choosePeriod=(selection)=>{
      walletSelection=Object.freeze(selection);
      wallet7.setAttribute("aria-pressed",String(selection.kind==="7d"));
      wallet30.setAttribute("aria-pressed",String(selection.kind==="30d"));
      walletStatus.textContent=selection.kind==="custom"
        ? "Official wallet dates: "+selection.start+" to "+selection.end+
          " IST · full signed history required"
        : "Official wallet period: "+(selection.kind==="7d"?"7":"30")+
          " IST days, clipped at 1 Dec 2026 · signed data only";
      render();
    };
    wallet7.addEventListener("click",()=>choosePeriod({kind:"7d"}));
    wallet30.addEventListener("click",()=>choosePeriod({kind:"30d"}));
    walletApply.addEventListener("click",()=>{
      try{
        const selection={kind:"custom",start:walletStart.value,end:walletEnd.value};
        if(!window.NexusTradeDateRanges?.resolveRange)
          throw new Error("Wallet date filtering is unavailable");
        window.NexusTradeDateRanges.resolveRange(selection);
        choosePeriod(selection);
      }catch(error){
        walletStatus.textContent=String(error.message||"Invalid wallet date range");
      }
    });
  }

  if(applyRange && resetRange && rangeStart && rangeEnd && rangeStatus){
    applyRange.addEventListener("click",()=>{
      try {
        const api=window.NexusTradeDateRanges;
        if(!api)throw new Error("Date filtering is unavailable");
        const range=api.resolveRange({kind:"custom",
          start:rangeStart.value,end:rangeEnd.value});
        const accounts=current?.accounts||{};
        if(current?.stale===true ||
          ["BTC","GOLD"].some(k=>accounts[k]?.status!=="complete_broker_window"))
          throw new Error("Fresh signed histories for both accounts are required");
        const earliest=Math.max(...["BTC","GOLD"].map(k=>
          Date.parse(accounts[k].window_start)));
        const latest=Math.min(...["BTC","GOLD"].map(k=>
          Date.parse(accounts[k].as_of)));
        if(!Number.isFinite(earliest)||!Number.isFinite(latest)||
           Date.parse(range.startUTC)<earliest ||
           Date.parse(range.startUTC)>latest)
          throw new Error("Selected dates exceed complete signed broker history");
        // Today is an incomplete calendar day: never claim future evidence.
        // Cap filtering to the latest signed timestamp shared by both accounts.
        const boundedEnd=Math.min(Date.parse(range.endExclusiveUTC),latest);
        if(boundedEnd<=Date.parse(range.startUTC))
          throw new Error("No signed broker history in selected dates");
        tradeRange=Object.freeze({...range,
          endExclusiveUTC:new Date(boundedEnd+1).toISOString()});
        rangeStatus.textContent="Trade rows: "+range.startIST+" to "+range.endIST+
          " IST · seven-day wallet figures unchanged";
        render();
      }catch(error){
        rangeStatus.textContent=String(error.message||"Invalid date range");
      }
    });
    resetRange.addEventListener("click",()=>{
      tradeRange=null;rangeStart.value="";rangeEnd.value="";
      rangeStatus.textContent="Trade list: complete available seven-day window";
      render();
    });
  }

  async function refresh(){
    let wait=25000;
    try{
      const response=await fetch("/api/isolated/performance",{
        cache:"no-store",credentials:"same-origin",
        signal:AbortSignal.timeout(20000)});
      if(!response.ok)throw new Error("Performance endpoint unavailable");
      const report=await response.json();
      if(report?.mode!=="read_only" ||
         report.source!=="isolated_signed_broker_performance")
        throw new Error("Unexpected performance data source");
      current=report;
      if(tradeRange){
        const accounts=report.accounts||{};
        const valid=report.stale!==true &&
          ["BTC","GOLD"].every(k=>{
            const account=accounts[k];
            return account?.status==="complete_broker_window" &&
              Number.isFinite(Date.parse(account.window_start)) &&
              Number.isFinite(Date.parse(account.as_of)) &&
              Date.parse(tradeRange.startUTC)>=Date.parse(account.window_start) &&
              Date.parse(tradeRange.startUTC)<=Date.parse(account.as_of);
          });
        if(!valid){
          tradeRange=null;
          if(rangeStatus)rangeStatus.textContent=
            "Filter cleared: refreshed signed history no longer covers the selected dates";
        }else{
          const latest=Math.min(...["BTC","GOLD"].map(k=>
            Date.parse(accounts[k].as_of)));
          const bounded=Math.min(Date.parse(tradeRange.endExclusiveUTC),latest+1);
          tradeRange=Object.freeze({...tradeRange,
            endExclusiveUTC:new Date(bounded).toISOString()});
        }
      }
      render();
      if(report.stale===true || report.refreshing===true ||
         !report.checked_at ||
         ["BTC","GOLD"].some(k=>report.accounts?.[k]?.status==="loading"))
        wait=3000;
    }catch(_){
      // A failed refresh invalidates the prior selection: never silently
      // restore filtered results from an earlier signed broker snapshot.
      current={accounts:{}};
      tradeRange=null;
      if(rangeStatus)rangeStatus.textContent=
        "Filter cleared: signed broker history is temporarily unavailable";
      render();
      sync.textContent="Signed performance unavailable";
      sync.dataset.state="warn";
    }finally{
      setTimeout(refresh,wait);
    }
  }
  refresh();
})();
