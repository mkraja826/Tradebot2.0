import {useMarketStream} from './useMarketStream';
export function LiveMarketStrip(){
 const stream=useMarketStream();
 return <section className="live-market-strip" aria-label="Streaming demo markets">{(['BTCUSD','XAUTUSD'] as const).map(symbol=>{
  const m=stream.markets[symbol],live=stream.fresh(m.mark),last=stream.fresh(m.trade);
  return <article key={symbol}><div className="section-heading"><strong>{symbol==='BTCUSD'?'Bitcoin':'Gold'} · {symbol}</strong><span className={'health-pill '+(live?'good':'warn')}>{live?'● Streaming':stream.status==='connected'?'Waiting for price':stream.status==='reconnecting'?'Reconnecting':'Connecting'}</span></div><small>Demo mark price</small><strong className="stream-price">{live?m.mark!.price.toLocaleString('en-US',{style:'currency',currency:'USD',maximumFractionDigits:2}):'—'}</strong><small>{live?'Exchange update '+new Date(m.mark!.time*1000).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata'})+' IST':'Fresh mark unavailable'}</small><p>Last trade: {last?m.trade!.price.toLocaleString('en-US',{style:'currency',currency:'USD',maximumFractionDigits:2}):'Waiting for a fresh trade'}</p></article>
 })}<p className="stream-note">Demo exchange WebSocket · prices update on exchange messages · mark publishes about every 2 seconds · trades arrive as executed. Broker open P&amp;L uses its separately timestamped snapshot.</p></section>
}
