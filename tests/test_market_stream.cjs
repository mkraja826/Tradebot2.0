const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),ts=require('../dashboard-next/node_modules/typescript');
const source=fs.readFileSync(require('node:path').join(__dirname,'../dashboard-next/src/domain/marketStream.ts'),'utf8');
const mod={};new Function('exports',ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS}}).outputText)(mod);
const {parseTick,withTradeBar,MARKET_SOCKET}=mod,now=1796534300;
const mark=(extra={})=>JSON.stringify({type:'mark_price',sy:'MARK:BTCUSD',p:'43800.25',ts:now*1e6,...extra});
test('only demo public socket is configured',()=>assert.equal(MARKET_SOCKET,'wss://socket-ind-pub.testnet.deltaex.org'));
test('mark and trades are distinct, with exchange microsecond timestamps',()=>{
 assert.deepEqual(parseTick(mark(),now),{kind:'mark',symbol:'BTCUSD',price:43800.25,time:now});
 assert.deepEqual(parseTick(JSON.stringify({type:'trades',sy:'XAUTUSD',p:'3750.5',t:now*1e6,ts:(now+1)*1e6}),now),{kind:'trade',symbol:'XAUTUSD',price:3750.5,time:now});
});
test('rejects wrong channels, markets, nonfinite prices and stale/future data',()=>{
 for(const x of [{type:'ticker'},{sy:'BTCUSD'},{sy:'MARK:ETHUSD'},{p:''},{p:0},{p:-1},{p:'Infinity'},{p:true},{ts:(now-31)*1e6},{ts:(now+6)*1e6},{ts:null}])assert.equal(parseTick(mark(x),now),null);
 for(const x of ['{','null','x'.repeat(65537),null,{}])assert.equal(parseTick(x,now),null);
});
test('trade ticks update the current candle high low close, never mark ticks',()=>{
 const rows=[[1200,100,105,95,102]],tick={kind:'trade',symbol:'BTCUSD',price:110,time:1250};
 assert.deepEqual(withTradeBar(rows,tick,60),[[1200,100,110,95,110]]);
 assert.deepEqual(rows,[[1200,100,105,95,102]]);
 assert.equal(withTradeBar(rows,{...tick,kind:'mark'},60),rows);
 assert.deepEqual(withTradeBar(rows,{...tick,price:90},60),[[1200,100,105,90,90]]);
});
test('new trade candles never fabricate missing intervals or rewrite earlier buckets',()=>{
 const rows=[[1200,100,105,95,102]],tick={kind:'trade',symbol:'BTCUSD',price:110,time:1261};
 assert.deepEqual(withTradeBar(rows,tick,60),[...rows,[1260,110,110,110,110]]);
 assert.equal(withTradeBar(rows,{...tick,time:1321},60),rows);
 assert.equal(withTradeBar(rows,{...tick,time:1199},60),rows);
 assert.deepEqual(withTradeBar([],tick,60),[]);
});
test('one shared socket, exact public subscriptions, ordering and cleanup',()=>{
 let sub,get;const sockets=[],timers=new Map();let id=0;
 class WS{static OPEN=1;readyState=1;sent=[];constructor(url){assert.equal(url,MARKET_SOCKET);sockets.push(this)}send(x){this.sent.push(JSON.parse(x))}close(){this.closed=true;this.onclose?.()}}
 const react={useEffect:()=>{},useState:v=>[v,()=>{}],useSyncExternalStore:(s,g)=>{sub=s;get=g;return g()}};
 const code=ts.transpileModule(fs.readFileSync(require('node:path').join(__dirname,'../dashboard-next/src/useMarketStream.ts'),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS}}).outputText;
 const out={};const schedule=f=>{timers.set(++id,f);return id},clear=n=>timers.delete(n);
 new Function('exports','require','WebSocket','setTimeout','clearTimeout','setInterval','clearInterval',code)(out,n=>n==='react'?react:mod,WS,schedule,clear,schedule,clear);
 out.useMarketStream();const off1=sub(()=>{}),off2=sub(()=>{});assert.equal(sockets.length,1);
 const ws=sockets[0];ws.onopen();assert.deepEqual(ws.sent[0],{type:'subscribe',payload:{channels:[{name:'trades',symbols:['BTCUSD','XAUTUSD']},{name:'mark_price',symbols:['MARK:BTCUSD','MARK:XAUTUSD']}]}});
 const time=Date.now()/1000;ws.onmessage({data:mark({ts:time*1e6})});assert.equal(get().status,'connected');const before=get();
 ws.onmessage({data:mark({ts:(time-1)*1e6,p:'1'})});assert.equal(get(),before);
 off1();assert.equal(ws.closed,undefined);ws.close();assert.equal(get().status,'reconnecting');assert.equal(timers.size,1);
 off2();assert.equal(timers.size,0);ws.onmessage({data:mark({ts:(time+1)*1e6})});assert.equal(get().status,'connecting');
});
