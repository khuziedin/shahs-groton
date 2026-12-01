// ==UserScript==
// @name         Shah's Halal — Live Sales Feeder
// @namespace    shahs-groton
// @version      2.0
// @description  Live feeder: captures today's sales off your POS / DoorDash / Uber Eats / Grubhub dashboards (prefers the real data behind the page) and sends them to the shop tablet.
// @match        https://mypospointe.com/*
// @match        https://*.mypospointe.com/*
// @match        https://*.doordash.com/*
// @match        https://*.ubereats.com/*
// @match        https://*.grubhub.com/*
// @grant        GM_xmlhttpRequest
// @grant        GM_setValue
// @grant        GM_getValue
// @grant        GM_addStyle
// @connect      localhost-0.tailef128a.ts.net
// @connect      10.1.10.119
// @run-at       document-start
// @noframes
// ==/UserScript==

(function () {
  "use strict";

  var DEFAULT_URL = "https://localhost-0.tailef128a.ts.net";
  var EVERY = 30000;
  var RELOAD_EVERY = 180000;
  var loadedAt = Date.now();

  var CHAN = [
    ["mypospointe", "pos", "POS / in-store"],
    ["doordash", "doordash", "DoorDash"],
    ["ubereats", "ubereats", "Uber Eats"],
    ["grubhub", "grubhub", "Grubhub"]
  ];
  var host = location.hostname, chan = null;
  for (var i = 0; i < CHAN.length; i++) if (host.indexOf(CHAN[i][0]) !== -1) { chan = { key: CHAN[i][1], label: CHAN[i][2] }; break; }
  if (!chan) return;

  function get(k, d) { try { return GM_getValue(k, d); } catch (e) { return d; } }
  function set(k, v) { try { GM_setValue(k, v); } catch (e) {} }

  // ---- capture the JSON the dashboard fetches (runs in YOUR session, so no bot blocks) ----
  var DATA = {};
  var SALISH = /sale|net|gross|total|revenue|today|subtotal|amount|earning|payout/i;
  var BADISH = /count|order|qty|quantit|\bid\b|ident|time|date|lat|lng|long|zip|phone|year|index|rating|rank|percent|pct|tax\b|fee\b|tip/i;
  function absorb(obj, path, depth) {
    if (depth > 8 || obj == null) return;
    if (typeof obj === "number") { if (isFinite(obj)) DATA[path] = { v: obj, ts: Date.now() }; return; }
    if (typeof obj === "string") { if (/^-?\$?\s?\d[\d,]*(\.\d+)?$/.test(obj.trim())) { var n = parseFloat(obj.replace(/[^0-9.\-]/g, "")); if (isFinite(n)) DATA[path] = { v: n, ts: Date.now() }; } return; }
    if (typeof obj !== "object") return;
    var keys = Object.keys(obj); if (keys.length > 200) keys = keys.slice(0, 200);
    for (var i = 0; i < keys.length; i++) absorb(obj[keys[i]], path ? (path + "." + keys[i]) : keys[i], depth + 1);
  }
  function feed(text) {
    if (!text || text.length > 2000000) return;
    var t = text.trim(); if (t[0] !== "{" && t[0] !== "[") return;
    try { absorb(JSON.parse(t), "", 0); } catch (e) {}
    if (Object.keys(DATA).length > 6000) DATA = {};
  }
  try {
    var of = window.fetch;
    if (of) window.fetch = function () {
      return of.apply(this, arguments).then(function (r) { try { r.clone().text().then(feed).catch(function () {}); } catch (e) {} return r; });
    };
    var oo = XMLHttpRequest.prototype.open, os = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function () { try { this.__u = arguments[1]; } catch (e) {} return oo.apply(this, arguments); };
    XMLHttpRequest.prototype.send = function () {
      try { this.addEventListener("load", function () { try { if (typeof this.responseText === "string") feed(this.responseText); } catch (e) {} }); } catch (e) {}
      return os.apply(this, arguments);
    };
  } catch (e) {}

  function approx(a, b) { return Math.abs(a - b) < 0.015 || Math.round(a * 100) === Math.round(b * 100); }
  function findData(val) {
    var cents = val * 100, best = null;
    for (var p in DATA) {
      var x = DATA[p].v, scale = approx(x, val) ? 1 : (approx(x, cents) ? 100 : 0);
      if (!scale) continue;
      var good = SALISH.test(p) && !BADISH.test(p);
      if (good) return { path: p, scale: scale };
      if (!best) best = { path: p, scale: scale };
    }
    return best;
  }

  function cssPath(el) {
    if (!el || el.nodeType !== 1) return null;
    if (el.id) return "#" + CSS.escape(el.id);
    var parts = [];
    while (el && el.nodeType === 1 && parts.length < 8) {
      if (el.id) { parts.unshift("#" + CSS.escape(el.id)); break; }
      var sel = el.nodeName.toLowerCase(), p = el.parentNode;
      if (p && p.children) {
        var same = Array.prototype.filter.call(p.children, function (c) { return c.nodeName === el.nodeName; });
        if (same.length > 1) sel += ":nth-of-type(" + (Array.prototype.indexOf.call(same, el) + 1) + ")";
      }
      parts.unshift(sel); el = el.parentNode;
    }
    return parts.join(" > ");
  }
  function amountOf(el) {
    if (!el) return null;
    var t = (el.innerText || el.textContent || "").replace(/ /g, " ").trim();
    var m = t.match(/-?\$?\s?\d[\d,]*(?:\.\d+)?/);
    return m ? m[0].replace(/[^0-9.\-]/g, "") : null;
  }

  function readValue() {
    var raw = get("loc_" + chan.key, "");
    if (!raw) return { ok: false, why: "not taught yet" };
    var loc; try { loc = JSON.parse(raw); } catch (e) { loc = { type: "dom", sel: raw }; }
    if (loc.type === "json") {
      var d = DATA[loc.path];
      if (d) return { ok: true, value: (d.v / (loc.scale || 1)).toFixed(2), src: "data" };
      var sel2 = loc.sel;
      if (sel2) { var el2 = document.querySelector(sel2); var v2 = amountOf(el2); if (v2 !== null) return { ok: true, value: v2, src: "tile" }; }
      return { ok: false, why: "waiting for data…" };
    }
    var el; try { el = document.querySelector(loc.sel); } catch (e) { el = null; }
    if (!el) return { ok: false, why: "number moved — re-teach" };
    var v = amountOf(el);
    if (v === null) return { ok: false, why: "no number — re-teach" };
    return { ok: true, value: v, src: "tile" };
  }

  var panel, valEl, statusEl, srcEl, teaching = false;

  function startTeach() {
    if (teaching) return;
    teaching = true;
    status("👉 click the today's-sales number on the page");
    var last = null;
    function over(e) { if (last) last.classList.remove("shf-hi"); last = e.target; if (last.classList) last.classList.add("shf-hi"); }
    function pick(e) {
      if (panel.contains(e.target)) return;
      e.preventDefault(); e.stopPropagation();
      var el = e.target, vs = amountOf(el), loc;
      var num = vs !== null ? parseFloat(vs) : null;
      var hit = (num !== null) ? findData(num) : null;
      if (hit) { loc = { type: "json", path: hit.path, scale: hit.scale, sel: cssPath(el) }; }
      else { loc = { type: "dom", sel: cssPath(el) }; }
      set("loc_" + chan.key, JSON.stringify(loc));
      document.removeEventListener("mouseover", over, true);
      document.removeEventListener("click", pick, true);
      if (last) last.classList.remove("shf-hi");
      teaching = false;
      status(vs ? ("learned: $" + vs + (hit ? " · locked to data" : " · reading tile")) : "that had no number — try again");
      showVal(); tick(true);
    }
    document.addEventListener("mouseover", over, true);
    document.addEventListener("click", pick, true);
  }

  GM_addStyle(
    "#shfeed{position:fixed;z-index:2147483647;right:16px;bottom:16px;width:236px;font:13px/1.4 -apple-system,Segoe UI,Roboto,Arial,sans-serif;" +
    "background:#17130e;color:#f4efe7;border:1px solid #3a2f1f;border-radius:14px;box-shadow:0 8px 30px rgba(0,0,0,.5);padding:12px 13px}" +
    "#shfeed h4{margin:0 0 2px;font-size:12px;letter-spacing:.04em;color:#f0a35e}" +
    "#shfeed .v{font-size:26px;font-weight:800;margin:4px 0;font-variant-numeric:tabular-nums}" +
    "#shfeed .src{font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:#6fd392;min-height:12px}" +
    "#shfeed .s{font-size:11px;color:#9a8f80;min-height:14px;margin-top:2px}" +
    "#shfeed button{font:600 12px inherit;border:0;border-radius:9px;padding:7px 9px;margin:6px 4px 0 0;cursor:pointer;background:#b06d10;color:#fff}" +
    "#shfeed button.ghost{background:#2a2114;color:#e7ddcd}" +
    "#shfeed input{width:100%;box-sizing:border-box;margin:4px 0;padding:6px 8px;border-radius:8px;border:1px solid #3a2f1f;background:#211a11;color:#fff;font:12px inherit}" +
    "#shfeed .cfg{display:none;margin-top:8px;border-top:1px solid #2a2114;padding-top:8px}" +
    "#shfeed.show .cfg{display:block}" +
    ".shf-hi{outline:3px solid #f0a35e !important;outline-offset:2px !important;cursor:crosshair !important}"
  );

  function build() {
    panel = document.createElement("div");
    panel.id = "shfeed";
    panel.innerHTML =
      '<h4>🟢 Live Sales · ' + chan.label + '</h4>' +
      '<div class="v" id="shf-v">—</div><div class="src" id="shf-src"></div>' +
      '<div class="s" id="shf-s">starting…</div>' +
      '<button id="shf-teach">Teach number</button>' +
      '<button id="shf-send" class="ghost">Send now</button>' +
      '<button id="shf-cfg" class="ghost">⚙</button>' +
      '<div class="cfg"><div class="s">Tablet link</div><input id="shf-url" placeholder="https://…">' +
      '<div class="s">Owner token</div><input id="shf-tok" type="password" placeholder="paste token">' +
      '<button id="shf-save">Save</button></div>';
    document.body.appendChild(panel);
    valEl = panel.querySelector("#shf-v"); statusEl = panel.querySelector("#shf-s"); srcEl = panel.querySelector("#shf-src");
    panel.querySelector("#shf-url").value = get("url", DEFAULT_URL);
    panel.querySelector("#shf-tok").value = get("token", "");
    panel.querySelector("#shf-teach").onclick = startTeach;
    panel.querySelector("#shf-send").onclick = function () { tick(true); };
    panel.querySelector("#shf-cfg").onclick = function () { panel.classList.toggle("show"); };
    panel.querySelector("#shf-save").onclick = function () {
      set("url", panel.querySelector("#shf-url").value.replace(/\/+$/, ""));
      set("token", panel.querySelector("#shf-tok").value.trim());
      panel.classList.remove("show"); status("saved ✓"); tick(true);
    };
  }

  function status(m) { if (statusEl) statusEl.textContent = m; }
  function showVal() {
    var r = readValue();
    if (r.ok) { valEl.textContent = "$" + r.value; if (srcEl) srcEl.textContent = r.src === "data" ? "✓ locked to data" : "reading tile"; }
    else { valEl.textContent = "—"; if (srcEl) srcEl.textContent = ""; status(r.why); }
  }

  function tick(manual) {
    showVal();
    var url = get("url", ""), token = get("token", ""), r = readValue();
    if (!url || !token) { if (manual) status("set the tablet link + token in ⚙"); return; }
    if (!r.ok) return;
    GM_xmlhttpRequest({
      method: "POST", url: url + "/api/sales/ingest",
      headers: { "Content-Type": "application/json" },
      data: JSON.stringify({ token: token, source: chan.key, net: r.value, gross: r.value }),
      timeout: 15000,
      onload: function (res) {
        if (res.status === 200) status("sent $" + r.value + " · " + new Date().toLocaleTimeString());
        else if (res.status === 403) status("token rejected — check ⚙");
        else status("tablet said " + res.status);
      },
      onerror: function () { status("can't reach tablet — check link/Wi-Fi"); },
      ontimeout: function () { status("tablet timed out"); }
    });
  }

  var silentAudio;
  function keepAlive() {
    try {
      if (!silentAudio) {
        var sr = 8000, n = sr, buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
        function w(o, s) { for (var i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); }
        w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt ");
        v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
        v.setUint32(24, sr, true); v.setUint32(28, sr * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
        w(36, "data"); v.setUint32(40, n * 2, true);
        silentAudio = new Audio(URL.createObjectURL(new Blob([buf], { type: "audio/wav" })));
        silentAudio.loop = true; silentAudio.volume = 1;
      }
      var p = silentAudio.play(); if (p && p.catch) p.catch(function () {});
    } catch (e) {}
  }

  function boot() {
    if (!document.body) { setTimeout(boot, 300); return; }
    build(); keepAlive();
    document.addEventListener("pointerdown", keepAlive, true);
    document.addEventListener("visibilitychange", function () { if (!document.hidden) { keepAlive(); tick(false); } });
    setTimeout(function () { tick(false); }, 3000);
    setInterval(function () { tick(false); }, EVERY);
    setInterval(function () {
      if (document.hidden && !teaching && get("loc_" + chan.key, "") && (Date.now() - loadedAt) > RELOAD_EVERY) location.reload();
    }, 60000);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
