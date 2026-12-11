import {useMarketStream} from './useMarketStream';
import {useEffect,useRef,useState} from 'react';
function StreamPrice({price}:{price:number|null}){
 const previous=useRef<number|null>(null),sequence=useRef(0),[change,C]=useState<{direction:string;id:number}|null>(null);
 useEffect(()=>{const old=previous.current;previous.current=price;if(price===null){C(null);return}if(old!==null&&old!==price)C({direction:price>old?'up':'down',id:++sequence.current})},[price]);
 return <strong className="stream-price"><span key={change?.id??0} className={change?'price-change-'+change.direction:''}>{price===null?'—':price.toLocaleString('en-US',{style:'currency',currency:'USD',maximumFractionDigits:2})}</span></strong>;
}
export function LiveMarketStrip({compact=false}:{compact?:boolean}){
 const stream=useMarketStream();
 return <section className={"live-market-strip "+(compact?"compact-market-strip":"overview-market-strip")} aria-label="Streaming demo markets">{(['BTCUSD','XAUTUSD'] as const).map(symbol=>{
  const m=stream.markets[symbol],live=stream.fresh(m.mark),last=stream.fresh(m.trade);
  return <article key={symbol}><div className="section-heading"><strong>{symbol==='BTCUSD'?'Bitcoin':'Gold'} · {symbol}</strong><span className={'health-pill '+(live?'good':'warn')}>{live?'● Streaming':stream.status==='connected'?'Waiting for price':stream.status==='reconnecting'?'Reconnecting':'Connecting'}</span></div><small>Demo mark price</small><StreamPrice price={live?m.mark!.price:null}/><small>{live?'Exchange update '+new Date(m.mark!.time*1000).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata'})+' IST':'Fresh mark unavailable'}</small><p>Last trade: {last?m.trade!.price.toLocaleString('en-US',{style:'currency',currency:'USD',maximumFractionDigits:2}):'Waiting for a fresh trade'}</p></article>
 })}<details className="stream-source"><summary>Demo market stream · {compact?'Source & timing':'How prices update'}</summary><p className="stream-note">Demo exchange WebSocket · prices update on exchange messages · mark publishes about every 2 seconds · trades arrive as executed. Broker open P&amp;L uses its separately timestamped snapshot.</p></details></section>
}
