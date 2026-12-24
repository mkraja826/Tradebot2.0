// Run on the review machine with a frozen, sanitized snapshot. No browser session.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import {build} from 'esbuild'
import {createRequire} from 'node:module'
import React from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
const doc=JSON.parse(fs.readFileSync(process.argv[2])).snapshot
const res=await build({stdin:{contents:"export * from './src/main';export * from './src/report';export * from './src/Policy'",resolveDir:process.cwd()},
 bundle:true,write:false,loader:{'.css':'empty'},platform:'node',external:['react','react-dom','react-dom/client','react/jsx-runtime'],
 format:'cjs',jsx:'automatic'})
const mod={exports:{}}
Function('require','module','exports',res.outputFiles[0].text)(createRequire(import.meta.url),mod,mod.exports)
const {decode,Page,pages,readReport,saveMode}=mod.exports
const data=decode(doc,doc.as_of)
Date.now=()=>doc.as_of*1000
for(const bad of [{symbol:'wrong'},{release:{}},{performance:{}},{as_of:0},{modes:{}},{trades:[{}]}])
 assert.throws(()=>decode({...doc,...bad}))
assert.throws(()=>decode(doc,doc.as_of+61))
for(const status of [401,403,503]){
 global.fetch=async()=>({ok:false,status})
 await assert.rejects(readReport(new AbortController().signal))
}
assert.equal(pages.length,7)
for(const active of pages){
 const html=renderToStaticMarkup(React.createElement(Page,{active,data,feeds:{},refresh(){}}))
 assert.ok(html.includes(active.title)&&html.includes(doc.snapshot_id.slice(0,12)))
 assert.ok(html.includes(doc.controller)&&html.includes(doc.position_state))
 assert.ok(html.includes(doc.performance.net_usd.toFixed(2))&&html.includes(doc.performance.fees_usd.toFixed(2)))
 assert.ok(html.includes(doc.performance.closed+' closed'))
 if(active.id==='strategies'){
   for(const k of Object.keys(doc.modes))assert.ok(html.includes(k.slice(5).replaceAll('_',' ')))
   assert.ok(html.includes('Historical shadow')&&html.includes('Revision '+doc.policy_revision))
 }
 if(active.id==='analytics')assert.ok(html.includes('Trade journal')&&html.includes('Funding')&&html.includes('verified_as_observed'))
 if(['analytics','strategies'].includes(active.id)&&doc.archive){
  assert.ok(html.includes('Historical Gold V2.2')&&html.includes(doc.archive.trades[0].strategy))
 }
 if(active.id==='wallet')assert.ok(html.includes('Transaction history')&&html.includes('commission'))
 if(active.id==='intelligence'&&doc.scanner_fresh)assert.ok(html.includes(doc.scan_utc))
 if(active.id==='intelligence')assert.ok(html.includes('Decision evidence')&&html.includes('Tape continuity'))
 console.log('PASS',active.id)
}
const family=Object.keys(doc.modes)[0]
const old={version:'gold-v23-control.1',environment:'delta_india_demo',symbol:'XAUTUSD',revision:doc.policy_revision,
 settings:{[family]:{mode:doc.modes[family],risk_percent:77}}}
const next={...old,revision:old.revision+1,settings:{[family]:{mode:'shadow',risk_percent:77}}}
let writes=0
global.fetch=async(path,options)=>{
 assert.equal(options.credentials,'same-origin')
 if(options.method==='POST'){
   assert.equal(options.headers['X-Nexus-Storage-CSRF'],'fixture')
   assert.deepEqual(JSON.parse(options.body),{family,mode:'shadow',expected_revision:old.revision,risk_percent:77})
   writes++
 }
 return {ok:true,json:async()=>({csrf:'fixture',policy:writes?next:old,confirmed:true})}
}
assert.equal(await saveMode(doc,family,'shadow'),next.revision)
await assert.rejects(saveMode(doc,family,'shadow'))
assert.equal(writes,1)
console.log('PASS policy fixture, CSRF, preserved risk, revision and readback')
