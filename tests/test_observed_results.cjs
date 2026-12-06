const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const ts=require('../dashboard-next/node_modules/typescript');
const source=fs.readFileSync(require('node:path').join(__dirname,'../dashboard-next/src/domain/observedResults.ts'),'utf8');
const compiled=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS}}).outputText;
const mod={};new Function('exports',compiled)(mod);
const {summarizeObserved,money,openPnl,preciseSum,INCEPTION}=mod;
const day=86400000,start=INCEPTION+day;
const range={start,endExclusive:start+day};
const episode=(net,overrides={})=>({opened:INCEPTION/1000+10,closed:start/1000+10,direction:'LONG',net_before_funding:net,gross_pnl:net===null?null:net+.25,fees:net===null?null:.25,quantity:1,entry_price:100,...overrides});
test('selected dates use closing time, with inception protection and exclusive end',()=>{
 const s=summarizeObserved([episode(10),episode(50,{opened:INCEPTION/1000-1}),episode(100,{closed:range.endExclusive/1000}),episode(200,{closed:start/1000-1})],range);
 assert.equal(s.rows.length,1);assert.equal(s.net,10);
});
test('fees are included once; gain loss break-even and unknown denominators agree',()=>{
 const s=summarizeObserved([episode(10),episode(-4),episode(0),episode(null)],range);
 assert.equal(s.net,6);assert.equal(s.wins,1);assert.equal(s.losses,1);assert.equal(s.even,1);assert.equal(s.unknown,1);
 assert.ok(Math.abs(s.winRate-100/3)<1e-12);assert.equal(s.average,2);assert.equal(s.gross,6.75);assert.equal(s.fees,.75);
 assert.equal(s.gross-s.fees,s.net);assert.equal(s.gain,10);assert.equal(s.loss,-4);
});
test('missing fee details do not become zero or get subtracted from reported net',()=>{
 const s=summarizeObserved([episode(5,{fees:null,gross_pnl:null})],range);
 assert.equal(s.net,5);assert.equal(s.fees,null);assert.equal(s.gross,null);assert.equal(s.completeCosts,false);
});
test('inconsistent and conflicting results are unverified, not profits',()=>{
 const s=summarizeObserved([episode(10,{gross_pnl:100}),episode(15,{pnl_check:'conflicting_duplicate'})],range);
 assert.equal(s.net,null);assert.equal(s.winRate,null);assert.equal(s.unknown,2);assert.equal(s.series[0].net,null);assert.equal(s.series[0].cumulative,null);
});
test('empty history and true zero are distinct',()=>{
 assert.equal(summarizeObserved([],range).net,null);
 const s=summarizeObserved([episode(0)],range);assert.equal(s.net,0);assert.equal(s.even,1);assert.equal(s.winRate,0);
});
test('sub-cent and tiny gains are not displayed as zero',()=>{
 assert.match(money(.004,true),/0\.004/);assert.equal(money(.000001,true),'+<$0.0001');assert.equal(money(null),'—');
 assert.equal(money(0,true),'$0.00');
});
test('unrealized profit is separate and requires complete fresh position detail',()=>{
 assert.equal(openPnl({position_count:0}),0);assert.equal(openPnl(null),null);
 assert.equal(openPnl({position_count:0,positions:[{unrealized_pnl:4}]}),null);
 assert.equal(openPnl({position_count:2,positions:[{unrealized_pnl:4}]}),null);
 assert.equal(openPnl({position_count:1,positions:[{unrealized_pnl:null}]}),null);
 assert.equal(openPnl({position_count:2,positions:[{unrealized_pnl:4},{unrealized_pnl:-1}]}),3);
});
test('compensated totals retain small amounts amid cancellation',()=>{assert.equal(preciseSum([1e16,1,-1e16]),1)});
test('fees can include a signed rebate without absolute-value distortion',()=>{
 const s=summarizeObserved([episode(10.5,{gross_pnl:10,fees:-.5})],range);assert.equal(s.net,10.5);assert.equal(s.fees,-.5);
});
test('a cent-level cost discrepancy is not hidden by a large gross amount',()=>{
 const s=summarizeObserved([episode(99999999.51,{gross_pnl:100000000,fees:.5})],range);
 assert.equal(s.net,null);assert.equal(s.unknown,1);
});
