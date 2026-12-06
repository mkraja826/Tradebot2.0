// Bounded public-data capture. No authentication or private-channel support.
import {writeFileSync} from 'node:fs';
const [environment,symbol,output] = process.argv.slice(2);
const urls = {
  demo: 'wss://socket-ind-pub.testnet.deltaex.org',
  production_public: 'wss://public-socket.india.delta.exchange',
};
if (!(environment in urls) || !/^[CP]-(BTC|ETH)-\d+(?:\.\d+)?-\d{6}$/.test(symbol ?? '') || !output) {
  throw new Error('expected demo|production_public, option symbol, output path');
}
const records=[];
const ws=new WebSocket(urls[environment]);
let done=false;
const finish=(reason)=>{
  if (done) return;
  done=true;
  clearTimeout(timer);
  writeFileSync(output,JSON.stringify({environment,url:urls[environment],symbol,reason,
    execution_enabled:false,records},null,2));
  ws.close();
  console.log(JSON.stringify({environment,reason,messages:records.length,
    orderbook_messages:records.filter(x=>x.message.type==='ob_updates').length}));
};
const timer=setTimeout(()=>finish('bounded_capture_complete'),20000);
ws.addEventListener('open',()=>ws.send(JSON.stringify({type:'subscribe',payload:{channels:[
  {name:'ob_updates',symbols:[symbol]},{name:'ticker',symbols:[symbol]},
]}})));
ws.addEventListener('message',event=>{
  if (done) return;
  if (typeof event.data!=='string' || event.data.length>262144) return finish('oversize_or_binary_message');
  try {
    const message=JSON.parse(event.data);
    records.push({received_at:Date.now()/1000,message});
    if (records.length>=100 || records.filter(x=>x.message.type==='ob_updates').length>=10) finish('bounded_capture_complete');
  } catch {finish('malformed_message');}
});
ws.addEventListener('error',()=>finish('connection_error'));
ws.addEventListener('close',()=>finish('connection_closed'));
