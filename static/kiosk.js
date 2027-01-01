"use strict";
(function(){
  const $=(s,r=document)=>r.querySelector(s);
  const el=(t,c,txt)=>{const e=document.createElement(t);if(c)e.className=c;if(txt!=null)e.textContent=txt;return e;};
  const pad2=n=>String(n).padStart(2,"0");
  function toast(m){const t=$("#toast");t.textContent=m;t.classList.add("show");clearTimeout(t._t);t._t=setTimeout(()=>t.classList.remove("show"),2600);}
  function hhmm(sec){return new Date(sec*1000).toLocaleTimeString(undefined,{hour:"numeric",minute:"2-digit"});}
  function durClock(ms){const t=Math.max(0,Math.floor(ms/1000));const h=Math.floor(t/3600),m=Math.floor(t%3600/60);return h+"h "+pad2(m)+"m";}
  function initials(n){return (n||"?").split(" ").map(x=>x[0]).slice(0,2).join("").toUpperCase();}

  const S={state:null,pin:"",mode:"pad",emp:null,photoOn:false};

  // Kiosk device key: a localStorage backup of the trusted-clock credential, sent as a
  // header so clocking keeps working even if the browser evicts the httponly cookie.
  var KKEY="shahs_kiosk_key";
  function kkget(){ try{ return localStorage.getItem(KKEY)||""; }catch(e){ return ""; } }
  function kkset(v){ try{ if(v) localStorage.setItem(KKEY,v); }catch(e){} }
  function kheaders(h){ h=h||{}; var k=kkget(); if(k) h["X-Kiosk-Key"]=k; return h; }
  async function tryHealKey(){
    // If the device still has a valid cookie (or key header), refill the localStorage
    // backup from the server. Silent no-op on the open LAN or an un-set-up device.
    try{
      var r=await fetch("/api/kiosk/key",{credentials:"same-origin",headers:kheaders({})});
      if(r.ok){ var j=await r.json(); if(j&&j.key){ kkset(j.key); return true; } }
    }catch(e){}
    return false;
  }

  async function api(path,opts){
    opts=opts||{}; opts.credentials="same-origin"; opts.headers=kheaders(opts.headers);
    const r=await fetch(path,opts);
    let j={}; try{ j=await r.json(); }catch(e){ j={}; }
    j.__status=r.status; j.__ok=r.ok;
    return j;
  }

  async function load(){
    tryHealKey();   // fire-and-forget: keep the localStorage key backup topped up
    try{ S.state=await api("/api/state"); S.photoOn=!!S.state.photo_on_punch;
      $("#storeName").textContent=(S.state.store||"Shah's Halal").split("—")[0].trim();
      if(S.mode==="pad")renderPad(); renderRoster();
      if(S.photoOn)initCam();
    }catch(e){
      // Offline / brain unreachable: keep the PIN pad fully usable — punches are
      // saved on this tablet and sync automatically when the connection returns.
      if(S.mode==="pad") renderPad();
      const m=$("#padmsg"); if(m){ m.textContent="Offline — clock-ins are saved and will sync automatically."; m.style.color="#b0893a"; }
      updatePending();
    }
  }

  /* ---- PIN pad ---- */
  function renderPad(){
    S.mode="pad"; const c=$("#padCard"); c.innerHTML="";
    const head=el("div","pad-head"); head.innerHTML='<h2>Enter your PIN</h2><span class="hint">Clock in &amp; out</span>'; c.appendChild(head);
    const disp=el("div","pindisp"); disp.id="pindisp";
    for(let i=0;i<4;i++){const d=el("div","pindot");if(i<S.pin.length)d.classList.add("on");disp.appendChild(d);}
    c.appendChild(disp);
    const msg=el("div","padmsg");msg.id="padmsg";c.appendChild(msg);
    const keys=el("div","keys");
    ["1","2","3","4","5","6","7","8","9","clear","0","go"].forEach(k=>{
      let b;
      if(k==="clear"){b=el("button","key alt","Clear");b.onclick=()=>{S.pin="";renderPad();};}
      else if(k==="go"){b=el("button","key go","Enter");b.onclick=submit;b.disabled=S.pin.length<3;}
      else{b=el("button","key",k);b.onclick=()=>{if(S.pin.length<6){S.pin+=k;renderPad();if(S.pin.length>=4)submit();}};}
      keys.appendChild(b);
    });
    c.appendChild(keys);
  }

  async function submit(){
    if(S.pin.length<3)return;
    let photo=null;
    if(S.photoOn)photo=grab();
    const pin=S.pin;
    const body=JSON.stringify({pin,photo});
    const hdr={"Content-Type":"application/json"};
    let res;
    try{
      res=await api("/api/punch",{method:"POST",headers:hdr,body:body});
    }catch(e){
      // Can't reach the brain — record it on this device and sync when it's back.
      queuePunch(pin); S.pin=""; showQueued(); return;
    }
    if(res.__status===401){
      // Trusted-clock credential lost. Try to refill it from the server, then retry once.
      if(await tryHealKey()){
        try{ res=await api("/api/punch",{method:"POST",headers:hdr,body:body}); }
        catch(e){ queuePunch(pin); S.pin=""; showQueued(); return; }
      }
      if(res.__status===401){ S.pin=""; showNeedsSetup(); return; }
    }
    if(!res.ok){
      const d=$("#pindisp"); if(d){d.classList.add("err");setTimeout(()=>d.classList.remove("err"),400);}
      const m=$("#padmsg"); if(m)m.textContent=res.error||"Not recognized — try again or see the manager.";
      S.pin=""; setTimeout(()=>{if(S.mode==="pad")renderPad();},500); return;
    }
    S.pin=""; showDone(res.name,res.action==="in");
    load(); flushQueue();
  }

  /* ---- offline punch queue (clock-in always works) ---- */
  var QKEY="shahs_punch_queue";
  function qget(){ try{ return JSON.parse(localStorage.getItem(QKEY)||"[]"); }catch(e){ return []; } }
  function qset(a){ try{ localStorage.setItem(QKEY, JSON.stringify(a)); }catch(e){} }
  function queuePunch(pin){
    var a=qget();
    a.push({pin:pin, at:Math.floor(Date.now()/1000),
            cid:(Date.now().toString(36)+Math.random().toString(36).slice(2,8))});
    qset(a);
  }
  var _flushing=false;
  async function flushQueue(){
    if(_flushing) return;
    var a=qget(); if(!a.length){ updatePending(); return; }
    _flushing=true;
    try{
      var opts=function(){ return {method:"POST",credentials:"same-origin",
        headers:kheaders({"Content-Type":"application/json"}), body:JSON.stringify({events:a})}; };
      var r=await fetch("/api/punch/sync",opts());
      if(r.status===401){ await tryHealKey(); r=await fetch("/api/punch/sync",opts()); }
      if(r.ok){
        var j=await r.json(); var done={};
        (j.results||[]).forEach(function(x){ if(x.cid) done[x.cid]=true; });
        qset(qget().filter(function(e){ return !done[e.cid]; }));
      }
    }catch(e){ /* still offline — keep the queue */ }
    _flushing=false; updatePending();
  }
  function updatePending(){
    var n=qget().length; var b=$("#pendingBadge");
    if(b){ if(n){ b.style.display=""; b.textContent=n+" punch"+(n>1?"es":"")+" waiting to sync"; } else b.style.display="none"; }
  }

  function showNeedsSetup(){
    // Honest failure: the clock lost its trusted-device credential. Do NOT pretend the
    // punch was saved — tell staff to get the manager so punches aren't silently lost.
    S.mode="done"; const c=$("#padCard"); c.innerHTML="";
    const d=el("div","done out");
    d.innerHTML='<div class="ring"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M12 8v5M12 16h.01"/><circle cx="12" cy="12" r="9"/></svg></div>'
      +'<h2>Tablet needs re-activation</h2><p>This clock was signed out. Ask the manager to re-open it from the owner login → Kiosk setup. <b>Your punch was not saved.</b></p>';
    c.appendChild(d);
    clearTimeout(S._t); S._t=setTimeout(()=>{S.mode="pad";renderPad();},6000);
  }

  function showDone(name,wasIn){
    S.mode="done"; const c=$("#padCard"); c.innerHTML="";
    const d=el("div","done "+(wasIn?"in":"out"));
    d.innerHTML='<div class="ring">'+(wasIn
      ?'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M20 6L9 17l-5-5"/></svg>'
      :'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M18 6L6 18M6 6l12 12"/></svg>')
      +'</div><h2>'+(wasIn?"Clocked in":"Clocked out")+'</h2><p>'+name+" · "+hhmm(Date.now()/1000)+"</p>";
    c.appendChild(d);
    clearTimeout(S._t); S._t=setTimeout(()=>{S.mode="pad";renderPad();},3000);
  }

  function showQueued(){
    S.mode="done"; const c=$("#padCard"); c.innerHTML="";
    const d=el("div","done in");
    d.innerHTML='<div class="ring"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M12 7v5l3 2"/><circle cx="12" cy="12" r="9"/></svg></div>'
      +'<h2>Recorded</h2><p>Saved on this tablet — will sync automatically when the connection is back.</p>';
    c.appendChild(d); updatePending();
    clearTimeout(S._t); S._t=setTimeout(()=>{S.mode="pad";renderPad();},3200);
  }

  function renderRoster(){
    const list=$("#onList"),cnt=$("#onCount");const on=(S.state&&S.state.roster)||[];
    cnt.textContent=on.length; list.innerHTML="";
    if(!on.length){list.innerHTML='<div class="emptyroster">No one is clocked in right now.</div>';return;}
    on.forEach(p=>{
      const r=el("div","onrow");
      // Who's clocked in only — no elapsed time shown on the kiosk.
      r.innerHTML='<div class="av">'+initials(p.name)+'</div><div class="nm">'+p.name+'</div><div class="dot-in" title="Clocked in"></div>';
      list.appendChild(r);
    });
  }

  function tick(){
    const n=new Date();
    $("#liveTime").textContent=n.toLocaleTimeString(undefined,{hour:"numeric",minute:"2-digit"});
    $("#liveDate").textContent=n.toLocaleDateString(undefined,{weekday:"long",month:"long",day:"numeric"});
    document.querySelectorAll("[data-since]").forEach(x=>{x.textContent=durClock(Date.now()-Number(x.dataset.since)*1000);});
  }

  /* ---- optional photo on punch ---- */
  let camStream=null;
  async function initCam(){
    try{ camStream=await navigator.mediaDevices.getUserMedia({video:{facingMode:"user"}}); $("#cam").srcObject=camStream; }
    catch(e){ S.photoOn=false; }
  }
  function grab(){
    try{ const v=$("#cam"),cv=$("#canvas"); if(!v.videoWidth)return null;
      cv.width=320; cv.height=Math.round(320*v.videoHeight/v.videoWidth);
      cv.getContext("2d").drawImage(v,0,0,cv.width,cv.height); return cv.toDataURL("image/jpeg",0.6);
    }catch(e){return null;}
  }

  /* ---- keep screen awake (belt-and-suspenders with the kiosk app) ---- */
  async function keepAwake(){
    try{ if("wakeLock" in navigator){ const wl=await navigator.wakeLock.request("screen");
      document.addEventListener("visibilitychange",()=>{if(document.visibilityState==="visible")navigator.wakeLock.request("screen").catch(()=>{});});
    }}catch(e){}
  }

  // Register the service worker so the clock-in screen loads even when the brain
  // is unreachable (cached shell + the offline punch queue above).
  if("serviceWorker" in navigator){
    try{ navigator.serviceWorker.register("/sw.js",{scope:"/"}).catch(function(){}); }catch(e){}
  }

  tick(); setInterval(tick,1000);
  setInterval(renderRoster,30000);     // refresh elapsed/roster
  setInterval(load,60000);             // re-sync from server each minute
  // Offline-punch sync: on load, whenever the connection returns, and every 20s.
  setInterval(flushQueue,20000);
  window.addEventListener("online", flushQueue);
  flushQueue();
  keepAwake(); load();
})();
