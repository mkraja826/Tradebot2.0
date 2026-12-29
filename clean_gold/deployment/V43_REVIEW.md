# Recover Trading · Gold V4.3 review candidate

Demo only. Replaces V4.2 entry signals with a 4-hour 20-completed-candle
breakout in the direction of its EMA50. Production XAUTUSD candles are fetched
through a hard-coded unauthenticated GET-only market adapter; all account
reads and mutations continue to use the existing isolated Delta India demo
broker. Signals use completed UTC candle boundaries. The initial SL is one
Wilder ATR(14) from the signal close, tick-aligned away from risk. The target
is fixed at 10R from the expected mark entry. Size is constrained by a 5%
account risk budget (including estimated entry/exit fees and slippage), the
existing 20x leverage ceiling and a 90% maximum equity margin reserve. Size is
rechecked against a fresh snapshot before submission.

At +3R a single stop tightening is allowed: fee-adjusted break-even rounded
in the protective direction, assuming 0.05% per-side fees and 1bp adverse exit
slippage. A short stop is below the fill; a long stop is above. Activation
uses completed 5-minute public extremes after entry and actual demo fill
geometry; the entry-containing candle is conservatively excluded. Existing
native bracket/owner/position evidence must verify, the fresh mark must permit
the stop, and the TP is never amended. An ambiguous response is durably
recorded and reconciled by readback without a blind duplicate mutation.
No additional emergency-reversal rule applies to V4.3 positions.

Scope: no live execution, no service activation by the build, no automatic
switch of the active release. V4.2 remains running pending normal release
review and flat-account handoff. Offline tests mock the stop amendment;
direct venue amendment compatibility and real demo fills are not validated
until controlled commissioning. A market order can fill away from its
planned reference, so realized risk and reward may differ from the plan;
price gaps, funded holding costs, spread, and liquidation can cause losses.
Signals use the native public 4H candle feed rather than resampling historical
5m data; small differences from simulation are possible.

Research (not a guarantee): across the matched Delta XAUTUSD, Binance PAXG
and Binance XAUT historical samples, 5% modeled account risk returned
124.71%, 682.45%, and 184.18% respectively (330.45% arithmetic mean), with
worst observed simulated mark-to-market drawdown 43.50%. Increased estimated
fee/funding costs reduced the average to 219.41%. The samples overlap in part
and are reused research, not independent forward verification.
