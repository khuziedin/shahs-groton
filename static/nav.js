/* Reconnect watchdog: if the server becomes unreachable (funnel/server blip, sleep,
   network drop), show a thin "Reconnecting…" bar and keep probing. The moment the
   server answers again, reload so the page is fresh — the owner never taps a button.
   Scoped to owner pages (nav.js isn't loaded on the kiosk, which self-heals via its
   own offline punch queue). */
(function () {
  var bar=null, polling=false;
  function showBar(){
    if(bar) return;
    bar=document.createElement('div');
    bar.textContent='Reconnecting…';
    bar.style.cssText='position:fixed;left:0;right:0;top:0;z-index:99999;'
      +'background:#8a5a12;color:#fff;font:600 13px -apple-system,system-ui,sans-serif;'
      +'text-align:center;padding:6px 8px;padding-top:calc(6px + env(safe-area-inset-top,0px));'
      +'box-shadow:0 1px 6px rgba(0,0,0,.3)';
    (document.body||document.documentElement).appendChild(bar);
  }
  function hide(){ if(bar){ bar.remove(); bar=null; } }
  async function probe(){
    try{
      // ANY response (even 401) means the server is back — reload and let the page
      // re-route (to login if the session truly expired).
      await fetch('/api/ping',{cache:'no-store'});
      hide(); polling=false; location.reload(); return;
    }catch(e){ /* still unreachable */ }
    setTimeout(probe, 3000);
  }
  function down(){ showBar(); if(!polling){ polling=true; setTimeout(probe, 1200); } }
  // Auto-detect a dropped connection on ANY fetch, with no per-page changes.
  var _fetch=window.fetch;
  window.fetch=function(){
    return _fetch.apply(this, arguments).then(function(r){ return r; },
      function(err){ down(); throw err; });   // network failure -> start recovery, then re-throw
  };
  window.addEventListener('online', function(){ if(polling) probe(); });
  window.Recover={ down: down };
})();

(function () {
  function svg(p){return '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" width="23" height="23">'+p+'</svg>';}
  var ICON = {
    home:  svg('<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20a1 1 0 0 0 1 1h4v-6h4v6h4a1 1 0 0 0 1-1V9.5"/>'),
    sales: svg('<path d="M4 19h16"/><path d="M7 16V9"/><path d="M12 16V5"/><path d="M17 16v-4"/>'),
    sched: svg('<rect x="3.5" y="4.5" width="17" height="16" rx="2.5"/><path d="M3.5 9h17"/><path d="M8 3v3M16 3v3"/>'),
    inv:   svg('<path d="M3.5 7.5 12 3l8.5 4.5v9L12 21l-8.5-4.5z"/><path d="M3.5 7.5 12 12l8.5-4.5M12 12v9"/>'),
    con:   svg('<path d="M5 6h14M5 12h14M5 18h14"/><circle cx="9" cy="6" r="2.1" fill="var(--surface,#14110e)"/><circle cx="15" cy="12" r="2.1" fill="var(--surface,#14110e)"/><circle cx="8" cy="18" r="2.1" fill="var(--surface,#14110e)"/>')
  };
  var ALL = {
    home:  { href: "/owner",     label: "Home",      icon: ICON.home },
    fin:   { href: "/sales",     label: "Sales",     icon: ICON.sales },
    sched: { href: "/schedule",  label: "Schedule",  icon: ICON.sched },
    inv:   { href: "/inventory", label: "Inventory", icon: ICON.inv },
    con:   { href: "/admin",     label: "Console",   icon: ICON.con }
  };
  var path = location.pathname.replace(/\/$/, "") || "/";

  var css =
    "#mnav{position:fixed;left:0;right:0;bottom:0;z-index:60;display:flex;" +
    "background:rgba(20,17,14,.97);-webkit-backdrop-filter:blur(10px);backdrop-filter:blur(10px);" +
    "border-top:1px solid #2a241d;padding:7px 6px calc(7px + env(safe-area-inset-bottom));" +
    "box-shadow:0 -6px 20px rgba(0,0,0,.35)}" +
    "#mnav a{flex:1;display:flex;flex-direction:column;align-items:center;gap:3px;text-decoration:none;" +
    "color:#9a8f80;font:600 10.5px -apple-system,'Segoe UI',Roboto,Arial,sans-serif;padding:6px 2px;border-radius:13px;transition:color .12s}" +
    "#mnav a .i{display:block}" +
    "#mnav a.on{color:#f0a35e}" +
    "#mnav a.on .i{filter:drop-shadow(0 0 7px rgba(240,163,94,.35))}" +
    "#mnav a:active{background:#241f18}";
  var st = document.createElement("style");
  st.textContent = css;
  document.head.appendChild(st);

  function build(items) {
    var bar = document.createElement("nav");
    bar.id = "mnav";
    items.forEach(function (it) {
      var a = document.createElement("a");
      a.href = it.href;
      var on = (it.href === "/owner") ? (path === "/owner" || path === "/") : (path.indexOf(it.href) === 0);
      if (on) a.className = "on";
      a.innerHTML = it.icon + '<span class="lbl">' + it.label + "</span>";
      bar.appendChild(a);
    });
    function mount() {
      document.body.appendChild(bar);
      try { document.body.style.paddingBottom = "76px"; } catch (e) {}
    }
    if (document.body) mount();
    else document.addEventListener("DOMContentLoaded", mount);
  }

  fetch("/api/whoami", { credentials: "same-origin" })
    .then(function (r) { return r.ok ? r.json() : {}; })
    .then(function (w) {
      build((w && w.owner) ? [ALL.home, ALL.fin, ALL.sched, ALL.inv, ALL.con] : [ALL.inv, ALL.con]);
    })
    .catch(function () { build([ALL.inv, ALL.con]); });
})();
