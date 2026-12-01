// Execute the actual production browser asset with a deterministic DOM and
// WebAuthn boundary. No network, browser profile, real passkey or broker access.
const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const crypto=require('node:crypto');
const source=fs.readFileSync(__dirname+'/demo_approval.js','utf8');
const canonical=o=>JSON.stringify(o,Object.keys(o).sort());
const request={action:'activate_btc_v3_demo',approval_expires_at:Date.now()/1000+120,revision:'a'.repeat(40)};
const fingerprint=crypto.createHash('sha256').update(canonical(request)).digest('hex');
const challenge=crypto.createHash('sha256').update('recover-btc-v3-activation-v1\0'+canonical(request)).digest('base64url');
const fixture=async({cancel=false,origin='https://tradingbot.micirql.com',tamper=false}={})=>{
  const elements={status:{},review:{},approve:{disabled:true,addEventListener:(name,fn)=>elements.approve.click=fn}};
  const calls=[];let credentials=0;
  const response={fingerprint,request:tamper?{...request,revision:'b'.repeat(40)}:request,challenge,
    rp_id:'tradingbot.micirql.com',user_verification:'required',credential_ids:['dGVzdA'],transmission_enabled:false};
  const context={document:{getElementById:id=>elements[id]},location:{origin,search:'?request='+fingerprint},
    URLSearchParams,Uint8Array,TextEncoder,crypto:crypto.webcrypto,atob,btoa,Date,setTimeout:()=>{},
    fetch:async(url,options)=>{calls.push({url,options});return {ok:true,json:async()=>url.endsWith('/review')?response:
      {fingerprint,status:'assertion_received',transmission_enabled:false}};},
    navigator:{credentials:{get:async options=>{credentials++;assert.equal(options.publicKey.userVerification,'required');
      assert.equal(options.publicKey.rpId,'tradingbot.micirql.com');
      if(cancel)throw Object.assign(new Error(),{name:'NotAllowedError'});
      return {id:'dGVzdA',rawId:Uint8Array.from([116,101,115,116]).buffer,response:{
        clientDataJSON:new Uint8Array([1]).buffer,authenticatorData:new Uint8Array([2]).buffer,
        signature:new Uint8Array([3]).buffer,userHandle:null}};}}}};
  vm.runInNewContext(source,context);
  for(let i=0;i<10&&elements.approve.disabled&&!(elements.status.textContent||'').includes('bound');i++)
    await new Promise(resolve=>setTimeout(resolve,10));
  return {elements,calls,credentials:()=>credentials};
};
test('actual asset requests required-UV passkey only after review, then submits once',async()=>{
  const f=await fixture();assert.equal(f.elements.approve.disabled,false);
  assert.equal(f.credentials(),0);assert.match(f.elements.review.textContent,/activate_btc_v3_demo/);
  await f.elements.approve.click();assert.equal(f.credentials(),1);assert.equal(f.calls.length,2);
  assert.equal(f.calls[1].url,'/btc/approve/complete');assert.equal(f.calls[1].options.redirect,'error');
  assert.equal(JSON.parse(f.calls[1].options.body).fingerprint,fingerprint);
  assert.equal(f.elements.approve.disabled,true);assert.match(f.elements.status.textContent,/Trading remains disabled/);
});
test('cancel never submits an assertion',async()=>{
  const f=await fixture({cancel:true});await f.elements.approve.click();assert.equal(f.calls.length,1);
  assert.match(f.elements.status.textContent,/cancelled/);
});
test('wrong origin never fetches or invokes passkey',async()=>{
  const f=await fixture({origin:'https://evil.example'});assert.equal(f.calls.length,0);assert.equal(f.credentials(),0);
  assert.equal(f.elements.approve.disabled,true);
});
test('displayed scope tampering blocks the passkey button',async()=>{
  const f=await fixture({tamper:true});assert.equal(f.elements.approve.disabled,true);assert.equal(f.credentials(),0);
  assert.match(f.elements.status.textContent,/not bound/);
});
