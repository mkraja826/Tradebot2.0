const link=document.createElement("a");
link.href="/strategy-controls";link.textContent="Enable / pause strategies";link.setAttribute("aria-label","Open Gold strategy controls");
Object.assign(link.style,{position:"fixed",right:"18px",bottom:"22px",zIndex:"30",padding:"12px 16px",borderRadius:"12px",background:"#2563eb",color:"white",fontFamily:"system-ui,sans-serif",fontWeight:"600",fontSize:"14px",textDecoration:"none",boxShadow:"0 4px 20px #0005"});
function update(){link.hidden=!["#strategies","#control"].includes(location.hash);}
document.body.append(link);window.addEventListener("hashchange",update);update();
