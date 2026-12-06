import {useEffect,useState,useSyncExternalStore} from 'react';
import {MARKET_SOCKET,parseTick,type Tick,type SymbolName} from './domain/marketStream';
type Market={trade?:Tick;mark?:Tick};
type Snapshot={status:'connecting'|'connected'|'reconnecting';markets:Record<SymbolName,Market>};
let snapshot:Snapshot={status:'connecting',markets:{BTCUSD:{},XAUTUSD:{}}};
const listeners=new Set<()=>void>();let socket:WebSocket|null=null,retry:ReturnType<typeof setTimeout>|undefined,heartbeat:ReturnType<typeof setInterval>|undefined,attempt=0;
function publish(next:Snapshot){snapshot=next;listeners.forEach(f=>f())}
function connect(){
 if(!listeners.size)return;
 publish({...snapshot,status:attempt?'reconnecting':'connecting'});
 const ws=new WebSocket(MARKET_SOCKET);socket=ws;let lastMessage=Date.now();
 ws.onopen=()=>{
  if(socket!==ws)return;
  ws.send(JSON.stringify({type:'subscribe',payload:{channels:[{name:'trades',symbols:['BTCUSD','XAUTUSD']},{name:'mark_price',symbols:['MARK:BTCUSD','MARK:XAUTUSD']}]}}));
  heartbeat=setInterval(()=>{if(Date.now()-lastMessage>45000)ws.close();else if(ws.readyState===WebSocket.OPEN)ws.send(JSON.stringify({type:'ping'}))},20000);
 };
 ws.onmessage=e=>{
  if(socket!==ws)return;lastMessage=Date.now();
  const tick=parseTick(e.data);if(!tick)return;
  attempt=0;const old=snapshot.markets[tick.symbol][tick.kind];if(old&&tick.time<=old.time)return;
  publish({status:'connected',markets:{...snapshot.markets,[tick.symbol]:{...snapshot.markets[tick.symbol],[tick.kind]:tick}}});
 };
 ws.onerror=()=>ws.close();
 ws.onclose=()=>{
  if(socket!==ws)return;clearInterval(heartbeat);socket=null;
  publish({...snapshot,status:'reconnecting'});
  if(listeners.size)retry=setTimeout(connect,Math.min(30000,1000*2**Math.min(attempt++,5))+Math.random()*500);
 };
}
function subscribe(listener:()=>void){listeners.add(listener);if(listeners.size===1)connect();return()=>{listeners.delete(listener);if(!listeners.size){clearTimeout(retry);clearInterval(heartbeat);const old=socket;socket=null;old?.close();snapshot={status:'connecting',markets:{BTCUSD:{},XAUTUSD:{}}};attempt=0}}}
export function useMarketStream(){
 const state=useSyncExternalStore(subscribe,()=>snapshot);
 const [now,N]=useState(Date.now()/1000);useEffect(()=>{const id=setInterval(()=>N(Date.now()/1000),1000);return()=>clearInterval(id)},[]);
 return {...state,now,fresh:(tick:Tick|undefined)=>state.status==='connected'&&!!tick&&now-tick.time<=15&&tick.time-now<=5};
}
