// Shah's Halal — auto-updating widget LOADER (Scriptable)
// -----------------------------------------------------------------
// Paste this ONCE into Scriptable. It downloads and runs the latest
// widget code every time it refreshes, so you never have to re-paste
// after a change. It also caches the last version, so the widget still
// works when you're briefly offline.
//
// SETUP:
//   1. Scriptable -> + -> paste this -> name it "Shah's Sales".
//   2. Home Screen -> add a Scriptable widget -> Edit Widget ->
//      Script: "Shah's Sales", and paste the Widget URL from the app
//      (Console -> Settings -> iPhone widget) into "Parameter".
// -----------------------------------------------------------------

const param = (args.widgetParameter || "").trim();

// Derive the script URL from the data URL's host (same tablet).
let base = "";
const m = param.match(/^(https?:\/\/[^\/]+)/);
if (m) base = m[1];
const SCRIPT_URL = base ? (base + "/static/shahs-widget.js") : "";

const fm = FileManager.local();
const cachePath = fm.joinPath(fm.cacheDirectory(), "shahs-widget-code.js");

let code = null;

if (SCRIPT_URL) {
  try {
    const req = new Request(SCRIPT_URL);
    req.timeoutInterval = 12;
    const txt = await req.loadString();
    if (txt && txt.length > 200) {
      code = txt;
      try { fm.writeString(cachePath, txt); } catch (e) {}
    }
  } catch (e) { /* offline — fall back to cache */ }
}

if (!code && fm.fileExists(cachePath)) {
  try { code = fm.readString(cachePath); } catch (e) {}
}

if (!code) {
  const w = new ListWidget();
  w.backgroundColor = new Color("#14110e");
  w.setPadding(14, 14, 14, 14);
  const t = w.addText("Shah's Sales");
  t.textColor = new Color("#e0a33a"); t.font = Font.semiboldSystemFont(14);
  const s = w.addText(param ? "Couldn't reach the shop. It'll load once you're online." :
                              "Long-press -> Edit Widget -> paste the Widget URL into Parameter.");
  s.textColor = new Color("#9a8f80"); s.font = Font.systemFont(10);
  if (config.runsInWidget) Script.setWidget(w); else await w.presentSmall();
  Script.complete();
} else {
  // Run the latest widget code. It reads args.widgetParameter (the data URL)
  // and the Scriptable globals (config, Request, ListWidget, Color, Font...).
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  await new AsyncFunction(code)();
}
