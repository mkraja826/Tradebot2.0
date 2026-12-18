# Gold V1.0.5 review notes

This is an unsigned XAUTUSD Delta India demo candidate. Preserve the signed operating configuration and 20x leverage. There is no automatic installation or activation.

## Sources and limits

The background worker reads public [US Treasury XML](https://home.treasury.gov/treasury-daily-interest-rate-xml-feed), [BLS v1](https://www.bls.gov/developers/home.htm), [FOMC releases](https://www.federalreserve.gov/feeds/press_monetary.xml), [Frankfurter](https://frankfurter.dev/), [ExchangeRate.fun](https://exchangerate.fun/) and [XOOMAR](https://xoomar.com/economic-calendar-api). Six USD-base currency quotes form a geometric dollar proxy using the [ICE weights](https://www.theice.com/publicdocs/data/ICE_FX_Indexes_Methodology.pdf). Only adjacent, same-source hourly observations no more than 30 minutes old at the newer point qualify for scoring. Check the source timestamp even when a fetch succeeds. Daily values are dated separately. [Dukascopy](https://www.dukascopy.com/swiss/english/marketwatch/historical/) historical bid ticks are a fallback subject to actual availability. Official nominal and real yields remain daily. No ETF price change is passed off as a yield.

The owner has no private API keys. No key is bundled or required. [Twelve Data](https://twelvedata.com/etf) bond ETF observations and the [Eulerpool calendar](https://eulerpool.com/developers/api/calendar/economic/calendar) are optional and unavailable without entitled free keys. XOOMAR does not report consensus. Do not infer forecasts from prior releases. Scheduled events can inform event risk only after prior observation. Missing actual release times, consensus or scales prevent surprise scoring. Macro failures never pause entries.

## Independent public tape

The following unit is a review template only. The release operator must substitute the exact approved commit and manifest and install it through the existing authorized infrastructure after approval. The observer must remain separate from the engine unit. It reads no private broker configuration. The runtime verifies the same code inventory and existing public operating configuration. Its two dedicated SQLite files retain four days of observations. Stop the observer separately before retiring the pinned release. Never replace the live journals with these files.

```ini
[Unit]
Description=Gold XAUTUSD demo public tape
After=network-online.target

[Service]
User=recovertrading
Group=recovertrading
StateDirectory=recover-gold-public-tape
StateDirectoryMode=0700
WorkingDirectory=/opt/recover-gold/releases/gold-v21-consolidated-COMMIT
ExecStart=/usr/bin/python3 -B -m research.gold_v23.tape_continuity --commit COMMIT --manifest MANIFEST
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
UMask=0077
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Upon startup the engine retains its original stream fallback if the external observer is unavailable. Its native tape has priority. Public WebSocket observations and complete [recent trade](https://docs.delta.exchange/) windows can supplement missing five-minute bars only after exact candle volume and OHLC checks. The recent endpoint has a finite rolling window. Historical gaps older than the accessible prints remain unknown. Estimated candle VWAP is diagnostic only.

## Exposure and closure evidence

On December 17 the V1.0.4 engine logged 75 missing position product IDs during one open trade. The next 175 cycles reported unattributed fills after the exchange stop. The recorded closure lag was 2,629.871 seconds. [Delta's position endpoints](https://docs.delta.exchange/#positions) return a compact real-time position and separately identifiable margined records that can lag. A nonzero compact response must agree on size and price with a unique account, product, symbol, isolated margin and timestamp verified through the margined endpoint. Inconsistent reads still retry. The strict raw parser remains unchanged.

If a bracket closes before the first successful observation, the operational journal may defer uncertain exit attribution only with an independently verified terminal entry, matching identity and repeated flat exposure and no active orders. No P&L is inferred. Check a naturally occurring demo position and stop or target following authorized activation. This behavior has offline test coverage. A live nonzero compact response has not been captured in this review.

## Accounting, assurance and rollback

The recovery worker considers only resolved entry commands tied to unattributed flat closures. It rechecks the original entry, journals, product, account, bracket ownership, time range, financial evidence and uniqueness. The existing accounting path applies verified results transactionally. Unverified funding leaves net P&L unknown. No schema migration is required. Never import a rehearsal database into production.

V1.0.4 stores v23-public-macro.json alongside the four databases. The strict Admin namespace check rejects this extra file. Under separately authorized maintenance, stop the writer through the existing procedure, verify the exact filename, regular file type, ownership, JSON contents and hash, and archive this public cache with metadata outside the database directory. Keep all four databases in place. Re-run the unchanged Admin reuse check before proceeding. Stop on any unexpected file or verification failure. V1.0.5 refreshes this cache beside the runtime status file. After a rollback V1.0.4 may recreate its old cache.

Bind the signed predecessor, signed Admin envelope and exact new manifest before registration. Retain the previous signed release and take the coordinated checkpoint before an approved switch. Use the existing Admin code-only rollback with a fresh checkpoint and current exposure checks. Do not restore an earlier trading database. Keep the prior public collector pinned until separately approved for retirement. Review signature, operator approval, safe maintenance, checkpoint, release switch, health checks and resume remain separate operations.
