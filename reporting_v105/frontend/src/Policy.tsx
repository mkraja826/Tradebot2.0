import {useState} from 'react'
import type {Report} from './report'

const prefix='/api/gold/v23/strategies'
const modes=['enabled','shadow','disabled']
async function get(){
 const r=await fetch(prefix,{credentials:'same-origin',cache:'no-store'})
 if(!r.ok)throw Error('Owner authentication required')
 const {policy,csrf}=await r.json()
 if(!csrf||policy?.symbol!=='XAUTUSD'||policy.environment!=='delta_india_demo'||policy.version!=='gold-v23-control.1')throw Error('Policy scope changed')
 return {policy,csrf}
}
export async function saveMode(snapshot:Report,family:string,mode:string){
 const {policy,csrf}=await get()
 const old=policy.settings[family]
 if(!modes.includes(mode)||!old||policy.revision!==snapshot.policy_revision||old.mode!==snapshot.modes[family])
   throw Error('Settings changed. Refresh first.')
 const r=await fetch(prefix+'/policy',{method:'POST',credentials:'same-origin',cache:'no-store',
  headers:{'Content-Type':'application/json','X-Nexus-Storage-CSRF':csrf},
  body:JSON.stringify({family,mode,risk_percent:old.risk_percent,expected_revision:policy.revision})})
 if(!r.ok)throw Error('Change unconfirmed. Refresh before retrying.')
 const saved=await r.json(), readback=(await get()).policy
 if(saved.confirmed!==true||saved.policy?.revision!==readback.revision||readback.settings[family].mode!==mode||
    readback.settings[family].risk_percent!==old.risk_percent)throw Error('Readback changed. Refresh before retrying.')
 return readback.revision
}
export function Policy({s}:{s:Report}){
 const [busy,setBusy]=useState(false),[notice,setNotice]=useState('')
 async function change(k:string,mode:string){
   if(!window.confirm('Set '+k+' to '+mode+' for future demo entries?'))return
   setBusy(true)
   try{const revision=await saveMode(s,k,mode);setNotice('Saved revision '+revision+'. Awaiting the next reporting refresh.')}
   catch(e){setNotice(e instanceof Error?e.message:'Refresh before retrying.')}
   finally{setBusy(false)}
 }
 return <section id="strategy-policy"><h2>Gold strategy controls · Revision {s.policy_revision}</h2>
  <p>Changes apply to future entries. Open positions retain their protection settings.</p>
  <p role="status">{notice}</p><div className="cards">{Object.keys(s.modes).map(k=>
  <section key={k}><h2>{k.replace(/^mark_/,'').replace(/_/g,' ')}</h2><div className="frames">
    {modes.map(m=><button key={m} disabled={busy||!s.runtime_fresh||m===s.modes[k]} aria-pressed={m===s.modes[k]} onClick={()=>change(k,m)}>{m}</button>)}
  </div></section>)}</div></section>
}
