"""Static rollback enrollment browser helper, behind existing Access ingress.

No HTTP write endpoint, registration token, database or signer IPC access.
The administrator transfers registration options and result via their console.
"""
HTML=b"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Independent rollback passkey enrollment</title>
<h1>Independent rollback passkey</h1>
<p>Use this page only when you have initiated independent rollback enrollment from your trusted VM console. This does not approve a release.</p>
<label for="options">Registration options from the VM console</label>
<textarea id="options" rows="8" cols="40" autocomplete="off" spellcheck="false"></textarea>
<p><button id="register">Create separate rollback passkey</button></p>
<p id="status" role="status" aria-live="polite"></p>
<label for="result">Registration result (paste directly into the trusted VM console)</label>
<textarea id="result" rows="8" cols="40" readonly spellcheck="false"></textarea>
<p><button id="copy" disabled>Copy registration result</button></p>
<script type="module" src="/admin/approve/rollback-enroll.js"></script>
</html>"""
JS=r"""const $ = id => document.getElementById(id);
const host = "tradingbot.micirql.com";
const decode = s => {
    if (typeof s !== "string" || !/^[A-Za-z0-9_-]{43}$/.test(s)) throw Error("encoding");
    return Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/")+"="),c=>c.charCodeAt(0));
};
const encode = b => {
    let text="";
    const bytes=new Uint8Array(b);
    for (let i=0;i<bytes.length;i+=4096) text+=String.fromCharCode(...bytes.subarray(i,i+4096));
    return btoa(text).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
};
$("register").addEventListener("click",async()=>{
    $("register").disabled=true;
    $("copy").disabled=true;
    $("result").value="";
    try {
        if (!isSecureContext || location.origin !== "https://"+host || !window.PublicKeyCredential)
            throw Error("context");
        const raw=$("options").value;
        if (raw.length>4096) throw Error("options");
        const o=JSON.parse(raw);
        if (o.version!==1 || o.purpose!=="independent_rollback_enrollment" ||
            o.rp?.id!==host || typeof o.user?.name!=="string" ||
            !/^rollback:[A-Za-z0-9_.@-]{1,128}$/.test(o.user.name) ||
            o.user.displayName!=="Recover Trading — independent rollback")
            throw Error("scope");
        const challenge=decode(o.challenge),id=decode(o.user.id);
        if (challenge.length!==32 || id.length!==32) throw Error("length");
        $("options").value="";
        const credential=await navigator.credentials.create({publicKey:{
            challenge,rp:{id:host,name:"Recover Trading"},
            user:{id,name:o.user.name,displayName:o.user.displayName},
            pubKeyCredParams:[{type:"public-key",alg:-7},{type:"public-key",alg:-257}],
            authenticatorSelection:{residentKey:"preferred",userVerification:"required"},
            attestation:"none",timeout:120000
        }});
        if (!credential || credential.type!=="public-key") throw Error("cancelled");
        const r=credential.response;
        const result=JSON.stringify({challenge:o.challenge,response:{
            id:credential.id,rawId:encode(credential.rawId),type:credential.type,
            response:{clientDataJSON:encode(r.clientDataJSON),attestationObject:encode(r.attestationObject)},
            clientExtensionResults:credential.getClientExtensionResults()
        }});
        if(result.length>65536)throw Error("bounded response");
        $("result").value=result;
        $("copy").disabled=false;
        $("status").textContent="Passkey created. Paste the result into the VM console to verify registration. This page has not enrolled or approved anything.";
    }catch{
        $("status").textContent="Registration not completed. Generate fresh console options before retrying.";
    }finally{$("register").disabled=false;}
});
$("copy").addEventListener("click",async()=>{
    try{await navigator.clipboard.writeText($("result").value);}
    catch{$("result").focus();$("result").select();}
});
window.addEventListener("pagehide",()=>{$("options").value="";$("result").value="";});
""".encode("utf-8")
