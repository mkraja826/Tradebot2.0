export const MARKET_SOCKET='wss://socket-ind-pub.testnet.deltaex.org';
export type SymbolName='BTCUSD'|'XAUTUSD';
export type Tick={symbol:SymbolName;kind:'trade'|'mark';price:number;time:number};
export function parseTick(raw:unknown,now=Date.now()/1000):Tick|null{
 if(typeof raw!=='string'||raw.length>65536)return null;
 try{
  const d=JSON.parse(raw);if(!d||typeof d!=='object')return null;
  const kind=d.type==='trades'?'trade':d.type==='mark_price'?'mark':null;if(!kind)return null;
  const symbol=kind==='mark'&&typeof d.sy==='string'&&d.sy.startsWith('MARK:')?d.sy.slice(5):kind==='trade'?d.sy:null;
  if(symbol!=='BTCUSD'&&symbol!=='XAUTUSD')return null;
  if(!['string','number'].includes(typeof d.p)||String(d.p).trim()==='')return null;
  const price=Number(d.p),stamp=kind==='trade'?d.t:d.ts;
  if(!['string','number'].includes(typeof stamp)||String(stamp).trim()==='')return null;
  const n=Number(stamp),time=n>1e14?n/1e6:n>1e11?n/1000:n;
  if(!Number.isFinite(price)||price<=0||!Number.isFinite(time)||now-time>30||time-now>5)return null;
  return {symbol,kind,price,time};
 }catch{return null}
}
export function withTradeBar(rows:unknown[],tick:Tick|null,step:number):unknown[]{
 if(!tick||tick.kind!=='trade'||!rows.length)return rows;
 const last=rows[rows.length-1];if(!Array.isArray(last)||last.length<5)return rows;
 const bucket=Math.floor(tick.time/step)*step,t=Number(last[0]);
 if(bucket<t)return rows;
 if(bucket===t)return [...rows.slice(0,-1),[t,last[1],Math.max(Number(last[2]),tick.price),Math.min(Number(last[3]),tick.price),tick.price]];
 // Never invent candles across a gap; the history endpoint will backfill.
 if(bucket===t+step)return [...rows.slice(-149),[bucket,tick.price,tick.price,tick.price,tick.price]];
 return rows;
}
