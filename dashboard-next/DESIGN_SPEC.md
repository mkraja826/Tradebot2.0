# Recover Trading — NexusTrade UI/UX specification

Build a replacement interactive frontend, not a static mockup. Retain Recover Trading branding and existing Python backend. No engine modifications.

## Stack
React, TypeScript, Tailwind CSS, Framer Motion, TradingView Lightweight Charts, Recharts, Zustand, Lucide. Separate read-only real demo adapter and explicitly labelled one-second simulated tick adapter. Never mix simulated and broker data.

## Visual system
Dark-first, light toggle; background #07090F, surface #0F1420, border #1E2638, blue #3B82F6 to violet #8B5CF6, profit #10B981, loss #F43F5E, warning #F59E0B. Inter UI, JetBrains Mono tabular figures. Glass panels, subtle glow, 12px radius, 8px grid. Dense readable hierarchy.

## Layout
Collapsible sidebar: Overview, Live Trading, Bots, Strategies, Analytics, Backtesting, Trade History, Risk, Settings. Top bar: pair search, scrolling ticker, exchange status, measured latency, environment label, notifications, profile. Responsive 12-column draggable/resizable widgets, mobile bottom navigation. Persist layout preferences.

## Global filters
Portfolio/BTCUSD/XAUTUSD, 7 days, 30 days, custom inclusive calendar dates, since Dec 1 2026, IST. All historical views use the same filtered ledger; current equity and positions remain current. Explicit coverage and freshness; never fabricate missing metrics.

## KPIs
Equity, today's PnL, period and total PnL, win rate, profit factor, Sharpe, max drawdown, open positions, active bots; counters and sparklines. Calculate from consistent ledger with documented definitions and unavailable states.

## Live chart
Candlestick/line/area; 1m/5m/15m/1h/4h/1D. EMA, SMA, Bollinger, VWAP, Supertrend, RSI, MACD, Stochastic, ATR, volume. Entry/exit markers, SL/TP lines, crosshair, zoom/pan, fullscreen, drawing tools. Order book, depth and recent trades where supported by real data.

## Analytics
Equity and drawdown, daily PnL bars, monthly returns heatmap, daily calendar, win/loss donut, allocation and strategy PnL pies, long/short comparison, return histogram, holding-time scatter, strategy radar, average win/loss, expectancy, streaks, fees and slippage. Unavailable when inputs insufficient.

## Bots, strategies and backtesting
Status, pair, strategy, PnL, win rate, uptime, signal reasoning. Interactive IF/THEN builder, clone/start/pause/stop in simulation only. Backtest date/capital/fees form and genuine computed results, no fabricated results. Actual engine controls remain read-only pending separate authorization.

## Risk
Interactive position size calculator, hypothetical risk slider, daily loss and drawdown limits, exposure gauge, confirmed Stop All in simulation only. Actual risk settings read-only. No live execution or live credentials. Real demo monitoring default; separate labelled paper simulation. Live mode unavailable until separately authorized and integrated.

## Tables
Open positions and trade history: sorting, filtering, search, pagination, expandable rows, CSV export.

## Motion and quality
Staggered entrances, page transitions, price flashes, rolling counters, chart entrance, running pulse, hover lift, skeletons, fill toasts, 150–300ms transitions, reduced-motion support. Keyboard navigation, accessible contrast and signed profit/loss. Loading, empty, error, stale and disconnected states. Every exposed interactive control works or explicitly explains unavailable capability. Desktop/tablet/mobile.

## Delivery
1 design system/layout; 2 data adapters; 3 overview/chart; 4 analytics; 5 bots/risk; 6 responsive polish and tests. Preserve auth and existing production asset routing; no merge/deploy without approval.
