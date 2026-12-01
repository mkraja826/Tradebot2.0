'use strict';
(() => {
  const base = '/btc/approve';
  const status = document.getElementById('status');
  const button = document.getElementById('approve');
  const review = document.getElementById('review');
  const fingerprint = new URLSearchParams(location.search).get('request');
  const decode = value => Uint8Array.from(atob(value.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
  const encode = value => btoa(String.fromCharCode(...new Uint8Array(value))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const canonical = value => JSON.stringify(value, function (key, item) {
    if (item && typeof item === 'object' && !Array.isArray(item))
      return Object.keys(item).sort().reduce((sorted, name) => {sorted[name]=item[name];return sorted;}, {});
    return item;
  });
  const post = async (route, body) => {
    const response = await fetch(base + route, {method:'POST', credentials:'same-origin',
      cache:'no-store', redirect:'error', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    if (!response.ok) throw new Error('Request unavailable, expired or rejected. Refresh the approved review.');
    return response.json();
  };
  let approvedReview;
  const expired = () => !approvedReview || Date.now()/1000 >= approvedReview.request.approval_expires_at;
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      if (expired()) throw new Error('Approval request expired. A fresh review is required.');
      const credential = await navigator.credentials.get({publicKey:{
        challenge:decode(approvedReview.challenge), rpId:approvedReview.rp_id,
        allowCredentials:approvedReview.credential_ids.map(id => ({type:'public-key',id:decode(id)})),
        userVerification:'required', timeout:Math.max(1,Math.min(60000,(approvedReview.request.approval_expires_at-Date.now()/1000)*1000))}});
      if (!credential) throw new Error('Passkey interaction was not completed.');
      const response=credential.response;
      const assertion={id:credential.id,rawId:encode(credential.rawId),type:'public-key',response:{
        clientDataJSON:encode(response.clientDataJSON),authenticatorData:encode(response.authenticatorData),
        signature:encode(response.signature),userHandle:response.userHandle ? encode(response.userHandle) : null}};
      const receipt=await post('/complete',{fingerprint,assertion});
      if (receipt.fingerprint !== fingerprint || receipt.transmission_enabled !== false || receipt.status !== 'assertion_received')
        throw new Error('Unexpected approval receipt. Do not retry.');
      status.textContent='Passkey assertion received. Independent activation verification is pending. Trading remains disabled.';
    } catch (error) {
      status.textContent=error.name==='NotAllowedError' ? 'Passkey cancelled or unavailable. Review remains unapproved.' : error.message;
    }
  });
  (async () => {
    try {
      if (location.origin !== 'https://tradingbot.micirql.com' || !/^[a-f0-9]{64}$/.test(fingerprint || ''))
        throw new Error('Open the exact protected approval URL.');
      approvedReview=await post('/review',{fingerprint});
      if (approvedReview.fingerprint !== fingerprint || approvedReview.transmission_enabled !== false ||
          approvedReview.rp_id !== 'tradingbot.micirql.com' || approvedReview.user_verification !== 'required')
        throw new Error('Approval scope mismatch.');
      const bytes=new TextEncoder().encode(canonical(approvedReview.request));
      const bound=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)), x => x.toString(16).padStart(2,'0')).join('');
      const expectedChallenge=encode(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('recover-btc-v3-activation-v1\0'+canonical(approvedReview.request))));
      if (bound !== fingerprint || expectedChallenge !== approvedReview.challenge) throw new Error('Displayed review is not bound to this passkey challenge.');
      review.textContent=JSON.stringify(approvedReview.request,null,2);
      if (expired()) throw new Error('Approval request expired.');
      status.textContent='Review the complete authorization scope, then approve with your passkey.';
      button.disabled=false;
      setTimeout(() => {button.disabled=true;status.textContent='Approval request expired. A fresh review is required.';},
        Math.max(1,(approvedReview.request.approval_expires_at-Date.now()/1000)*1000));
    } catch (error) {status.textContent=error.message;}
  })();
})();
