#!/usr/bin/env python3
"""One-time migration helper — pull the LIVE database from the tablet to this laptop.

Finds the watcher's config.json (for the tablet URL + token) automatically, or takes
them as arguments, then downloads a consistent snapshot into ./data/timeclock.db.

    python pull_db.py                                  # auto-find watcher config
    python pull_db.py  https://host.ts.net  <token>    # explicit
"""
import os, sys, json, glob, ssl, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
os.makedirs(DATA, exist_ok=True)
DB = os.path.join(DATA, "timeclock.db")


def find_config():
    home = os.path.expanduser("~")
    for base in (home, os.path.join(home, "Desktop"), os.path.join(home, "Downloads"),
                 os.path.join(home, "Documents")):
        for f in glob.glob(os.path.join(base, "**", "shahs-sales-watcher", "config.json"),
                           recursive=True):
            try:
                c = json.load(open(f, encoding="utf-8"))
                if c.get("token") and c.get("tablet_url"):
                    return f, c
            except Exception:
                pass
    return None, None


url = token = None
# Explicit args win: pull_db.py <url> <token>
if len(sys.argv) >= 3:
    url, token = sys.argv[1].rstrip("/"), sys.argv[2]
else:
    cfg, c = find_config()
    if cfg:
        print("Found watcher config:", cfg)
        url = (c.get("tablet_url", "") or "").rstrip("/")
        token = c.get("token", "")

if not url or not token:
    print("Could not find the tablet URL + token automatically.")
    print("Run:  python pull_db.py  https://<your-tablet>.ts.net  <sales_token>")
    sys.exit(1)

full = url + "/api/admin/db?key=" + token
print("Downloading the live database from the tablet ...")
try:
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(full, timeout=90, context=ctx) as r, open(DB, "wb") as out:
        out.write(r.read())
except Exception as e:
    print("Download failed:", str(e)[:200])
    print("Check that the tablet is on and the URL/token are right.")
    sys.exit(1)

sz = os.path.getsize(DB)
if sz < 2000:
    print("The downloaded file is suspiciously small (%d bytes) — the token may be wrong." % sz)
    sys.exit(1)
print("OK — live database saved to %s (%s bytes)." % (DB, format(sz, ",")))
print("You can now start the server with RUN-SERVER.bat")
