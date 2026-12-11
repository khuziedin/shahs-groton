// Shah's Halal — iPhone Home/Lock Screen widget (Scriptable)
// ---------------------------------------------------------------
// SETUP (one time):
//   1. Install "Scriptable" from the App Store (free).
//   2. Open Scriptable → tap + → paste this whole script → name it "Shah's Sales".
//   3. On your Home Screen: long-press → + → Scriptable → add a widget.
//   4. Long-press the new widget → Edit Widget → Script: "Shah's Sales".
//      In "Parameter", paste the widget URL from the app
//      (Console → Settings → iPhone widget). That URL contains your key.
//   The widget refreshes itself periodically (iOS decides how often, ~every
//   10–20 min). Tap it to open the full app.
// ---------------------------------------------------------------

// Fallback URL if you'd rather hard-code it instead of using the Parameter field:
const DEFAULT_URL = "";   // e.g. "https://your-tablet.ts.net/api/widget/summary?key=XXXX"

const URL_IN = (args.widgetParameter && args.widgetParameter.trim()) || DEFAULT_URL;

const BG1 = new Color("#14110e"), BG2 = new Color("#241c12");
const GOLD = new Color("#e0a33a"), MUT = new Color("#9a8f80"), WHITE = new Color("#f4efe7");
const COL = { pos:"#e0a33a", doordash:"#e24536", ubereats:"#3fbf6f", grubhub:"#f0632f" };

function money(n){ n = Math.round(n||0); return "$" + n.toLocaleString("en-US"); }
function dur(m){ m = m||0; const h = Math.floor(m/60), mm = m%60; return h ? (h+"h"+(mm?mm:"")) : (mm+"m"); }

async function getData(){
  if(!URL_IN) return null;
  const r = new Request(URL_IN); r.timeoutInterval = 12;
  return await r.loadJSON();
}

function grad(){ const g = new LinearGradient(); g.colors=[BG1,BG2]; g.locations=[0,1]; return g; }

function headerRow(w, d){
  const row = w.addStack(); row.centerAlignContent();
  const t = row.addText("TODAY"); t.font = Font.semiboldSystemFont(10); t.textColor = GOLD;
  row.addSpacer();
  if(d && d.updated){
    const mins = Math.max(0, Math.round((Date.now()/1000 - d.updated)/60));
    const u = row.addText(mins < 1 ? "live" : (mins + "m")); u.font = Font.systemFont(9); u.textColor = MUT;
  }
}

function deltaStr(cur, base){
  if(!base) return "";
  const p = Math.round((cur-base)/base*100);
  return (p>=0?"▲":"▼") + Math.abs(p) + "%";
}

async function build(){
  const w = new ListWidget();
  w.backgroundGradient = grad();
  w.setPadding(14,14,14,14);
  let d = null, err = null;
  try { d = await getData(); } catch(e){ err = String(e); }

  if(!URL_IN){
    headerRow(w);
    const t = w.addText("Add your widget URL"); t.font = Font.semiboldSystemFont(14); t.textColor = WHITE;
    const s = w.addText("Long-press → Edit Widget → paste the URL from the app into Parameter."); s.font = Font.systemFont(10); s.textColor = MUT;
    return w;
  }
  if(!d){
    headerRow(w);
    const t = w.addText("Can't reach the shop"); t.font = Font.semiboldSystemFont(14); t.textColor = WHITE;
    const s = w.addText("Tablet may be offline. " + (err?("("+err.slice(0,40)+")"):"")); s.font = Font.systemFont(10); s.textColor = MUT;
    return w;
  }

  headerRow(w, d);
  w.addSpacer(2);
  const fam = config.widgetFamily || "medium";
  const staff = d.on_clock || [];

  const net = w.addText(money(d.net)); net.font = Font.boldSystemFont(fam==="small"?30:34); net.textColor = WHITE;
  net.minimumScaleFactor = 0.6;
  const sub = w.addText(fam==="small" ? (d.orders + " orders") : (d.orders + " orders · " + money(d.gross) + " gross"));
  sub.font = Font.systemFont(11); sub.textColor = MUT;

  if(fam !== "small"){
    // medium/large: trend, channels, then who's on the clock
    const tr = w.addStack(); tr.spacing = 10;
    const dy = tr.addText("vs yest " + deltaStr(d.net, d.yesterday_net)); dy.font = Font.systemFont(10);
    dy.textColor = (d.net >= (d.yesterday_net||0)) ? new Color("#3fbf6f") : new Color("#e2685a");
    const lw = tr.addText("vs last wk " + deltaStr(d.net, d.last_week_net)); lw.font = Font.systemFont(10);
    lw.textColor = (d.net >= (d.last_week_net||0)) ? new Color("#3fbf6f") : new Color("#e2685a");

    w.addSpacer(8);
    (d.channels||[]).filter(c=>c.net>0).sort((a,b)=>b.net-a.net).forEach(function(c){
      const row = w.addStack(); row.centerAlignContent(); row.spacing = 6;
      const dot = row.addText("●"); dot.font = Font.systemFont(9); dot.textColor = new Color(COL[c.source]||"#888");
      const nm = row.addText(c.label); nm.font = Font.systemFont(11); nm.textColor = WHITE;
      row.addSpacer();
      const vv = row.addText(money(c.net) + (c.orders?("  ·  "+c.orders):"")); vv.font = Font.systemFont(11); vv.textColor = MUT;
      w.addSpacer(3);
    });
    w.addSpacer(7);
    const oc = w.addStack(); oc.centerAlignContent(); oc.spacing = 5;
    oc.addText(staff.length ? "🟢" : "⚪").font = Font.systemFont(9);
    const lab = oc.addText(staff.length ? "On the clock" : "No one clocked in");
    lab.font = Font.semiboldSystemFont(10); lab.textColor = staff.length ? new Color("#3fbf6f") : MUT;
    if(staff.length){
      const names = staff.slice(0,4).map(function(p){ return p.name.split(" ")[0] + " " + dur(p.mins); }).join("  ·  ")
                    + (staff.length>4 ? ("  +" + (staff.length-4)) : "");
      const ns = w.addText(names); ns.font = Font.systemFont(10); ns.textColor = WHITE; ns.lineLimit = 2;
    }
  } else {
    // small: no comparison — just show who's on shift
    w.addSpacer(8);
    const hdr = w.addStack(); hdr.centerAlignContent(); hdr.spacing = 4;
    hdr.addText(staff.length ? "🟢" : "⚪").font = Font.systemFont(9);
    const lab = hdr.addText(staff.length ? "On shift" : "No one on shift");
    lab.font = Font.semiboldSystemFont(10); lab.textColor = staff.length ? new Color("#3fbf6f") : MUT;
    staff.slice(0,3).forEach(function(p){
      const r = w.addStack(); r.spacing = 4;
      const nm = r.addText(p.name.split(" ")[0]); nm.font = Font.systemFont(11); nm.textColor = WHITE;
      r.addSpacer();
      const tt = r.addText(dur(p.mins)); tt.font = Font.systemFont(10); tt.textColor = MUT;
    });
    if(staff.length > 3){ const mx = w.addText("+" + (staff.length-3) + " more"); mx.font = Font.systemFont(9); mx.textColor = MUT; }
  }
  w.addSpacer();
  // Ask iOS to refresh often. iOS still throttles widgets (it won't update every
  // second like the app), but this requests the soonest practical refresh.
  w.refreshAfterDate = new Date(Date.now() + 60*1000);
  return w;
}

const widget = await build();
if(config.runsInWidget){ Script.setWidget(widget); }
else { await widget.presentMedium(); }
Script.complete();
