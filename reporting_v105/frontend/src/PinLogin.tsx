import {useState} from 'react';
import {LockKeyhole} from 'lucide-react';
export function PinLogin({mode,onSuccess}:{mode:'setup'|'login'|'change';onSuccess:()=>void}){
 const [enrollment,setEnrollment]=useState('');
 const [pin,setPin]=useState(''),[confirm,setConfirm]=useState(''),[current,setCurrent]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const field=(label:string,value:string,update:(v:string)=>void)=><label>{label}<input type="password" inputMode="numeric" autoComplete={mode==='login'?'current-password':'off'} pattern="[0-9]{6,12}" minLength={6} maxLength={12} required value={value} onChange={e=>update(e.target.value.replace(/[^0-9]/g,''))}/></label>;
 return <div className="pin-screen"><section className="pin-panel"><LockKeyhole size={32}/><h1>RECOVER GOLD</h1><p>Private dashboard access</p><form onSubmit={async e=>{e.preventDefault();setError('');if(mode!=='login'&&pin!==confirm){setError('PINs do not match');return}setBusy(true);try{const r=await fetch('/api/pin/'+mode,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({pin,...(mode==='setup'?{enrollment_code:enrollment}:{}),...(mode==='change'?{current}:{})})});if(!r.ok){setError('Request rejected. Check your PIN or try again later.');return}setPin('');setConfirm('');setCurrent('');onSuccess()}catch{setError('Connection unavailable')}finally{setBusy(false)}}}>
 {mode==='setup'&&<label>One-time enrollment code<input type="password" required autoComplete="off" maxLength={128} value={enrollment} onChange={e=>setEnrollment(e.target.value)}/></label>}
 {mode==='change'&&field('Current PIN',current,setCurrent)}
 {field(mode==='login'?'Enter PIN':'Choose new PIN',pin,setPin)}
 {mode!=='login'&&field('Confirm PIN',confirm,setConfirm)}
 {error&&<p role="alert">{error}</p>}<button disabled={busy} type="submit">{busy?'Please wait…':mode==='login'?'Unlock dashboard':mode==='setup'?'Set personal PIN':'Change PIN'}</button></form></section></div>
}
