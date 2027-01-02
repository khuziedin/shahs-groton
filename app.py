#!/usr/bin/env python3
"""Shah's Halal — Groton Time Clock"""

import os, sys, subprocess, sqlite3, json, time, threading, csv, io, smtplib, ssl, shutil, secrets, hashlib, hmac, ipaddress, re
import urllib.request, urllib.error, urllib.parse

# Windows uses %#d where Linux/Android use %-d (strip leading zero). Translate
# so every strftime works on the laptop (Windows) exactly as it did on the tablet.
def _win(fmt):
    return fmt.replace("%-", "%#") if os.name == "nt" else fmt
try:
    import creds as _creds
except Exception:
    _creds = None
from datetime import datetime, timedelta, date, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

try:
    from zoneinfo import ZoneInfo
except Exception:
    ZoneInfo = None

from flask import (Flask, request, jsonify, send_from_directory,
                   render_template, g, abort, redirect, make_response)

BASE   = os.path.dirname(os.path.abspath(__file__))
# DATA defaults to ./data but can be pointed elsewhere (used by the test suite so it
# never touches the live database).
DATA   = os.environ.get("SHAHS_DATA") or os.path.join(BASE, "data")
DB     = os.path.join(DATA, "timeclock.db")
BACKUP = os.path.join(DATA, "backups")
PHOTOS = os.path.join(DATA, "photos")
for d in (DATA, BACKUP, PHOTOS):
    os.makedirs(d, exist_ok=True)

TZNAME = "America/New_York"
def TZ():
    return ZoneInfo(TZNAME) if ZoneInfo else None

PORT = int(os.environ.get("PORT", "8080"))

def lan_ip():
    """Best-guess Wi-Fi/LAN address of this tablet, for access from other devices."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80)); ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip

app = Flask(__name__, template_folder="templates", static_folder="static")

@app.errorhandler(Exception)
def _handle_unexpected(e):
    """Safety net: an intended 400/401/404/etc. passes through unchanged, but any
    UNEXPECTED crash is logged to the server window and returned as clean JSON for
    API calls — so a bug never shows the user a bare 'network error' again."""
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    import traceback
    traceback.print_exc()
    if request.path.startswith("/api/") or request.path.startswith("/t/"):
        return jsonify({"ok": False, "error": "Server error — please try again."}), 500
    return "Server error — please try again.", 500

@app.context_processor
def _inject_ver():
    """Cache-buster for static JS/CSS: the newest static-file mtime. A deploy
    changes it, so browsers always fetch the current files instead of a stale
    cached copy."""
    try:
        d = os.path.join(BASE, "static")
        m = max(os.path.getmtime(os.path.join(d, f)) for f in os.listdir(d)
                if f.endswith((".js", ".css")))
        return {"ver": str(int(m))}
    except Exception:
        return {"ver": "1"}

@app.after_request
def _revalidate_html(resp):
    """HTML always revalidates so a deploy's new ?v= tags load immediately; the
    versioned static files themselves can still be cached hard."""
    try:
        if resp.mimetype == "text/html":
            resp.headers["Cache-Control"] = "no-cache"
        # Self-heal: a kiosk authorized by its localStorage header but missing the
        # cookie gets the cookie re-planted, so both credentials stay in sync.
        k = getattr(g, "_kiosk_reissue_key", None)
        if k:
            resp.set_cookie(KIOSK_COOKIE, k, max_age=10 * 365 * 24 * 3600,
                            httponly=True, samesite="Lax", secure=is_public_host(), path="/")
    except Exception:
        pass
    return resp

DEFAULT_SETTINGS = {
    "store_name": "Shah's Halal — Groton",
    "admin_pin": "1234",
    "report_email": "",
    "report_day": "0",
    "report_hour": "7",
    "report_min": "50",
    "ot_threshold": "40",
    "round_minutes": "15",
    "attach_payroll": "1",
    "report_cc": "khuziedin@gmail.com",
    "sales_token": "",
    "sales_live": "1",
    "cogs_pct": "30",
    "overhead_monthly": "0",
    "finance_tab": "1",
    "gusto_sync": "0",
    "gusto_url": "https://app.gusto.com/payrolls",
    "auto_clockout_hours": "14",
    "auto_clockout_run_hour": "3",
    "wages_placeholder": "1",
    "smtp_host": "smtp.gmail.com",
    "smtp_port": "587",
    "smtp_user": "",
    "smtp_pass": "",
    "email_method": "smtp",
    "brevo_api_key": "",
    "photo_on_punch": "1",
    "photo_keep_days": "60",
    "last_report_week": "",
    "daily_report": "1", "daily_report_hour": "7", "daily_report_min": "40",
    "last_daily_report": "",
    "daily_sales_report": "1", "daily_sales_hour": "8", "daily_sales_min": "10",
    "last_daily_sales_report": "", "sales_report_cc": "",
    "weekly_hours_report": "1",
    "reports_via_laptop": "1",
    "weekly_sales_report": "1", "weekly_sales_day": "0", "weekly_sales_hour": "8", "weekly_sales_min": "30",
    "last_weekly_sales_report": "",
    "employee_reports": "1", "payroll_day": "2", "payroll_hour": "8", "payroll_min": "5",
    "last_payroll_week": "",
    "inv_password": "1234",
    "inv_deadline": "Sunday",
    "inv_order_to": "",
    # Sunday push: remind the owner to place the weekly Gul-M (Shah's) food order
    "sunday_order_reminder": "1", "sunday_order_hour": "10", "last_sunday_order_reminder": "",
    "sched_areas": "Kitchen,Front",
    "sched_open": "10:00",
    "sched_close": "23:00",
    "sched_close_wknd": "24:00",
    "push_on_punch": "1",
    "vapid_priv": "",
    "vapid_pub": "",
    "vapid_sub": "",
    "widget_key": "",
}

SEED_EMPLOYEES = [
    ("Sample Employee A", "1001", 15.00, None, 40, 1),
    ("Sample Employee B", "1002", 15.00, None, 40, 2),
    ("Sample Employee C", "1003", 15.00, None, 40, 3),
]

SEED_FIXED = [
    ("rent",         "Rent",                    2218.75, "fixed"),
    ("nnn",          "NNN / CAM",                781.25, "fixed"),
    ("insurance",    "Business insurance",       812.03, "fixed"),
    ("internet",     "Internet & phone",         256.77, "fixed"),
    ("utilities",    "Utilities",               1100.00, "fixed"),
    ("vehicle",      "Vehicle lease",            510.66, "fixed"),
    ("fuel",         "Gas & fuel",               660.00, "fixed"),
    ("legal",        "Legal & accounting",       402.99, "fixed"),
    ("software",     "Software & apps",          180.00, "fixed"),
    ("gusto",        "Payroll service fee",      140.00, "fixed"),
    ("advertising",  "Advertising budget",       400.00, "fixed"),
    ("loan",         "Loan interest",            640.12, "fixed"),
    ("depreciation", "Depreciation (non-cash)", 2435.41, "noncash"),
]

SEED_RATIOS = [
    ("food",       "Food & COGS",        25.7, "sales"),
    ("royalties",  "Franchise royalties", 3.5, "sales"),
    ("processing", "Card processing",     2.4, "pos_sales"),
]

def db():
    if "db" not in g:
        # timeout=10 -> wait up to 10s for a lock instead of throwing "database is
        # locked". With several writers (watcher heartbeat, punches, email-open
        # pixels, the scheduler) this is what keeps concurrent writes from failing.
        g.db = sqlite3.connect(DB, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
        g.db.execute("PRAGMA busy_timeout=10000")
        g.db.execute("PRAGMA synchronous=NORMAL")   # safe + fast under WAL
    return g.db

@app.teardown_appcontext
def _close(e=None):
    d = g.pop("db", None)
    if d:
        d.close()

def init_db():
    con = sqlite3.connect(DB)
    # WAL lets readers run while a write is in progress — far fewer lock stalls on a
    # busy tablet. It's a one-time persistent setting on the DB file.
    try:
        con.execute("PRAGMA journal_mode=WAL")
    except Exception:
        pass
    con.executescript("""
    CREATE TABLE IF NOT EXISTS employees(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        pin TEXT NOT NULL,
        email TEXT DEFAULT '',
        rate REAL NOT NULL DEFAULT 0,
        ot_rate REAL,                 -- NULL = same as base rate (no premium)
        ot_threshold REAL NOT NULL DEFAULT 40,
        active INTEGER NOT NULL DEFAULT 1,
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS punches(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        emp_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
        clock_in INTEGER NOT NULL,     -- epoch seconds
        clock_out INTEGER,             -- epoch seconds, NULL = still on the clock
        source TEXT NOT NULL DEFAULT 'kiosk',
        note TEXT DEFAULT '',
        edited INTEGER NOT NULL DEFAULT 0,
        auto_closed INTEGER NOT NULL DEFAULT 0,
        photo TEXT,                    -- photo taken at clock-in
        photo_out TEXT,                -- photo taken at clock-out
        created_at INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_punch_emp ON punches(emp_id);
    CREATE INDEX IF NOT EXISTS idx_punch_in  ON punches(clock_in);
    CREATE TABLE IF NOT EXISTS settings(
        key TEXT PRIMARY KEY,
        value TEXT
    );
    CREATE TABLE IF NOT EXISTS audit(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts INTEGER NOT NULL,
        actor TEXT NOT NULL,
        action TEXT NOT NULL,
        detail TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS inv_items(
        code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        cat TEXT DEFAULT '',
        unit TEXT DEFAULT '',
        vendor TEXT DEFAULT 'other',
        ims TEXT DEFAULT '',
        rd TEXT DEFAULT '',
        price REAL,
        par REAL NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1,
        sort_order INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS inv_counts(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts INTEGER NOT NULL,
        counted_by TEXT DEFAULT '',
        comment TEXT DEFAULT '',
        totals TEXT DEFAULT '',
        est REAL DEFAULT 0,
        order_text TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS inv_count_lines(
        count_id INTEGER NOT NULL REFERENCES inv_counts(id) ON DELETE CASCADE,
        code TEXT,
        on_hand REAL,
        order_qty REAL
    );
    CREATE TABLE IF NOT EXISTS sched_shifts(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        day TEXT NOT NULL,                -- 'YYYY-MM-DD'
        emp_id INTEGER REFERENCES employees(id) ON DELETE CASCADE,
        area TEXT DEFAULT 'Kitchen',
        start_min INTEGER NOT NULL,       -- minutes from midnight
        end_min INTEGER NOT NULL,
        note TEXT DEFAULT '',
        created_at INTEGER
    );
    CREATE TABLE IF NOT EXISTS push_subs(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        endpoint TEXT UNIQUE NOT NULL,
        p256dh TEXT DEFAULT '',
        auth TEXT DEFAULT '',
        ua TEXT DEFAULT '',
        created_at INTEGER,
        last_ok INTEGER
    );
    CREATE TABLE IF NOT EXISTS push_log(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts INTEGER NOT NULL,
        title TEXT DEFAULT '',
        body TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS sales_live(
        source TEXT NOT NULL,
        day TEXT NOT NULL,
        gross REAL DEFAULT 0,
        net REAL DEFAULT 0,
        orders INTEGER DEFAULT 0,
        updated INTEGER DEFAULT 0,
        final INTEGER DEFAULT 0,
        PRIMARY KEY(source, day)
    );
    CREATE TABLE IF NOT EXISTS item_sales(
        day TEXT NOT NULL,
        source TEXT NOT NULL,
        item TEXT NOT NULL,
        qty REAL DEFAULT 0,
        sales REAL DEFAULT 0,
        updated INTEGER DEFAULT 0,
        PRIMARY KEY(day, source, item)
    );
    CREATE TABLE IF NOT EXISTS sales_hourly(
        source TEXT NOT NULL,
        day TEXT NOT NULL,
        hour INTEGER NOT NULL,
        gross REAL DEFAULT 0,
        net REAL DEFAULT 0,
        orders INTEGER DEFAULT 0,
        updated INTEGER DEFAULT 0,
        PRIMARY KEY(source, day, hour)
    );
    CREATE TABLE IF NOT EXISTS report_log(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        target TEXT,
        ok INTEGER DEFAULT 0,
        msg TEXT,
        at INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS kiosk_synced(
        cid TEXT PRIMARY KEY,         -- client event id, for idempotent offline replay
        at INTEGER DEFAULT 0,
        processed INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS sched_sends(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        week TEXT NOT NULL,            -- week key the schedule covers
        emp_id INTEGER NOT NULL,
        email TEXT DEFAULT '',
        token TEXT DEFAULT '',         -- open-tracking pixel token (unique)
        sent_at INTEGER DEFAULT 0,     -- when this send happened (epoch)
        ok INTEGER DEFAULT 0,          -- 1 = handed to mail server successfully
        err TEXT DEFAULT '',
        opened_at INTEGER DEFAULT 0,   -- first time the email was opened (epoch)
        last_open INTEGER DEFAULT 0,   -- most recent open
        opens INTEGER DEFAULT 0        -- total open pings
    );
    CREATE TABLE IF NOT EXISTS watcher_status(
        id INTEGER PRIMARY KEY CHECK(id=1),
        payload TEXT DEFAULT '{}',     -- latest health JSON the laptop posts
        updated INTEGER DEFAULT 0      -- last heartbeat (epoch)
    );
    CREATE TABLE IF NOT EXISTS watcher_cmd(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        cmd TEXT NOT NULL,             -- restart | reload:<key> | refresh | status | sendreport
        arg TEXT DEFAULT '',
        created_at INTEGER DEFAULT 0,
        taken_at INTEGER DEFAULT 0,    -- when the laptop picked it up
        done_at INTEGER DEFAULT 0,     -- when the laptop reported it done
        result TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS emp_gusto(
        emp_id INTEGER PRIMARY KEY,    -- matches employees.id (by name match on the Gusto side)
        name TEXT DEFAULT '',
        ytd_gross REAL DEFAULT 0,
        ytd_net REAL DEFAULT 0,
        ytd_tips REAL DEFAULT 0,
        ytd_taxes REAL DEFAULT 0,
        last_check_date TEXT DEFAULT '',
        last_check_net REAL DEFAULT 0,
        last_check_gross REAL DEFAULT 0,
        last_check_tips REAL DEFAULT 0,
        updated INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS finance_expenses(
        category TEXT NOT NULL,
        day TEXT NOT NULL,
        amount REAL DEFAULT 0,
        source TEXT DEFAULT 'quickbooks',
        updated INTEGER DEFAULT 0,
        PRIMARY KEY(category, day)
    );
    CREATE TABLE IF NOT EXISTS finance_pnl(
        period_key TEXT PRIMARY KEY,
        label TEXT DEFAULT '',
        income REAL DEFAULT 0,
        cogs REAL DEFAULT 0,
        gross_profit REAL DEFAULT 0,
        expenses REAL DEFAULT 0,
        net REAL DEFAULT 0,
        categories TEXT DEFAULT '[]',
        period_start TEXT DEFAULT '',
        period_end TEXT DEFAULT '',
        updated INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS finance_fixed(
        key TEXT PRIMARY KEY,
        label TEXT DEFAULT '',
        monthly REAL DEFAULT 0,
        kind TEXT DEFAULT 'fixed',
        sort INTEGER DEFAULT 0,
        active INTEGER DEFAULT 1,
        updated INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS finance_ratios(
        key TEXT PRIMARY KEY,
        label TEXT DEFAULT '',
        pct REAL DEFAULT 0,
        basis TEXT DEFAULT 'sales',
        sort INTEGER DEFAULT 0,
        updated INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS finance_txns(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ext_id TEXT UNIQUE,
        day TEXT NOT NULL,
        payee TEXT DEFAULT '',
        descr TEXT DEFAULT '',
        amount REAL DEFAULT 0,
        category TEXT DEFAULT 'Uncategorized',
        kind TEXT DEFAULT 'expense',
        account TEXT DEFAULT '',
        source TEXT DEFAULT 'gmail',
        updated INTEGER DEFAULT 0
    );
    """)
    def ensure_col(table, col, decl):
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()]
        if col not in cols:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    ensure_col("employees", "email", "TEXT DEFAULT ''")
    ensure_col("employees", "pay_type", "TEXT DEFAULT 'check'")
    ensure_col("punches", "photo_out", "TEXT")
    ensure_col("sales_live", "final", "INTEGER DEFAULT 0")
    ensure_col("sales_live", "ref_n", "INTEGER DEFAULT 0")
    ensure_col("sales_live", "ref_amt", "REAL DEFAULT 0")
    for k, v in DEFAULT_SETTINGS.items():
        con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
    n = con.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
    if n == 0:
        now = int(time.time())
        for name, pin, rate, otr, thr, order in SEED_EMPLOYEES:
            con.execute("""INSERT INTO employees(name,pin,rate,ot_rate,ot_threshold,active,sort_order,created_at)
                           VALUES(?,?,?,?,?,1,?,?)""", (name, pin, rate, otr, thr, order, now))
        con.execute("INSERT INTO audit(ts,actor,action,detail) VALUES(?,?,?,?)",
                    (now, "system", "seed", f"Seeded {len(SEED_EMPLOYEES)} employees"))
    ni = con.execute("SELECT COUNT(*) FROM inv_items").fetchone()[0]
    if ni == 0:
        for i, it in enumerate(INV_CATALOG):
            code, name, cat, unit, vendor, ims, rd, price, par = it
            con.execute("""INSERT OR IGNORE INTO inv_items(code,name,cat,unit,vendor,ims,rd,price,par,active,sort_order)
                           VALUES(?,?,?,?,?,?,?,?,?,1,?)""",
                        (code, name, cat, unit, vendor, ims or "", rd or "", price, par, i))
        con.execute("INSERT INTO audit(ts,actor,action,detail) VALUES(?,?,?,?)",
                    (int(time.time()), "system", "seed", f"Seeded {len(INV_CATALOG)} inventory items"))
    now = int(time.time())
    for i, (k, lbl, amt, kind) in enumerate(SEED_FIXED):
        con.execute("""INSERT OR IGNORE INTO finance_fixed(key,label,monthly,kind,sort,active,updated)
                       VALUES(?,?,?,?,?,1,?)""", (k, lbl, amt, kind, i, now))
    for i, (k, lbl, pct, basis) in enumerate(SEED_RATIOS):
        con.execute("""INSERT OR IGNORE INTO finance_ratios(key,label,pct,basis,sort,updated)
                       VALUES(?,?,?,?,?,?)""", (k, lbl, pct, basis, i, now))
    con.commit()
    con.close()

def get_setting(con, key, default=""):
    r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r[0] if r and r[0] is not None else default

def set_setting(con, key, value):
    con.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=?",
                (key, str(value), str(value)))

def audit(con, actor, action, detail=""):
    con.execute("INSERT INTO audit(ts,actor,action,detail) VALUES(?,?,?,?)",
                (int(time.time()), actor, action, detail))

def local_dt(epoch):
    return datetime.fromtimestamp(epoch, TZ())

def week_monday(d):
    """Monday 00:00 (local) of the week containing date/datetime d."""
    if isinstance(d, datetime):
        d = d.date()
    monday = d - timedelta(days=d.weekday())
    return datetime(monday.year, monday.month, monday.day, 0, 0, 0, tzinfo=TZ())

def week_key(epoch):
    m = week_monday(local_dt(epoch))
    return m.strftime("%Y-%m-%d")

def week_bounds(week_key_str):
    y, mo, da = [int(x) for x in week_key_str.split("-")]
    start = datetime(y, mo, da, 0, 0, 0, tzinfo=TZ())
    end = start + timedelta(days=7)
    return int(start.timestamp()), int(end.timestamp())

def this_week_key():
    return week_monday(datetime.now(TZ())).strftime("%Y-%m-%d")

def shift_add_days(week_key_str, days):
    y, mo, da = [int(x) for x in week_key_str.split("-")]
    d = date(y, mo, da) + timedelta(days=days)
    return d.strftime("%Y-%m-%d")

ROUND_MIN = 15

def refresh_round(con):
    global ROUND_MIN
    try:
        ROUND_MIN = max(0, int(get_setting(con, "round_minutes", "15") or 15))
    except Exception:
        ROUND_MIN = 15

def round_ts(ts):
    """Round a punch time to the nearest ROUND_MIN minutes (the standard quarter-hour rule)."""
    if not ROUND_MIN or ts is None:
        return ts
    step = ROUND_MIN * 60
    return int(round(ts / step) * step)

def hours_of(p, rounded=False):
    if p["clock_out"] is None:
        return 0.0
    a, b = p["clock_in"], p["clock_out"]
    if rounded:
        a, b = round_ts(a), round_ts(b)
    return max(0.0, (b - a) / 3600.0)

def compute_week(con, week_key_str, rounded=False):
    """Return list of per-employee totals for a week + grand totals."""
    start, end = week_bounds(week_key_str)
    emps = con.execute("SELECT * FROM employees ORDER BY sort_order, name").fetchall()
    punches = con.execute(
        "SELECT * FROM punches WHERE clock_in>=? AND clock_in<? ORDER BY clock_in", (start, end)).fetchall()
    by_emp = {}
    for p in punches:
        by_emp.setdefault(p["emp_id"], []).append(p)
    rows = []
    tot = {"reg": 0.0, "ot": 0.0, "hrs": 0.0, "pay": 0.0}
    for e in emps:
        plist = by_emp.get(e["id"], [])
        if not plist and not e["active"]:
            continue
        hrs = sum(hours_of(p, rounded) for p in plist)
        open_now = any(p["clock_out"] is None for p in plist)
        thr = e["ot_threshold"] or 40
        reg = min(hrs, thr)
        ot = max(0.0, hrs - thr)
        rate = e["rate"] or 0.0
        ot_rate = e["ot_rate"] if e["ot_rate"] is not None else rate
        pay = reg * rate + ot * ot_rate
        if hrs == 0 and not open_now and not e["active"]:
            continue
        rows.append({
            "id": e["id"], "name": e["name"], "rate": rate, "ot_rate": ot_rate,
            "reg": round(reg, 2), "ot": round(ot, 2), "hrs": round(hrs, 2),
            "pay": round(pay, 2), "open_now": open_now, "shifts": len(plist),
        })
        tot["reg"] += reg; tot["ot"] += ot; tot["hrs"] += hrs; tot["pay"] += pay
    for k in tot:
        tot[k] = round(tot[k], 2)
    return rows, tot

TOKENS = {}
def new_token():
    t = secrets.token_urlsafe(24)
    TOKENS[t] = time.time() + 60 * 60 * 12
    return t

def _secret(con):
    s = get_setting(con, "cookie_secret", "")
    if not s:
        s = secrets.token_hex(32)
        set_setting(con, "cookie_secret", s); con.commit()
    return s.encode()

def _sign(con, msg):
    return hmac.new(_secret(con), msg.encode(), hashlib.sha256).hexdigest()

def hash_pw(pw):
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"pbkdf2$200000${salt}${h}"

def verify_pw(pw, stored):
    try:
        _algo, iters, salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(iters)).hex()
        return hmac.compare_digest(calc, h)
    except Exception:
        return False

OWNER_COOKIE = "tc_owner"
def make_owner_cookie(con):
    exp = int(time.time()) + 30 * 24 * 3600
    return f"{exp}.{_sign(con, 'owner|' + str(exp))}"

def valid_owner_cookie(con):
    c = request.cookies.get(OWNER_COOKIE, "")
    if "." not in c:
        return False
    exp_s, sig = c.split(".", 1)
    try:
        exp = int(exp_s)
    except ValueError:
        return False
    if exp < time.time():
        return False
    return hmac.compare_digest(sig, _sign(con, "owner|" + str(exp)))

MGR_COOKIE = "tc_mgr"
def make_mgr_cookie(con):
    exp = int(time.time()) + 12 * 3600
    return f"{exp}.{_sign(con, 'mgr|' + str(exp))}"

def valid_mgr_cookie(con):
    c = request.cookies.get(MGR_COOKIE, "")
    if "." not in c:
        return False
    exp_s, sig = c.split(".", 1)
    try:
        exp = int(exp_s)
    except ValueError:
        return False
    if exp < time.time():
        return False
    return hmac.compare_digest(sig, _sign(con, "mgr|" + str(exp)))

def is_staff(con):
    """A logged-in manager (PIN session) or the owner."""
    return valid_owner_cookie(con) or valid_mgr_cookie(con)

def require_owner():
    if not valid_owner_cookie(db()):
        abort(401)

KIOSK_COOKIE = "tc_kiosk"

def _kiosk_key(con):
    """A per-shop secret that marks a tablet as a trusted clock. Generated once."""
    k = get_setting(con, "kiosk_key", "")
    if not k:
        k = secrets.token_urlsafe(24)
        set_setting(con, "kiosk_key", k); con.commit()
    return k

def valid_kiosk(con):
    """True if THIS device was set up as a trusted kiosk. Two independent credentials
    back each other so clocking never breaks if one is lost:
      1) the httponly `tc_kiosk` cookie, and
      2) an `X-Kiosk-Key` header the kiosk sends from its own localStorage copy.
    If only the header matches (cookie was evicted), we re-plant the cookie on the way
    out (self-healing). Only devices the owner personally set up can punch over the
    public funnel URL — the key is never exposed to an un-set-up device."""
    key = get_setting(con, "kiosk_key", "")
    if not key:
        return False
    c = request.cookies.get(KIOSK_COOKIE, "")
    if c and hmac.compare_digest(c, key):
        return True
    h = request.headers.get("X-Kiosk-Key", "")
    if h and hmac.compare_digest(h, key):
        g._kiosk_reissue_key = key   # re-plant the cookie in after_request
        return True
    return False

# The only paths a trusted kiosk device may reach over the public URL (clock + inventory).
_KIOSK_PATHS = {"/kiosk", "/api/state", "/api/punch", "/api/punch/sync", "/api/kiosk/key",
                "/inventory", "/api/inv/unlock", "/api/inv/submit", "/api/whoami", "/sw.js"}
def _is_kiosk_path(p):
    return p in _KIOSK_PATHS or p.startswith("/data/photos/")

def is_public_host():
    """True when the request arrived over a public URL (e.g. a Tailscale Funnel"""
    host = (request.host or "").split(":")[0].strip().lower()
    if host in ("", "localhost", "0.0.0.0") or host.endswith(".local"):
        return False
    try:
        return not ipaddress.ip_address(host).is_private and not ipaddress.ip_address(host).is_loopback
    except ValueError:
        return True

def require_admin():
    con = db()
    if valid_owner_cookie(con) or valid_mgr_cookie(con):
        return
    auth = request.headers.get("Authorization", "")
    tok = auth[7:] if auth.startswith("Bearer ") else ""
    exp = TOKENS.get(tok)
    if not exp or exp < time.time():
        abort(401)
    TOKENS[tok] = time.time() + 60 * 60 * 12

@app.before_request
def _public_gate():
    """On the shop LAN / localhost everything behaves as before (open kiosk)."""
    if not is_public_host():
        return
    con = db()
    # A trusted kiosk device may use the clock over the public URL.
    if valid_kiosk(con) and _is_kiosk_path(request.path):
        return
    if request.path == "/":
        return redirect("/kiosk" if valid_kiosk(con) else "/owner")
    if valid_owner_cookie(con):
        return
    p = request.path
    if (p == "/owner/login" or p == "/sw.js" or p == "/api/ping" or p.startswith("/static/") or p.startswith("/t/o/")
            or p in ("/favicon.ico", "/api/sales/ingest", "/api/sales/backfill", "/api/items/ingest", "/api/sales/hourly/ingest", "/api/widget/summary", "/api/widget/say", "/api/report/render", "/api/report/schedule", "/api/admin/db", "/api/watcher/status", "/api/watcher/commands", "/api/watcher/gusto")):
        # These carry their own token password (checked in the route), so the
        # live-sales watcher can post over the public URL without a cookie.
        return
    if p.startswith("/api/"):
        abort(401)
    return redirect("/owner/login")

def _kiosk_response():
    con = db()
    # Un-kiosk this device (e.g. a phone that got set up as a clock by mistake):
    # clears the kiosk cookie and sends it to the owner side.
    if request.args.get("exit") == "1":
        resp = redirect("/owner")
        resp.set_cookie(KIOSK_COOKIE, "", max_age=0, path="/")
        return resp
    resp = make_response(render_template("kiosk.html"))
    # Owner setting up THIS device as a trusted kiosk (so the clock works over the
    # public funnel URL). Requires an owner login; then the device is a pure clock.
    if request.args.get("setup") == "1" and valid_owner_cookie(con):
        resp.set_cookie(KIOSK_COOKIE, _kiosk_key(con), max_age=10 * 365 * 24 * 3600,
                        httponly=True, samesite="Lax", secure=is_public_host(), path="/")
        resp.set_cookie(OWNER_COOKIE, "", max_age=0, path="/")
        resp.set_cookie(MGR_COOKIE, "", max_age=0, path="/")
        resp.headers["Cache-Control"] = "no-store"
        return resp
    if not is_public_host():
        resp.set_cookie(OWNER_COOKIE, "", max_age=0, path="/")
        resp.set_cookie(MGR_COOKIE, "", max_age=0, path="/")
        resp.headers["Cache-Control"] = "no-store"
    return resp

@app.route("/")
def kiosk_page():
    return _kiosk_response()

@app.route("/kiosk")
def kiosk_page2():
    return _kiosk_response()

@app.route("/api/ping")
def api_ping():
    """Tiny always-open reachability probe for the front-end reconnect watchdog."""
    return jsonify({"ok": True, "t": int(time.time())})

@app.route("/api/whoami")
def api_whoami():
    con = db()
    return jsonify({"owner": valid_owner_cookie(con), "staff": is_staff(con)})

@app.route("/api/kiosk/key")
def api_kiosk_key():
    """A kiosk device that's already trusted (via cookie or header) can read the key
    to refill its localStorage backup, so the two credentials keep healing each other.
    Never returns the key to a device that isn't already a set-up kiosk."""
    con = db()
    if not valid_kiosk(con):
        abort(401)
    return jsonify({"key": get_setting(con, "kiosk_key", "")})

@app.route("/admin")
def admin_page():
    if not valid_owner_cookie(db()):
        return redirect("/owner/login")
    return render_template("admin.html")

@app.route("/owner")
def owner_page():
    if not valid_owner_cookie(db()):
        return redirect("/owner/login")
    return render_template("owner.html")

LOGIN_FAILS = {}
@app.route("/owner/login", methods=["GET", "POST"])
def owner_login():
    con = db()
    if request.method == "GET":
        return render_template("owner_login.html",
                               need_setup=(get_setting(con, "owner_pass_hash", "") == ""),
                               store=get_setting(con, "store_name"),
                               show_back=(not is_public_host()))
    ip = (request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0]).strip()
    cnt, lock = LOGIN_FAILS.get(ip, (0, 0))
    if lock > time.time():
        return jsonify({"ok": False, "error": "Too many attempts — wait a minute."}), 429
    data = request.get_json(force=True, silent=True) or {}
    stored = get_setting(con, "owner_pass_hash", "")
    if stored and verify_pw(str(data.get("password", "")), stored):
        LOGIN_FAILS.pop(ip, None)
        audit(con, "owner", "login", ""); con.commit()
        resp = make_response(jsonify({"ok": True}))
        owner_ttl = 30 * 24 * 3600 if is_public_host() else 12 * 3600
        resp.set_cookie(OWNER_COOKIE, make_owner_cookie(con), max_age=owner_ttl,
                        httponly=True, samesite="Lax", secure=is_public_host(), path="/")
        return resp
    cnt += 1
    LOGIN_FAILS[ip] = (cnt, time.time() + 60 if cnt >= 5 else 0)
    audit(con, "owner", "login_fail", ip); con.commit()
    return jsonify({"ok": False, "error": "Incorrect password."}), 401

@app.route("/owner/logout")
def owner_logout():
    resp = make_response(redirect("/owner/login"))
    resp.set_cookie(OWNER_COOKIE, "", max_age=0, path="/")
    return resp

@app.route("/data/photos/<path:fn>")
def photo(fn):
    return send_from_directory(PHOTOS, fn)

@app.route("/static/manifest.webmanifest")
def manifest():
    return send_from_directory(os.path.join(BASE, "static"), "manifest.webmanifest",
                               mimetype="application/manifest+json")

def _pb64u(b):
    import base64
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

def _pb64u_dec(s):
    import base64
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def _have_crypto():
    try:
        import cryptography  # noqa: F401
        return True
    except Exception:
        return False

def _encrypt_push(payload, p256dh_b64, auth_b64):
    """Encrypt a web-push body with aes128gcm (RFC 8291/8188). iPhone/Safari only
    delivers pushes that carry a real encrypted payload — an empty 'tickle' push is
    accepted by Apple but silently never shown. Returns the encrypted bytes; the
    ephemeral server key is embedded in the body so no extra header is needed."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    ua_pub_b = _pb64u_dec(p256dh_b64)
    auth = _pb64u_dec(auth_b64)
    sk = ec.generate_private_key(ec.SECP256R1())
    as_pub_b = sk.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    ua_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub_b)
    shared = sk.exchange(ec.ECDH(), ua_pub)
    key_info = b"WebPush: info\x00" + ua_pub_b + as_pub_b
    ikm = HKDF(algorithm=hashes.SHA256(), length=32, salt=auth, info=key_info).derive(shared)
    salt = os.urandom(16)
    cek = HKDF(algorithm=hashes.SHA256(), length=16, salt=salt,
               info=b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(algorithm=hashes.SHA256(), length=12, salt=salt,
                 info=b"Content-Encoding: nonce\x00").derive(ikm)
    ct = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_pub_b)]) + as_pub_b + ct

def ensure_vapid(con):
    """Create the VAPID keypair once and store it. Returns (priv_b64, pub_b64)"""
    priv = get_setting(con, "vapid_priv", "")
    pub = get_setting(con, "vapid_pub", "")
    if priv and pub:
        return priv, pub
    try:
        from ecdsa import SigningKey, NIST256p
    except Exception:
        return "", ""
    sk = SigningKey.generate(curve=NIST256p)
    priv = _pb64u(sk.to_string())
    pub = _pb64u(b"\x04" + sk.get_verifying_key().to_string())
    set_setting(con, "vapid_priv", priv)
    set_setting(con, "vapid_pub", pub)
    con.commit()
    return priv, pub

def _vapid_header(priv_b64, pub_b64, endpoint, sub):
    """Build the 'Authorization: vapid ...' header value for one endpoint."""
    import json, hashlib
    from urllib.parse import urlsplit
    from ecdsa import SigningKey, NIST256p
    parts = urlsplit(endpoint)
    aud = f"{parts.scheme}://{parts.netloc}"
    header = _pb64u(b'{"typ":"JWT","alg":"ES256"}')
    body = _pb64u(json.dumps({"aud": aud, "exp": int(time.time()) + 12 * 3600,
                              "sub": sub}, separators=(",", ":")).encode())
    sk = SigningKey.from_string(_pb64u_dec(priv_b64), curve=NIST256p)
    sig = sk.sign_deterministic((header + "." + body).encode(), hashfunc=hashlib.sha256)
    jwt = header + "." + body + "." + _pb64u(sig)
    return f"vapid t={jwt},k={pub_b64}"

def send_push(con, title, body, errbuf=None):
    """Fire a push to every subscribed device. Sends a real aes128gcm-encrypted
    payload (title/body) whenever the device has keys and the crypto lib is present,
    because iPhone/Safari only shows pushes that carry a payload. Falls back to the
    old empty 'tickle' (the service worker then fetches the text) when it can't.
    errbuf (optional list) collects a short reason string for each device that failed."""
    def _err(msg):
        if errbuf is not None:
            errbuf.append(str(msg)[:180])
    if get_setting(con, "push_on_punch", "1") != "1":
        return 0
    priv, pub = ensure_vapid(con)
    if not priv:
        return 0
    subs = con.execute("SELECT * FROM push_subs").fetchall()
    if not subs:
        return 0
    ts_now = int(time.time())
    con.execute("INSERT INTO push_log(ts,title,body) VALUES(?,?,?)", (ts_now, title, body))
    con.execute("DELETE FROM push_log WHERE id NOT IN (SELECT id FROM push_log ORDER BY id DESC LIMIT 50)")
    con.commit()
    sub = get_setting(con, "vapid_sub", "") or get_setting(con, "report_email", "") or "owner@shahshalal.local"
    if not sub.startswith("mailto:"):
        sub = "mailto:" + sub
    import urllib.request, urllib.error
    have_crypto = _have_crypto()
    payload_json = json.dumps({"title": title, "body": body, "ts": ts_now}).encode()
    sent = 0
    for s in subs:
        delivered = False
        # Encrypt a real payload when we can — this is what iPhone needs.
        enc_body, enc = b"", False
        if have_crypto and s["p256dh"] and s["auth"]:
            try:
                enc_body = _encrypt_push(payload_json, s["p256dh"], s["auth"])
                enc = True
            except Exception as ex:
                enc_body, enc = b"", False
                _err("encrypt failed: " + repr(ex))
        for attempt in range(3):
            try:
                # TTL 24h: if the phone is locked/offline, the push service holds the
                # message and delivers it when the phone reconnects. VAPID JWT rebuilt
                # each attempt so it's always fresh.
                headers = {"Authorization": _vapid_header(priv, pub, s["endpoint"], sub),
                           "TTL": "86400", "Urgency": "high"}
                if enc:
                    headers["Content-Encoding"] = "aes128gcm"
                    headers["Content-Type"] = "application/octet-stream"
                    data = enc_body
                else:
                    headers["Content-Length"] = "0"
                    data = b""
                req = urllib.request.Request(s["endpoint"], data=data, method="POST", headers=headers)
                urllib.request.urlopen(req, timeout=10)
                delivered = True
                break
            except urllib.error.HTTPError as e:
                try:
                    detail = e.read().decode("utf-8", "replace")[:160]
                except Exception:
                    detail = ""
                _err(("enc " if enc else "plain ") + str(e.code) + " " +
                     str(getattr(e, "reason", "")) + (" · " + detail if detail else ""))
                if e.code in (404, 410):          # subscription gone — stop, prune
                    con.execute("DELETE FROM push_subs WHERE id=?", (s["id"],))
                    break
                if e.code in (429, 500, 502, 503, 504):  # transient — back off & retry
                    time.sleep(0.6 * (attempt + 1)); continue
                break
            except Exception as ex:
                _err("send error: " + repr(ex))
                time.sleep(0.6 * (attempt + 1)); continue
        if delivered:
            con.execute("UPDATE push_subs SET last_ok=? WHERE id=?", (int(time.time()), s["id"]))
            sent += 1
    con.commit()
    return sent

def notify_punch_async(name, action, ts):
    """Send the clock in/out push off the request thread so the kiosk never waits."""
    def run():
        try:
            c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
            verb = "clocked in" if action == "in" else "clocked out"
            when = datetime.fromtimestamp(ts, TZ()).strftime(_win("%-I:%M %p"))
            send_push(c, f"{name} {verb}", f"{when} · Shah's Halal Groton")
            c.close()
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()

SW_JS = """
self.addEventListener('install', function(e){ self.skipWaiting(); });
self.addEventListener('activate', function(e){ e.waitUntil(self.clients.claim()); });

// Cache the clock-in screen so it loads even if the brain is unreachable.
// Network-first (always fresh when online), cache fallback when offline. Only the
// kiosk shell is touched — every other request is left completely alone.
var SHELL = 'shahs-kiosk-v1';
self.addEventListener('fetch', function(event){
  var req = event.request;
  if (req.method !== 'GET') return;
  var url;
  try { url = new URL(req.url); } catch(e){ return; }
  if (url.origin !== self.location.origin) return;
  var isDoc = (req.mode === 'navigate' && (url.pathname === '/' || url.pathname === '/kiosk'));
  var isAsset = (url.pathname === '/static/kiosk.js' || url.pathname === '/static/style.css');
  if (!isDoc && !isAsset) return;   // do not intercept anything else
  event.respondWith(
    fetch(req).then(function(resp){
      if (resp && resp.ok) { var copy = resp.clone(); caches.open(SHELL).then(function(c){ c.put(req, copy); }); }
      return resp;
    }).catch(function(){
      return caches.match(req).then(function(m){
        if (m) return m;
        if (isDoc) return caches.match('/') || caches.match('/kiosk');
        return caches.open(SHELL).then(function(c){
          return c.keys().then(function(keys){
            for (var i=0;i<keys.length;i++){ if (keys[i].url.indexOf(url.pathname) !== -1) return c.match(keys[i]); }
            return undefined;
          });
        });
      });
    })
  );
});
self.addEventListener('push', function(event){
  // iOS drops the subscription if a push event ever finishes without showing a
  // notification, so we ALWAYS show one. The push now carries an encrypted payload
  // (title/body) which iPhone needs — read it directly. If there's no payload (old
  // 'tickle' fallback on other browsers) we fetch the latest text, racing a short
  // timeout so a slow/failed fetch can never swallow the alert.
  function timeout(ms){ return new Promise(function(res){ setTimeout(function(){ res(null); }, ms); }); }
  var inline = null;
  try { inline = event.data ? event.data.json() : null; }
  catch(e){ try { inline = {body: event.data.text()}; } catch(_e){ inline = null; } }
  var getText = inline ? Promise.resolve(inline) : Promise.race([
    fetch('/api/push/latest', {credentials:'same-origin', cache:'no-store'})
      .then(function(r){ return r.ok ? r.json() : null; })
      .catch(function(){ return null; }),
    timeout(3500)
  ]);
  event.waitUntil(
    getText.then(function(d){
      d = d || {};
      var title = d.title || "Shah's Halal Groton";
      var body  = d.body  || 'New activity at the shop';
      var tag   = 'shahs-' + (d.ts || Date.now());  // distinct alerts don't overwrite
      return self.registration.showNotification(title, {
        body: body, icon:'/static/icon-192.png', badge:'/static/icon-192.png',
        tag: tag, renotify:true, vibrate:[60,40,60], requireInteraction:false
      });
    }).catch(function(){
      return self.registration.showNotification("Shah's Halal Groton", {
        body:'New activity at the shop', icon:'/static/icon-192.png', badge:'/static/icon-192.png',
        tag:'shahs-'+Date.now(), renotify:true
      });
    })
  );
});
self.addEventListener('notificationclick', function(event){
  event.notification.close();
  event.waitUntil(clients.matchAll({type:'window', includeUncontrolled:true}).then(function(cl){
    for (var i=0;i<cl.length;i++){ if ('focus' in cl[i]) return cl[i].focus(); }
    if (clients.openWindow) return clients.openWindow('/owner');
  }));
});
"""

@app.route("/sw.js")
def service_worker():
    resp = app.response_class(SW_JS, mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp

@app.route("/api/push/pubkey")
def api_push_pubkey():
    _, pub = ensure_vapid(db())
    return jsonify({"key": pub})

@app.route("/api/push/subscribe", methods=["POST"])
def api_push_subscribe():
    require_owner()
    con = db()
    data = request.get_json(force=True, silent=True) or {}
    sub = data.get("subscription") or data
    endpoint = sub.get("endpoint")
    if not endpoint:
        return jsonify({"ok": False, "error": "no endpoint"}), 400
    keys = sub.get("keys") or {}
    con.execute("""INSERT INTO push_subs(endpoint,p256dh,auth,ua,created_at,last_ok)
                   VALUES(?,?,?,?,?,NULL)
                   ON CONFLICT(endpoint) DO UPDATE SET
                     p256dh=excluded.p256dh, auth=excluded.auth, ua=excluded.ua""",
                (endpoint, keys.get("p256dh", ""), keys.get("auth", ""),
                 request.headers.get("User-Agent", "")[:200], int(time.time())))
    con.commit()
    return jsonify({"ok": True})

@app.route("/api/push/unsubscribe", methods=["POST"])
def api_push_unsubscribe():
    require_owner()
    con = db()
    data = request.get_json(force=True, silent=True) or {}
    ep = (data.get("endpoint") or "")
    if ep:
        con.execute("DELETE FROM push_subs WHERE endpoint=?", (ep,)); con.commit()
    return jsonify({"ok": True})

@app.route("/api/push/latest")
def api_push_latest():
    row = db().execute("SELECT title,body,ts FROM push_log ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return jsonify({"title": "Shah's Halal Groton", "body": "Activity at the shop"})
    return jsonify({"title": row["title"], "body": row["body"], "ts": row["ts"]})

@app.route("/api/push/status")
def api_push_status():
    require_owner()
    con = db()
    _, pub = ensure_vapid(con)
    n = con.execute("SELECT COUNT(*) c FROM push_subs").fetchone()["c"]
    return jsonify({"subs": n, "enabled": get_setting(con, "push_on_punch", "1") == "1",
                    "have_key": bool(pub)})

def ensure_widget_key(con):
    k = get_setting(con, "widget_key", "")
    if not k:
        k = new_token()
        set_setting(con, "widget_key", k); con.commit()
    return k

@app.route("/api/widget/summary")
def api_widget_summary():
    """Read-only today's-sales summary for the iPhone (Scriptable) widget.
    Authed by a dedicated key so the widget never needs a login cookie."""
    con = db()
    key = ensure_widget_key(con)
    if request.args.get("key", "") != key:
        return jsonify({"error": "bad key"}), 403
    day = _today_key()
    rows = con.execute("SELECT source,net,gross,orders,updated FROM sales_live WHERE day=?", (day,)).fetchall()
    chans, tn, tg, to, upd = [], 0.0, 0.0, 0, 0
    for s in SALES_SOURCES:
        r = next((x for x in rows if x["source"] == s), None)
        net = (r["net"] if r else 0) or 0; gross = (r["gross"] if r else 0) or 0
        orders = (r["orders"] if r else 0) or 0
        if r and r["updated"]:
            upd = max(upd, r["updated"])
        chans.append({"source": s, "label": SALES_SOURCES[s],
                      "net": round(net, 2), "orders": orders})
        tn += net; tg += gross; to += orders
    # yesterday + same weekday last week for a quick trend on the widget
    y = (datetime.now(TZ()).date() - timedelta(days=1)).isoformat()
    lw = (datetime.now(TZ()).date() - timedelta(days=7)).isoformat()
    def day_net(dk):
        return round(sum((x["net"] or 0) for x in con.execute("SELECT net FROM sales_live WHERE day=?", (dk,)).fetchall()), 2)
    # who's on the clock right now
    now_ts = int(time.time())
    onclock = con.execute("""SELECT p.clock_in, e.name FROM punches p JOIN employees e ON e.id=p.emp_id
                             WHERE p.clock_out IS NULL ORDER BY p.clock_in""").fetchall()
    staff = [{"name": r["name"], "since": r["clock_in"],
              "mins": int(max(0, (now_ts - r["clock_in"]) // 60))} for r in onclock]
    return jsonify({"day": day, "net": round(tn, 2), "gross": round(tg, 2), "orders": to,
                    "updated": upd, "channels": chans,
                    "yesterday_net": day_net(y), "last_week_net": day_net(lw),
                    "on_clock": staff, "on_clock_count": len(staff)})

@app.route("/api/widget/say")
def api_widget_say():
    """Plain-text, spoken-friendly summary for a one-step Siri Shortcut (works
    hands-free on CarPlay). Same key as the widget."""
    con = db()
    key = ensure_widget_key(con)
    if request.args.get("key", "") != key:
        return app.response_class("Sorry, that key isn't valid.", mimetype="text/plain"), 403
    day = _today_key()
    rows = con.execute("SELECT net,orders FROM sales_live WHERE day=?", (day,)).fetchall()
    net = round(sum((r["net"] or 0) for r in rows))
    orders = sum((r["orders"] or 0) for r in rows)
    y = (datetime.now(TZ()).date() - timedelta(days=7)).isoformat()
    lw_net = round(sum((r["net"] or 0) for r in con.execute("SELECT net FROM sales_live WHERE day=?", (y,)).fetchall()))
    onclock = con.execute("""SELECT e.name FROM punches p JOIN employees e ON e.id=p.emp_id
                             WHERE p.clock_out IS NULL ORDER BY p.clock_in""").fetchall()
    names = [r["name"].split(" ")[0] for r in onclock]
    parts = ["Today's sales so far: ${:,} net".format(net),
             "{} order{}".format(orders, "" if orders == 1 else "s")]
    if lw_net:
        d = net - lw_net
        parts.append("that's ${:,} {} than this day last week".format(abs(d), "more" if d >= 0 else "less"))
    say = ". ".join(parts) + ". "
    if names:
        if len(names) == 1:
            say += names[0] + " is on the clock."
        else:
            say += "{} people on the clock: {}.".format(len(names), ", ".join(names))
    else:
        say += "No one is clocked in right now."
    return app.response_class(say, mimetype="text/plain")

@app.route("/api/widget/info")
def api_widget_info():
    require_owner()
    con = db()
    key = ensure_widget_key(con)
    base = request.url_root.rstrip("/")
    return jsonify({"url": base + "/api/widget/summary?key=" + key,
                    "base": base, "key": key,
                    "say_url": base + "/api/widget/say?key=" + key,
                    "loader_url": base + "/static/shahs-widget-loader.js",
                    "script_url": base + "/static/shahs-widget.js"})

def _report_target(con, kind):
    """The date/week a report covers right now — same logic the scheduler used."""
    today = datetime.now(TZ()).date()
    if kind in ("daily_sales", "daily_hours"):
        return (today - timedelta(days=1)).isoformat()
    if kind == "weekly_sales":
        return (today - timedelta(days=today.weekday() + 7)).isoformat()
    if kind in ("weekly_hours", "pay_stubs"):
        return shift_add_days(this_week_key(), -7)
    return ""

def _render_report(con, kind):
    """Compose a report and capture the message(s) instead of sending. Returns a
    list of {to,cc,subject,html,text,attachments}."""
    _capture.buffer = []
    try:
        if kind == "daily_sales":
            send_daily_sales_email(con, datetime.now(TZ()).date() - timedelta(days=1))
        elif kind == "daily_hours":
            send_daily_email(con, datetime.now(TZ()).date() - timedelta(days=1))
        elif kind == "weekly_sales":
            send_weekly_sales_email(con, datetime.now(TZ()).date() - timedelta(days=datetime.now(TZ()).date().weekday() + 7))
        elif kind == "weekly_hours":
            send_weekly_email(con, shift_add_days(this_week_key(), -7))
        elif kind == "pay_stubs":
            send_employee_weekly(con, shift_add_days(this_week_key(), -7))
        msgs = list(_capture.buffer)
    finally:
        _capture.buffer = None
    return msgs

@app.route("/api/report/render")
def api_report_render():
    """Render a report to JSON (subject/html/text/attachments) for the laptop to
    send. Authed with the same token the watcher posts sales with."""
    con = db()
    if request.args.get("key", "") != get_setting(con, "sales_token", ""):
        return jsonify({"ok": False, "error": "bad token"}), 403
    kind = (request.args.get("kind") or "").strip()
    if kind not in ("daily_sales", "daily_hours", "weekly_sales", "weekly_hours", "pay_stubs"):
        return jsonify({"ok": False, "error": "unknown kind"}), 400
    try:
        msgs = _render_report(con, kind)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:200]}), 500
    return jsonify({"ok": True, "kind": kind, "target": _report_target(con, kind), "messages": msgs})

@app.route("/api/report/schedule")
def api_report_schedule():
    """Tell the laptop which reports are on and when, so it can run the schedule."""
    con = db()
    if request.args.get("key", "") != get_setting(con, "sales_token", ""):
        return jsonify({"ok": False, "error": "bad token"}), 403
    def gi(k, d):
        try: return int(get_setting(con, k, str(d)))
        except Exception: return d
    reports = [
        {"kind": "daily_sales", "type": "daily", "enabled": get_setting(con, "daily_sales_report", "1") == "1",
         "hour": gi("daily_sales_hour", 8), "min": gi("daily_sales_min", 10)},
        {"kind": "daily_hours", "type": "daily", "enabled": get_setting(con, "daily_report", "1") == "1",
         "hour": gi("daily_report_hour", 7), "min": gi("daily_report_min", 40)},
        {"kind": "weekly_sales", "type": "weekly", "enabled": get_setting(con, "weekly_sales_report", "1") == "1",
         "day": gi("weekly_sales_day", 0), "hour": gi("weekly_sales_hour", 8), "min": gi("weekly_sales_min", 30)},
        {"kind": "weekly_hours", "type": "weekly", "enabled": get_setting(con, "weekly_hours_report", "1") == "1",
         "day": gi("report_day", 0), "hour": gi("report_hour", 7), "min": gi("report_min", 50)},
        {"kind": "pay_stubs", "type": "weekly", "enabled": get_setting(con, "employee_reports", "1") == "1",
         "day": gi("payroll_day", 2), "hour": gi("payroll_hour", 8), "min": gi("payroll_min", 5)},
    ]
    now = datetime.now(TZ())
    return jsonify({"ok": True, "now_iso": now.isoformat(), "weekday": now.weekday(),
                    "today": _today_key(), "reports": reports,
                    "owner_email": get_setting(con, "report_email", ""),
                    "db_url": request.url_root.rstrip("/") + "/api/admin/db?key=" + get_setting(con, "sales_token", "")})

@app.route("/api/push/test", methods=["POST"])
def api_push_test():
    require_owner()
    con = db()
    rows = con.execute("SELECT p256dh,auth FROM push_subs").fetchall()
    devices = len(rows)
    with_keys = sum(1 for r in rows if r["p256dh"] and r["auth"])
    errs = []
    sent = send_push(con, "Test notification",
                     "Push is working — you'll get these the moment someone clocks in or out.",
                     errbuf=errs)
    err = (errs[0] if errs else "")
    el = err.lower()
    # Translate whatever happened into one plain-English line the owner (and I) can act on.
    if devices == 0:
        verdict = "No phone is registered yet. Open the owner app on your phone (added to the Home Screen) and tap Enable."
    elif not _have_crypto():
        verdict = "The laptop is missing the encryption library. On the laptop run: python -m pip install cryptography, then restart the server."
    elif with_keys == 0:
        verdict = "Your phone registered without encryption keys (a Safari quirk). On the phone: Turn off on this phone, then delete and re-add the app to the Home Screen, then Enable."
    elif sent > 0:
        verdict = "Sent to your phone. If you don't see it: you must be in the installed Home-Screen app (not Safari), and Focus/Do-Not-Disturb/silent (the bell-with-slash) must be OFF. Lock the phone for a few seconds after tapping Test."
    elif "403" in err or "forbidden" in el or "badjwt" in el or "vapid" in el:
        verdict = "Apple rejected the sign-in identity (VAPID). Set a real email under Console -> Settings -> Reports email, then try again."
    elif "410" in err or "404" in err or "gone" in el or "notfound" in el:
        verdict = "Your phone's subscription expired. On the phone: Turn off on this phone, then Enable again."
    elif any(w in el for w in ("getaddrinfo","name or service","timed out","timeout","urlopen","connection","refused","ssl","network","unreachable")):
        verdict = "The laptop couldn't reach Apple's push server. Check the laptop's internet, then try again."
    elif "encrypt failed" in el:
        verdict = "Couldn't build the encrypted payload. On the laptop run: python -m pip install --upgrade cryptography, then restart the server."
    elif err:
        verdict = "Push service rejected it: " + err
    else:
        verdict = "No devices received it and no error was reported — tap Enable on the phone, then test again."
    return jsonify({"ok": True, "sent": sent, "devices": devices,
                    "with_keys": with_keys, "encrypted": _have_crypto() and with_keys > 0,
                    "error": err, "verdict": verdict})

SALES_SOURCES = {"pos": "POS", "doordash": "DoorDash", "ubereats": "Uber Eats", "grubhub": "Grubhub"}

def _today_key():
    return datetime.now(TZ()).strftime("%Y-%m-%d")

@app.route("/api/sales/ingest", methods=["POST"])
def api_sales_ingest():
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    token = get_setting(con, "sales_token", "")
    if not token or str(d.get("token", "")) != token:
        return jsonify({"ok": False, "error": "bad token"}), 403
    src = str(d.get("source", "")).lower().strip()
    if src not in SALES_SOURCES:
        return jsonify({"ok": False, "error": "unknown source"}), 400
    day = str(d.get("day", "")).strip() or _today_key()

    def num(x):
        try:
            return float(str(x).replace(",", "").replace("$", "").strip() or 0)
        except Exception:
            return 0.0
    gross = num(d.get("gross")); net = num(d.get("net"))
    try:
        orders = int(float(d.get("orders") or 0))
    except Exception:
        orders = 0
    try:
        ref_n = int(float(d.get("ref_n") or 0))
    except Exception:
        ref_n = 0
    ref_amt = num(d.get("ref_amt"))
    if net == 0 and gross:
        net = gross
    now = int(time.time())
    if day == _today_key():
        # Refund/error watch: the feed sends today's cumulative refund count. When it
        # climbs, a new refund/chargeback just landed — push the owner once per refund.
        if "ref_n" in d:
            prev = con.execute("SELECT ref_n, ref_amt FROM sales_live WHERE source=? AND day=?", (src, day)).fetchone()
            prev_n = (prev["ref_n"] if prev else 0) or 0
            if ref_n > prev_n:
                nm = SALES_SOURCES.get(src, src)
                prev_amt = (prev["ref_amt"] if prev else 0) or 0
                delta = ref_amt - prev_amt
                try:
                    send_push(con, "Refund on " + nm,
                              ("$%.2f just refunded. Today on %s: %d refund%s, $%.2f total."
                               % (delta if delta > 0 else ref_amt, nm, ref_n, "" if ref_n == 1 else "s", ref_amt)))
                except Exception:
                    pass
        # Today is always live — the feed is authoritative, never locked.
        con.execute("""INSERT INTO sales_live(source,day,gross,net,orders,updated,final,ref_n,ref_amt) VALUES(?,?,?,?,?,?,0,?,?)
                       ON CONFLICT(source,day) DO UPDATE SET
                         gross=excluded.gross, net=excluded.net, orders=excluded.orders,
                         updated=excluded.updated, final=0,
                         ref_n=excluded.ref_n, ref_amt=excluded.ref_amt""",
                    (src, day, gross, net, orders, now, ref_n, ref_amt))
    else:
        final = 1 if d.get("final") else 0
        con.execute("""INSERT INTO sales_live(source,day,gross,net,orders,updated,final) VALUES(?,?,?,?,?,?,?)
                       ON CONFLICT(source,day) DO UPDATE SET
                         gross=CASE WHEN excluded.final=1 OR sales_live.final=0 THEN excluded.gross ELSE sales_live.gross END,
                         net=CASE WHEN excluded.final=1 OR sales_live.final=0 THEN excluded.net ELSE sales_live.net END,
                         orders=CASE WHEN excluded.final=1 OR sales_live.final=0 THEN excluded.orders ELSE sales_live.orders END,
                         updated=excluded.updated,
                         final=CASE WHEN excluded.final=1 THEN 1 ELSE sales_live.final END""",
                    (src, day, gross, net, orders, now, final))
    con.commit()
    return jsonify({"ok": True})

# ------------------------------------------------------------------ watcher link
# The always-on laptop (the "brain") posts its health here every cycle and polls
# for commands the owner issued from the app. All three endpoints are authed by
# the shared sales_token (query ?key= or body token) — the same secret the
# watcher already holds. This is how the owner sees and fixes the watcher from
# their phone when they're away from the shop.

def _watcher_token_ok(con, d=None):
    tok = get_setting(con, "sales_token", "")
    if not tok:
        return False
    key = request.args.get("key", "")
    if key == tok:
        return True
    if d is not None and str(d.get("token", "")) == tok:
        return True
    return False

@app.route("/api/watcher/status", methods=["POST"])
def api_watcher_status():
    """Laptop → tablet: store the latest watcher/channel health snapshot."""
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    if not _watcher_token_ok(con, d):
        return jsonify({"ok": False, "error": "bad token"}), 403
    payload = d.get("status", d)  # accept {token,status:{...}} or a bare status
    try:
        txt = json.dumps(payload)[:60000]
    except Exception:
        txt = "{}"
    con.execute("""INSERT INTO watcher_status(id,payload,updated) VALUES(1,?,?)
                   ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, updated=excluded.updated""",
                (txt, int(time.time())))
    con.commit()
    try:
        _ingest_watcher_reports(con, payload)
    except Exception:
        pass
    try:
        _ingest_watcher_channels(con, payload)
    except Exception:
        pass
    return jsonify({"ok": True})

def _ingest_watcher_channels(con, payload):
    """Push the owner's phone the moment a sales channel logs out and can't sign
    itself back in — so a dead feed is caught in seconds, not discovered hours
    later. A channel that can auto-login is given a short grace period first; one
    that needs a human (2FA/CAPTCHA) or has no stored login is alerted right away."""
    chans = (payload or {}).get("channels")
    if not isinstance(chans, dict):
        return
    NAMES = {"pos": "POS", "doordash": "DoorDash", "ubereats": "Uber Eats", "grubhub": "Grubhub"}
    for key, c in chans.items():
        if not isinstance(c, dict):
            continue
        needs_login = bool(c.get("needs_login"))
        human = (c.get("needs_human") or "").strip()
        can_auto = bool(c.get("has_autologin"))
        if not (needs_login or human):
            # Channel is fine now — clear any standing alert dedup so a future drop re-alerts.
            if get_setting(con, "wchan_alert_" + key, ""):
                set_setting(con, "wchan_alert_" + key, ""); con.commit()
            continue
        # Decide whether to alert yet. If it can auto-login and no human is needed,
        # give it ~5 min to heal itself before bothering the owner.
        age = c.get("last_ok_age_sec")
        if can_auto and not human and isinstance(age, (int, float)) and age < 300:
            continue
        # Dedup: one push per outage (reset above when the channel recovers).
        stamp = human or ("needs_login" if needs_login else "")
        if get_setting(con, "wchan_alert_" + key, "") == stamp:
            continue
        name = NAMES.get(key, key)
        if human:
            body = name + " needs you to finish signing in (" + human + "). Open the app to sign in remotely."
        else:
            body = name + " is logged out and isn't coming back on its own. Open the app to sign in remotely."
        try:
            send_push(con, name + " needs sign-in", body)
            set_setting(con, "wchan_alert_" + key, stamp); con.commit()
        except Exception:
            pass

def _any_report_enabled(con):
    return any(get_setting(con, k, "1") == "1" for k in
               ("daily_sales_report", "daily_report", "weekly_sales_report",
                "weekly_hours_report", "employee_reports"))

def _ingest_watcher_reports(con, payload):
    """When the always-on laptop owns email delivery, it reports per-report send
    results inside its status heartbeat. Mirror those into the tablet's report log
    (so the owner can see them) and raise a PUSH alert — which does NOT depend on
    email — when delivery is failing or email was never set up on the laptop."""
    rep = (payload or {}).get("reports")
    if not isinstance(rep, dict):
        return
    # Mirror each report's latest outcome into report_log, de-duped by its period key.
    for kind, info in (rep.get("kinds") or {}).items():
        if not isinstance(info, dict):
            continue
        key = str(info.get("key", ""))
        seen = get_setting(con, "wrep_seen_" + kind, "")
        if key and key == seen:
            continue
        try:
            log_report(con, kind, key or "-", bool(info.get("ok")),
                       (info.get("to", "") + (": " + info["msg"] if info.get("msg") else ""))[:200])
            set_setting(con, "wrep_seen_" + kind, key); con.commit()
        except Exception:
            pass
    # Persist a compact health blob for the UI.
    try:
        set_setting(con, "wreports", json.dumps({
            "email_configured": rep.get("email_configured"),
            "last_ok": rep.get("last_ok", 0), "last_err": rep.get("last_err", ""),
            "last_err_at": rep.get("last_err_at", 0), "last_run": rep.get("last_run", 0)}))
        con.commit()
    except Exception:
        pass
    if not _any_report_enabled(con):
        return  # owner isn't expecting any reports — stay silent
    # (1) Email never configured on the laptop -> reports can't send at all.
    if rep.get("email_configured") is False:
        if get_setting(con, "wrep_push_noemail", "") != _today_key():
            send_push(con, "Reports can't email",
                      "Email isn't set up on the shop laptop, so reports aren't going out. "
                      "On the laptop, run ADD-EMAIL.bat, then it will catch up.")
            set_setting(con, "wrep_push_noemail", _today_key()); con.commit()
        return
    # (2) A report attempt failed (SMTP/network). Push the fresh failure once — this
    # reaches the owner even when email itself is the thing that's broken.
    err_at = float(rep.get("last_err_at") or 0)
    last_ok = float(rep.get("last_ok") or 0)
    if err_at and err_at > last_ok and err_at > float(get_setting(con, "wrep_push_errat", "0") or 0):
        reason = (rep.get("last_err") or "unknown error")[:140]
        send_push(con, "A report failed to email",
                  reason + " — the laptop will keep retrying.")
        set_setting(con, "wrep_push_errat", "%.0f" % err_at); con.commit()

@app.route("/api/watcher/commands", methods=["GET", "POST"])
def api_watcher_commands():
    """Laptop polls (GET) for pending commands and acks them (POST {done:[ids],
    results:{id:result}}). Token-authed."""
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    if not _watcher_token_ok(con, d):
        return jsonify({"ok": False, "error": "bad token"}), 403
    now = int(time.time())
    if request.method == "POST" and (d.get("done") or d.get("results")):
        results = d.get("results") or {}
        for cid in (d.get("done") or list(results.keys())):
            try:
                con.execute("UPDATE watcher_cmd SET done_at=?, result=? WHERE id=?",
                            (now, str(results.get(str(cid), results.get(cid, "ok")))[:200], int(cid)))
            except Exception:
                pass
        con.commit()
    rows = con.execute("SELECT id,cmd,arg FROM watcher_cmd WHERE done_at=0 ORDER BY id").fetchall()
    ids = [r["id"] for r in rows]
    if ids:
        con.execute("UPDATE watcher_cmd SET taken_at=? WHERE id IN (%s)" % ",".join("?" * len(ids)),
                    [now] + ids)
        con.commit()
    # prune old finished commands (keep last 50)
    con.execute("""DELETE FROM watcher_cmd WHERE done_at>0 AND id NOT IN
                   (SELECT id FROM watcher_cmd WHERE done_at>0 ORDER BY id DESC LIMIT 50)""")
    con.commit()
    return jsonify({"ok": True, "commands": [{"id": r["id"], "cmd": r["cmd"], "arg": r["arg"]} for r in rows]})

@app.route("/api/watcher/gusto", methods=["POST"])
def api_watcher_gusto():
    """Laptop → tablet: per-employee Gusto YTD / last-check snapshot (relayed from
    the cloud Gusto task via email). Body: {token, employees:[{name, ytd_gross,
    ytd_net, ytd_tips, ytd_taxes, last_check_date, last_check_net, ...}]}."""
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    if not _watcher_token_ok(con, d):
        return jsonify({"ok": False, "error": "bad token"}), 403
    emps = d.get("employees") or []
    # map by case-insensitive name to employees.id
    known = {}
    for e in con.execute("SELECT id,name FROM employees").fetchall():
        known[(e["name"] or "").strip().lower()] = e["id"]
    now = int(time.time()); matched = 0
    def f(x):
        try: return float(str(x).replace(",", "").replace("$", "") or 0)
        except Exception: return 0.0
    for g in emps:
        nm = str(g.get("name", "")).strip()
        eid = known.get(nm.lower())
        if not eid:
            continue
        matched += 1
        con.execute("""INSERT INTO emp_gusto(emp_id,name,ytd_gross,ytd_net,ytd_tips,ytd_taxes,
                         last_check_date,last_check_net,last_check_gross,last_check_tips,updated)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(emp_id) DO UPDATE SET name=excluded.name,
                         ytd_gross=excluded.ytd_gross, ytd_net=excluded.ytd_net,
                         ytd_tips=excluded.ytd_tips, ytd_taxes=excluded.ytd_taxes,
                         last_check_date=excluded.last_check_date, last_check_net=excluded.last_check_net,
                         last_check_gross=excluded.last_check_gross, last_check_tips=excluded.last_check_tips,
                         updated=excluded.updated""",
                    (eid, nm, f(g.get("ytd_gross")), f(g.get("ytd_net")), f(g.get("ytd_tips")),
                     f(g.get("ytd_taxes")), str(g.get("last_check_date", "")), f(g.get("last_check_net")),
                     f(g.get("last_check_gross")), f(g.get("last_check_tips")), now))
    con.commit()
    return jsonify({"ok": True, "matched": matched, "received": len(emps)})

@app.route("/api/admin/watcher")
def api_admin_watcher():
    """Owner view of watcher health + recent commands (owner-authed, for the app)."""
    require_owner()
    con = db()
    row = con.execute("SELECT payload,updated FROM watcher_status WHERE id=1").fetchone()
    status = {}
    if row:
        try: status = json.loads(row["payload"])
        except Exception: status = {}
    updated = row["updated"] if row else 0
    cmds = con.execute("SELECT id,cmd,arg,created_at,taken_at,done_at,result FROM watcher_cmd ORDER BY id DESC LIMIT 12").fetchall()
    return jsonify({
        "online": bool(updated and (time.time() - updated) < 240),
        "last_seen": updated,
        "last_seen_age_sec": int(time.time() - updated) if updated else None,
        "status": status,
        "commands": [dict(c) for c in cmds],
    })

@app.route("/api/admin/watcher/command", methods=["POST"])
def api_admin_watcher_command():
    """Owner enqueues a command for the laptop (owner-authed, from the app)."""
    require_owner()
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    cmd = str(d.get("cmd", "")).strip()
    arg = str(d.get("arg", "")).strip()
    allowed = {"restart", "refresh", "status", "sendreport", "reload"}
    base = cmd.split(":", 1)[0]
    if base not in allowed:
        return jsonify({"ok": False, "error": "unknown command"}), 400
    con.execute("INSERT INTO watcher_cmd(cmd,arg,created_at) VALUES(?,?,?)", (cmd, arg, int(time.time())))
    con.commit()
    audit(con, "admin", "watcher_cmd", cmd + ((" " + arg) if arg else ""))
    return jsonify({"ok": True})

@app.route("/api/items/ingest", methods=["POST"])
def api_items_ingest():
    """Item mix for one day+channel (token-authed). Body: {token, day, source,
    items:[{name, qty, sales}]}. Replaces that day+source's item rows."""
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    token = get_setting(con, "sales_token", "")
    if not token or str(d.get("token", "")) != token:
        return jsonify({"ok": False, "error": "bad token"}), 403
    src = str(d.get("source", "")).lower().strip()
    if src not in SALES_SOURCES:
        return jsonify({"ok": False, "error": "unknown source"}), 400
    day = str(d.get("day", "")).strip() or _today_key()
    items = d.get("items") or []
    if not isinstance(items, list):
        return jsonify({"ok": False, "error": "items must be a list"}), 400

    def num(x):
        try:
            return float(str(x).replace(",", "").replace("$", "").strip() or 0)
        except Exception:
            return 0.0
    now = int(time.time())
    con.execute("DELETE FROM item_sales WHERE day=? AND source=?", (day, src))
    n = 0
    for it in items:
        name = str(it.get("name", "")).strip()
        if not name:
            continue
        qty = num(it.get("qty"))
        sales = num(it.get("sales"))
        con.execute("INSERT OR REPLACE INTO item_sales(day,source,item,qty,sales,updated) VALUES(?,?,?,?,?,?)",
                    (day, src, name[:120], qty, sales, now))
        n += 1
    con.commit()
    return jsonify({"ok": True, "items": n})

@app.route("/api/sales/hourly/ingest", methods=["POST"])
def api_hourly_ingest():
    """Per-hour sales for one day+channel (token-authed). Body: {token, day,
    source, hours:[{hour,gross,net,orders}]}. Replaces that day+source."""
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    token = get_setting(con, "sales_token", "")
    if not token or str(d.get("token", "")) != token:
        return jsonify({"ok": False, "error": "bad token"}), 403
    src = str(d.get("source", "")).lower().strip()
    if src not in SALES_SOURCES:
        return jsonify({"ok": False, "error": "unknown source"}), 400
    day = str(d.get("day", "")).strip() or _today_key()
    hours = d.get("hours") or []
    now = int(time.time())
    con.execute("DELETE FROM sales_hourly WHERE day=? AND source=?", (day, src))
    n = 0
    for h in hours:
        try:
            hr = int(h.get("hour"))
        except Exception:
            continue
        if hr < 0 or hr > 23:
            continue
        con.execute("""INSERT OR REPLACE INTO sales_hourly(source,day,hour,gross,net,orders,updated)
                       VALUES(?,?,?,?,?,?,?)""",
                    (src, day, hr, float(h.get("gross") or 0), float(h.get("net") or 0),
                     int(h.get("orders") or 0), now))
        n += 1
    con.commit()
    return jsonify({"ok": True, "hours": n})

@app.route("/api/sales/hourly")
def api_hourly_read():
    """Hourly breakdown for a day (default today): 0–23 buckets, per channel and
    combined, for the Daily view's time-of-day chart."""
    require_owner()
    con = db()
    day = (request.args.get("day") or _today_key()).strip()
    rows = con.execute("SELECT source,hour,gross,net,orders FROM sales_hourly WHERE day=?", (day,)).fetchall()
    combined = [{"hour": h, "net": 0.0, "gross": 0.0, "orders": 0} for h in range(24)]
    per = {}
    for r in rows:
        hr = r["hour"]
        combined[hr]["net"] += r["net"] or 0; combined[hr]["gross"] += r["gross"] or 0; combined[hr]["orders"] += r["orders"] or 0
        ch = per.setdefault(r["source"], [{"hour": h, "net": 0.0, "orders": 0} for h in range(24)])
        ch[hr]["net"] += r["net"] or 0; ch[hr]["orders"] += r["orders"] or 0
    for c in combined:
        c["net"] = round(c["net"], 2); c["gross"] = round(c["gross"], 2)
    has = any(c["orders"] or c["net"] for c in combined)
    peak = max(range(24), key=lambda h: combined[h]["net"]) if has else None
    return jsonify({"day": day, "has": has, "combined": combined, "channels": per,
                    "peak_hour": peak,
                    "sources": [s for s in SALES_SOURCES if s in per]})

def _norm_item(name):
    """Normalize an item name so the same dish lines up across channels."""
    s = (name or "").lower()
    for ch in "()[]":
        s = s.replace(ch, " ")
    s = s.replace("&", "and")
    out = []
    for w in s.split():
        if w in ("the", "a", "w/", "with", "platter", "small", "reg", "regular"):
            continue
        out.append(w)
    return " ".join(out).strip() or (name or "").strip().lower()

@app.route("/api/items/summary")
def api_items_summary():
    require_owner()
    con = db()
    period = (request.args.get("period") or "today").strip()
    today = datetime.now(TZ()).date()
    if period == "week":
        start = (today - timedelta(days=today.weekday())).isoformat()
    elif period == "month":
        start = today.replace(day=1).isoformat()
    else:
        start = today.isoformat()
    end = today.isoformat()
    rows = con.execute("SELECT source,item,qty,sales FROM item_sales WHERE day>=? AND day<=?",
                       (start, end)).fetchall()
    agg = {}
    for r in rows:
        key = _norm_item(r["item"])
        a = agg.setdefault(key, {"item": r["item"], "qty": 0.0, "sales": 0.0, "by": {}})
        a["qty"] += r["qty"] or 0
        a["sales"] += r["sales"] or 0
        a["by"][r["source"]] = a["by"].get(r["source"], 0.0) + (r["qty"] or 0)
        # prefer a cleaner display name (shortest, title-ish)
        if len(r["item"]) < len(a["item"]):
            a["item"] = r["item"]
    items = sorted(agg.values(), key=lambda x: x["qty"], reverse=True)
    for it in items:
        it["qty"] = round(it["qty"], 1)
        it["sales"] = round(it["sales"], 2)
        it["by"] = {k: round(v, 1) for k, v in it["by"].items()}
    have = sorted(set(r["source"] for r in rows))
    return jsonify({"period": period, "start": start, "end": end, "items": items, "sources": have})

@app.route("/api/sales/backfill", methods=["POST"])
def api_sales_backfill():
    """Bulk history import (token-authed, like ingest). Body: {token, days:[
    {day:'YYYY-MM-DD', source, gross, net, orders, final}]}. Each row is written as
    final=1 by default so it becomes locked history."""
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    token = get_setting(con, "sales_token", "")
    if not token or str(d.get("token", "")) != token:
        return jsonify({"ok": False, "error": "bad token"}), 403
    days = d.get("days") or []
    if not isinstance(days, list):
        return jsonify({"ok": False, "error": "days must be a list"}), 400

    def num(x):
        try:
            return float(str(x).replace(",", "").replace("$", "").strip() or 0)
        except Exception:
            return 0.0
    n_ok = 0; skipped = 0
    now = int(time.time())
    for it in days:
        src = str(it.get("source", "")).lower().strip()
        day = str(it.get("day", "")).strip()
        ok_day = False
        try:
            datetime.strptime(day, "%Y-%m-%d"); ok_day = True
        except Exception:
            ok_day = False
        if src not in SALES_SOURCES or not ok_day:
            skipped += 1; continue
        gross = num(it.get("gross")); net = num(it.get("net"))
        if net == 0 and gross:
            net = gross
        try:
            orders = int(float(it.get("orders") or 0))
        except Exception:
            orders = 0
        final = 0 if it.get("final") == 0 or str(it.get("final")) == "0" else 1
        if day == _today_key():
            final = 0           # never lock today — the live feed owns it
        con.execute("""INSERT INTO sales_live(source,day,gross,net,orders,updated,final) VALUES(?,?,?,?,?,?,?)
                       ON CONFLICT(source,day) DO UPDATE SET
                         gross=CASE WHEN excluded.final=1 OR sales_live.final=0 THEN excluded.gross ELSE sales_live.gross END,
                         net=CASE WHEN excluded.final=1 OR sales_live.final=0 THEN excluded.net ELSE sales_live.net END,
                         orders=CASE WHEN excluded.final=1 OR sales_live.final=0 THEN excluded.orders ELSE sales_live.orders END,
                         updated=excluded.updated,
                         final=CASE WHEN excluded.final=1 THEN 1 ELSE sales_live.final END""",
                    (src, day, gross, net, orders, now, final))
        n_ok += 1
    con.commit()
    return jsonify({"ok": True, "imported": n_ok, "skipped": skipped})

@app.route("/api/sales/report_test", methods=["POST"])
def api_sales_report_test():
    require_owner()
    con = db()
    day = (request.args.get("day") or "").strip()
    try:
        d = datetime.strptime(day, "%Y-%m-%d").date() if day else (datetime.now(TZ()).date() - timedelta(days=1))
    except Exception:
        d = datetime.now(TZ()).date() - timedelta(days=1)
    kind = (request.args.get("kind") or "daily").strip()
    if kind == "weekly":
        # Monday of the most recently completed week.
        today = datetime.now(TZ()).date()
        mon = today - timedelta(days=today.weekday() + 7)
        ok, msg = send_weekly_sales_email(con, mon, test=True)
        return jsonify({"ok": ok, "msg": msg, "week": mon.isoformat()})
    ok, msg = send_daily_sales_email(con, d, test=True)
    return jsonify({"ok": ok, "msg": msg, "day": d.isoformat()})

@app.route("/api/sales/live")
def api_sales_live():
    require_owner()
    con = db()
    day = request.args.get("day") or _today_key()
    rows = {r["source"]: dict(r) for r in con.execute("SELECT * FROM sales_live WHERE day=?", (day,)).fetchall()}
    out = []
    tot_net = tot_gross = 0.0; tot_orders = 0; tot_ref_n = 0; tot_ref_amt = 0.0
    for src, label in SALES_SOURCES.items():
        r = rows.get(src)
        rn = (r.get("ref_n") if r else 0) or 0
        ra = (r.get("ref_amt") if r else 0) or 0.0
        if r:
            tot_net += r["net"]; tot_gross += r["gross"]; tot_orders += r["orders"]
            tot_ref_n += rn; tot_ref_amt += ra
        out.append({"source": src, "label": label,
                    "net": r["net"] if r else None, "gross": r["gross"] if r else None,
                    "orders": r["orders"] if r else None, "updated": r["updated"] if r else None,
                    "ref_n": rn, "ref_amt": round(ra, 2)})
    return jsonify({"day": day, "channels": out,
                    "total_net": round(tot_net, 2), "total_gross": round(tot_gross, 2),
                    "total_orders": tot_orders, "total_ref_n": tot_ref_n, "total_ref_amt": round(tot_ref_amt, 2),
                    "token_set": bool(get_setting(con, "sales_token", "")),
                    "enabled": get_setting(con, "sales_live", "1") == "1"})

@app.route("/api/sales/token")
def api_sales_token():
    require_owner()
    con = db()
    return jsonify({"token": get_setting(con, "sales_token", ""), "lan_ip": lan_ip(), "port": str(PORT)})

@app.route("/sales")
def sales_page():
    if not valid_owner_cookie(db()):
        return redirect("/owner/login")
    return render_template("sales.html")

@app.route("/api/sales/history")
def api_sales_history():
    require_owner()
    con = db()
    try:
        ndays = max(1, min(120, int(request.args.get("days", "30"))))
    except Exception:
        ndays = 30
    today = _today_key()
    rows = con.execute("""SELECT day, source, gross, net, orders, updated, final FROM sales_live
                          WHERE day >= date(?, ?) ORDER BY day DESC""",
                       (today, "-%d days" % ndays)).fetchall()
    byday = {}
    for r in rows:
        d = byday.setdefault(r["day"], {"day": r["day"], "ch": {}, "net": 0.0, "gross": 0.0,
                                        "orders": 0, "updated": 0, "final": 1})
        d["ch"][r["source"]] = {"net": r["net"], "gross": r["gross"], "orders": r["orders"],
                                "updated": r["updated"], "final": r["final"]}
        d["net"] += r["net"]; d["gross"] += r["gross"]; d["orders"] += r["orders"]
        d["updated"] = max(d["updated"], r["updated"] or 0)
        if not r["final"]:
            d["final"] = 0
    out = []
    for d in sorted(byday.values(), key=lambda x: x["day"], reverse=True):
        chans = [{"source": s, "label": SALES_SOURCES[s],
                  "net": round(d["ch"].get(s, {}).get("net", 0), 2),
                  "gross": round(d["ch"].get(s, {}).get("gross", 0), 2),
                  "orders": d["ch"].get(s, {}).get("orders", 0),
                  "final": bool(d["ch"].get(s, {}).get("final", 0)),
                  "has": s in d["ch"]} for s in SALES_SOURCES]
        out.append({"day": d["day"], "net": round(d["net"], 2), "gross": round(d["gross"], 2),
                    "orders": d["orders"], "updated": d["updated"],
                    "is_today": d["day"] == today, "final": bool(d["final"]), "channels": chans})
    return jsonify({"today": today, "days": out})

@app.route("/api/sales/range")
def api_sales_range():
    """Per-day, per-channel sales for an arbitrary [start,end] inclusive window.
    Feeds the Sales page week/month views. Also returns the previous equal-length
    window so the client can show comparisons without a second call."""
    require_owner()
    con = db()
    today = _today_key()
    try:
        start = request.args.get("start")
        end = request.args.get("end")
        datetime.strptime(start, "%Y-%m-%d"); datetime.strptime(end, "%Y-%m-%d")
    except Exception:
        return jsonify({"error": "bad dates"}), 400
    if end < start:
        start, end = end, start

    def span(d1, d2):
        rows = con.execute("""SELECT day, source, gross, net, orders, updated, final, ref_n, ref_amt
                              FROM sales_live WHERE day>=? AND day<=?""", (d1, d2)).fetchall()
        byday = {}
        for r in rows:
            d = byday.setdefault(r["day"], {})
            k = r.keys()
            d[r["source"]] = {"net": r["net"] or 0.0, "gross": r["gross"] or 0.0,
                              "orders": r["orders"] or 0, "final": bool(r["final"]),
                              "updated": r["updated"] or 0,
                              "ref_n": (r["ref_n"] if "ref_n" in k else 0) or 0,
                              "ref_amt": (r["ref_amt"] if "ref_amt" in k else 0) or 0.0}
        # emit every calendar day in the window (even empty ones) in order
        out = []
        cur = datetime.strptime(d1, "%Y-%m-%d").date()
        last = datetime.strptime(d2, "%Y-%m-%d").date()
        ch_tot = {s: {"net": 0.0, "gross": 0.0, "orders": 0, "ref_n": 0, "ref_amt": 0.0} for s in SALES_SOURCES}
        tn = tg = 0.0; to = 0; active = 0; tref_n = 0; tref_amt = 0.0
        while cur <= last:
            k = cur.isoformat()
            ch = byday.get(k, {})
            chans = []
            dn = dg = 0.0; do = 0; dref_n = 0; dref_amt = 0.0; has = False
            for s in SALES_SOURCES:
                c = ch.get(s)
                if c:
                    has = True
                    ch_tot[s]["net"] += c["net"]; ch_tot[s]["gross"] += c["gross"]; ch_tot[s]["orders"] += c["orders"]
                    ch_tot[s]["ref_n"] += c["ref_n"]; ch_tot[s]["ref_amt"] += c["ref_amt"]
                    dn += c["net"]; dg += c["gross"]; do += c["orders"]
                    dref_n += c["ref_n"]; dref_amt += c["ref_amt"]
                chans.append({"source": s, "label": SALES_SOURCES[s],
                              "net": round(c["net"], 2) if c else 0.0,
                              "gross": round(c["gross"], 2) if c else 0.0,
                              "orders": c["orders"] if c else 0, "has": bool(c),
                              "ref_n": c["ref_n"] if c else 0,
                              "ref_amt": round(c["ref_amt"], 2) if c else 0.0})
            if has:
                active += 1
            out.append({"day": k, "dow": cur.weekday(), "net": round(dn, 2), "gross": round(dg, 2),
                        "orders": do, "has": has, "is_today": k == today, "channels": chans,
                        "ref_n": dref_n, "ref_amt": round(dref_amt, 2)})
            tn += dn; tg += dg; to += do; tref_n += dref_n; tref_amt += dref_amt
            cur += timedelta(days=1)
        return {
            "days": out,
            "channels": [{"source": s, "label": SALES_SOURCES[s],
                          "net": round(ch_tot[s]["net"], 2), "gross": round(ch_tot[s]["gross"], 2),
                          "orders": ch_tot[s]["orders"],
                          "ref_n": ch_tot[s]["ref_n"], "ref_amt": round(ch_tot[s]["ref_amt"], 2)} for s in SALES_SOURCES],
            "total": {"net": round(tn, 2), "gross": round(tg, 2), "orders": to,
                      "active_days": active, "span_days": len(out),
                      "ref_n": tref_n, "ref_amt": round(tref_amt, 2)},
        }

    cur = span(start, end)
    sd = datetime.strptime(start, "%Y-%m-%d").date()
    ed = datetime.strptime(end, "%Y-%m-%d").date()
    n = (ed - sd).days + 1
    pstart = (sd - timedelta(days=n)).isoformat()
    pend = (sd - timedelta(days=1)).isoformat()
    prev = span(pstart, pend)
    return jsonify({"today": today, "start": start, "end": end,
                    "cur": cur, "prev": prev,
                    "prev_start": pstart, "prev_end": pend})

@app.route("/api/finance/summary")
def api_finance_summary():
    require_owner()
    con = db()
    import calendar
    period = request.args.get("period", "today")
    today = datetime.now(TZ()).date()
    if period == "week":
        start = today - timedelta(days=today.weekday())
        days = [start + timedelta(days=i) for i in range((today - start).days + 1)]
        pstart = start - timedelta(days=7)
        pdays = [pstart + timedelta(days=i) for i in range(len(days))]
        total_days = 7; label = "This week"
    elif period == "month":
        start = today.replace(day=1)
        days = [start + timedelta(days=i) for i in range((today - start).days + 1)]
        pm_last = start - timedelta(days=1); pstart = pm_last.replace(day=1)
        pdays = [pstart + timedelta(days=i) for i in range(len(days))]
        total_days = calendar.monthrange(today.year, today.month)[1]; label = today.strftime("%B")
    else:
        period = "today"; days = [today]; pdays = [today - timedelta(days=1)]
        total_days = 1; label = "Today"

    def epoch(d):
        return int(datetime(d.year, d.month, d.day, tzinfo=TZ()).timestamp())

    dim = calendar.monthrange(today.year, today.month)[1]
    now = int(time.time())

    ratios = {r["key"]: {"pct": r["pct"], "basis": r["basis"], "label": r["label"]}
              for r in con.execute("SELECT * FROM finance_ratios").fetchall()}
    rpct = lambda k, d=0.0: float(ratios.get(k, {}).get("pct", d) or 0)
    fx = con.execute("SELECT * FROM finance_fixed WHERE active=1 ORDER BY sort").fetchall()
    fixed_cash_m = sum(r["monthly"] for r in fx if r["kind"] == "fixed")
    noncash_m = sum(r["monthly"] for r in fx if r["kind"] == "noncash")

    def compute(dl, end_ep):
        ph = ",".join("?" * len(dl))
        rows = con.execute("SELECT source,SUM(net) n,SUM(gross) g FROM sales_live WHERE day IN (%s) GROUP BY source" % ph,
                           [d.isoformat() for d in dl]).fetchall()
        bc = {r["source"]: {"net": r["n"] or 0, "gross": r["g"] or 0} for r in rows}
        rev = sum(v["net"] for v in bc.values())
        pos_rev = bc.get("pos", {}).get("net", 0)
        fees = sum((bc[s]["gross"] - bc[s]["net"]) for s in ("doordash", "ubereats", "grubhub") if s in bc)
        lh, labor = _labor_between(con, epoch(dl[0]), end_ep)
        trow = con.execute("SELECT COUNT(*) n, COALESCE(SUM(amount),0) a FROM finance_txns WHERE kind='cogs' AND day IN (%s)" % ph,
                           [d.isoformat() for d in dl]).fetchone()
        cogs_actual = trow["a"] or 0; cogs_n = trow["n"] or 0
        food_est = rpct("food") / 100.0 * rev
        food = cogs_actual if cogs_n else food_est
        proc = rpct("processing") / 100.0 * pos_rev
        roy = rpct("royalties") / 100.0 * rev
        nd = len(dl)
        fixed = fixed_cash_m / dim * nd
        noncash = noncash_m / dim * nd
        var = food + labor + fees + proc + roy
        net = rev - var - fixed
        book = net - noncash
        return {"rev": rev, "pos_rev": pos_rev, "bc": bc, "fees": fees, "lh": lh, "labor": labor,
                "food": food, "food_est": food_est, "cogs_actual": cogs_actual, "cogs_n": cogs_n,
                "proc": proc, "roy": roy, "fixed": fixed, "noncash": noncash,
                "var": var, "net": net, "book": book, "nd": nd}

    c = compute(days, now)
    p = compute(pdays, epoch(pdays[-1]) + 86400)
    rev = c["rev"]

    costs = [
        {"key": "food",       "label": "Food & COGS",          "amount": round(c["food"], 2),  "note": (str(c["cogs_n"]) + " receipts · actual") if c["cogs_n"] else ("est. " + str(rpct("food")) + "% of sales"), "actual": bool(c["cogs_n"])},
        {"key": "labor",      "label": "Labor",                "amount": round(c["labor"], 2), "note": round(c["lh"], 1).__str__() + "h worked"},
        {"key": "delivery",   "label": "Delivery commissions", "amount": round(c["fees"], 2),  "note": "kept by DoorDash/Uber/Grubhub"},
        {"key": "processing", "label": "Card processing",      "amount": round(c["proc"], 2),  "note": "est. " + str(rpct("processing")) + "% of POS"},
        {"key": "royalties",  "label": "Franchise royalties",  "amount": round(c["roy"], 2),   "note": "est. " + str(rpct("royalties")) + "% of sales"},
        {"key": "fixed",      "label": "Fixed costs",          "amount": round(c["fixed"], 2), "note": "rent, insurance, lease, loan"},
    ]
    costs = [x for x in costs if x["amount"]]

    prime = c["food"] + c["labor"]
    var_rate = (c["var"] / rev) if rev else 0
    fixed_daily = fixed_cash_m / dim
    breakeven_daily = round(fixed_daily / (1 - var_rate), 2) if (rev and var_rate < 1) else None

    proj = None
    if period in ("week", "month") and c["nd"]:
        f = total_days / float(c["nd"])
        proj = {"revenue": round(rev * f, 2), "profit": round(c["net"] * f, 2),
                "breakeven": round(fixed_cash_m if period == "month" else fixed_cash_m / dim * 7, 2)}

    import json as _json
    recon = None
    rrow = con.execute("""SELECT * FROM finance_pnl WHERE period_key NOT IN ('month','week','today')
                          ORDER BY period_start DESC LIMIT 1""").fetchone()
    if not rrow:
        rrow = con.execute("SELECT * FROM finance_pnl WHERE period_key='month'").fetchone()
    if rrow:
        recon = {"label": rrow["label"], "income": round(rrow["income"], 2), "cogs": round(rrow["cogs"], 2),
                 "gross_profit": round(rrow["gross_profit"], 2), "expenses": round(rrow["expenses"], 2),
                 "net": round(rrow["net"], 2),
                 "margin": round(rrow["net"] / rrow["income"] * 100, 1) if rrow["income"] else 0,
                 "categories": _json.loads(rrow["categories"] or "[]"), "updated": rrow["updated"],
                 "period": (rrow["period_start"] + " – " + rrow["period_end"]) if rrow["period_start"] else ""}

    fixed_items = [{"key": r["key"], "label": r["label"], "monthly": round(r["monthly"], 2),
                    "kind": r["kind"], "active": bool(r["active"])}
                   for r in con.execute("SELECT * FROM finance_fixed ORDER BY sort").fetchall()]
    ratio_items = [{"key": r["key"], "label": r["label"], "pct": r["pct"], "basis": r["basis"]}
                   for r in con.execute("SELECT * FROM finance_ratios ORDER BY sort").fetchall()]

    tph = ",".join("?" * len(days))
    txns = [{"day": r["day"], "payee": r["payee"], "amount": round(r["amount"], 2),
             "category": r["category"], "kind": r["kind"], "account": r["account"], "source": r["source"]}
            for r in con.execute("SELECT * FROM finance_txns WHERE day IN (%s) ORDER BY day DESC, id DESC LIMIT 40" % tph,
                                 [d.isoformat() for d in days]).fetchall()]
    txn_total = round(sum(t["amount"] for t in txns if t["kind"] != "income"), 2)

    return jsonify({
        "period": period, "label": label,
        "revenue": round(rev, 2),
        "channels": [{"source": s, "net": round(c["bc"].get(s, {}).get("net", 0), 2)} for s in ("pos", "doordash", "ubereats", "grubhub")],
        "food": round(c["food"], 2), "labor": round(c["labor"], 2), "labor_hours": round(c["lh"], 2),
        "delivery_fees": round(c["fees"], 2), "processing": round(c["proc"], 2), "royalties": round(c["roy"], 2),
        "fixed": round(c["fixed"], 2), "fixed_monthly": round(fixed_cash_m, 2), "noncash": round(c["noncash"], 2),
        "costs": costs,
        "profit": round(c["net"], 2), "book_profit": round(c["book"], 2),
        "margin": round(c["net"] / rev * 100, 1) if rev else 0,
        "labor_pct": round(c["labor"] / rev * 100, 1) if rev else 0,
        "prime": round(prime, 2), "prime_pct": round(prime / rev * 100, 1) if rev else 0,
        "breakeven_daily": breakeven_daily,
        "prev": {"revenue": round(p["rev"], 2), "labor": round(p["labor"], 2), "profit": round(p["net"], 2)},
        "projection": proj,
        "days": c["nd"], "total_days": total_days,
        "recon": recon,
        "fixed_items": fixed_items, "ratio_items": ratio_items,
        "txns": txns, "txn_total": txn_total, "food_actual": bool(c["cogs_n"]), "cogs_receipts": c["cogs_n"],
        "txns_connected": bool(con.execute("SELECT 1 FROM finance_txns LIMIT 1").fetchone()),
        "qbo_connected": bool(con.execute("SELECT 1 FROM finance_pnl LIMIT 1").fetchone()),
        "wages_placeholder": get_setting(con, "wages_placeholder") == "1",
    })

@app.route("/api/finance/settings", methods=["POST"])
def api_finance_settings():
    require_owner()
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    now = int(time.time())
    if "ratio" in d:
        try:
            con.execute("UPDATE finance_ratios SET pct=?,updated=? WHERE key=?",
                        (max(0.0, min(100.0, float(d["pct"]))), now, str(d["ratio"])[:40]))
        except Exception: pass
    if "fixed" in d:
        k = str(d["fixed"])[:40]
        if "monthly" in d:
            try: con.execute("UPDATE finance_fixed SET monthly=?,updated=? WHERE key=?",
                             (max(0.0, float(d["monthly"])), now, k))
            except Exception: pass
        if "active" in d:
            con.execute("UPDATE finance_fixed SET active=?,updated=? WHERE key=?",
                        (1 if d["active"] else 0, now, k))
        if d.get("new") and d.get("label"):
            try: con.execute("""INSERT OR IGNORE INTO finance_fixed(key,label,monthly,kind,sort,active,updated)
                                VALUES(?,?,?,?,?,1,?)""",
                             (k, str(d["label"])[:40], float(d.get("monthly") or 0), "fixed", 99, now))
            except Exception: pass
        if d.get("remove"):
            con.execute("DELETE FROM finance_fixed WHERE key=?", (k,))
    con.commit()
    return jsonify({"ok": True})

@app.route("/api/finance/ingest", methods=["POST"])
def api_finance_ingest():
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    tok = get_setting(con, "sales_token", "")
    if not tok or str(d.get("token", "")) != tok:
        return jsonify({"ok": False, "error": "bad token"}), 403
    import json as _json
    saved = 0
    p = d.get("pnl")
    if p:
        def f(x):
            try: return float(x or 0)
            except Exception: return 0.0
        con.execute("""INSERT INTO finance_pnl(period_key,label,income,cogs,gross_profit,expenses,net,categories,period_start,period_end,updated)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(period_key) DO UPDATE SET label=excluded.label,income=excluded.income,cogs=excluded.cogs,
                         gross_profit=excluded.gross_profit,expenses=excluded.expenses,net=excluded.net,
                         categories=excluded.categories,period_start=excluded.period_start,period_end=excluded.period_end,updated=excluded.updated""",
                    (str(p.get("period_key", "month"))[:40], str(p.get("label", ""))[:60],
                     f(p.get("income")), f(p.get("cogs")), f(p.get("gross_profit")),
                     f(p.get("expenses")), f(p.get("net")), _json.dumps(p.get("categories") or [])[:20000],
                     str(p.get("period_start", ""))[:10], str(p.get("period_end", ""))[:10], int(time.time())))
        saved += 1
        if d.get("autotune") and f(p.get("income")) > 0:
            inc = f(p.get("income")); cats = p.get("categories") or []
            pos = sum(f(x.get("amount")) for x in cats if x.get("kind") == "income" and "pos" in str(x.get("group", "")).lower()) or inc
            def grp(name):
                return sum(f(x.get("amount")) for x in cats if name in str(x.get("group", "")).lower())
            tune = {"food": (f(p.get("cogs")) / inc * 100, inc),
                    "royalties": (grp("royalt") / inc * 100, inc),
                    "processing": (grp("cardpointe") / pos * 100 if pos else 0, pos)}
            for key, (pct, base) in tune.items():
                if base and 0 < pct < 100:
                    con.execute("UPDATE finance_ratios SET pct=?,updated=? WHERE key=?",
                                (round(pct, 2), int(time.time()), key))
    for it in (d.get("fixed") or []):
        try:
            con.execute("UPDATE finance_fixed SET monthly=?,updated=? WHERE key=?",
                        (float(it.get("monthly") or 0), int(time.time()), str(it.get("key", ""))[:40]))
        except Exception: pass
    day = str(d.get("day", "")).strip() or _today_key()
    for it in (d.get("expenses") or []):
        cat = str(it.get("category", "Uncategorized"))[:60]
        try: amt = float(it.get("amount") or 0)
        except Exception: amt = 0.0
        con.execute("""INSERT INTO finance_expenses(category,day,amount,source,updated) VALUES(?,?,?,?,?)
                       ON CONFLICT(category,day) DO UPDATE SET amount=excluded.amount, updated=excluded.updated""",
                    (cat, day, amt, str(d.get("source", "quickbooks")), int(time.time())))
        saved += 1
    for it in (d.get("txns") or []):
        try: amt = float(it.get("amount") or 0)
        except Exception: amt = 0.0
        ext = str(it.get("ext_id") or "")[:120]
        if not ext:
            ext = hashlib.sha1(("%s|%s|%s|%s" % (it.get("day"), it.get("payee"), amt, it.get("category"))).encode()).hexdigest()
        con.execute("""INSERT INTO finance_txns(ext_id,day,payee,descr,amount,category,kind,account,source,updated)
                       VALUES(?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(ext_id) DO UPDATE SET day=excluded.day,payee=excluded.payee,amount=excluded.amount,
                         category=excluded.category,kind=excluded.kind,account=excluded.account,updated=excluded.updated""",
                    (ext, str(it.get("day", ""))[:10] or day, str(it.get("payee", ""))[:80], str(it.get("descr", ""))[:200],
                     amt, str(it.get("category", "Uncategorized"))[:60], str(it.get("kind", "expense"))[:20],
                     str(it.get("account", ""))[:40], str(it.get("source", "gmail"))[:40], int(time.time())))
        saved += 1
    con.commit()
    return jsonify({"ok": True, "saved": saved})

@app.route("/api/state")
def api_state():
    con = db()
    emps = con.execute("SELECT id,name FROM employees WHERE active=1 ORDER BY sort_order,name").fetchall()
    open_p = con.execute("""SELECT p.emp_id, p.clock_in, e.name FROM punches p
                            JOIN employees e ON e.id=p.emp_id
                            WHERE p.clock_out IS NULL ORDER BY p.clock_in""").fetchall()
    roster = [{"emp_id": r["emp_id"], "name": r["name"], "since": r["clock_in"]} for r in open_p]
    return jsonify({
        "store": get_setting(con, "store_name"),
        "now": int(time.time()),
        "employees": [{"id": e["id"], "name": e["name"]} for e in emps],
        "roster": roster,
        "photo_on_punch": get_setting(con, "photo_on_punch") == "1",
    })

# Serializes the read-toggle-write of every punch across all waitress threads (and the
# watcher, which posts over HTTP into this same process) so two near-simultaneous taps
# can't both read "no open punch" and both clock in. Punches are ~1ms so contention is nil.
PUNCH_LOCK = threading.Lock()
PUNCH_DEBOUNCE_S = 8   # a second tap within this many seconds is a duplicate, not a toggle

@app.route("/api/punch", methods=["POST"])
def api_punch():
    data = request.get_json(force=True, silent=True) or {}
    pin = str(data.get("pin", "")).strip()
    con = db()
    emp = con.execute("SELECT * FROM employees WHERE pin=? AND active=1", (pin,)).fetchone()
    if not emp:
        return jsonify({"ok": False, "error": "PIN not recognized"}), 404
    now = int(time.time())
    photo_name = None
    photo_b64 = data.get("photo")
    if photo_b64 and get_setting(con, "photo_on_punch") == "1":
        photo_name = save_photo(emp["id"], photo_b64)
    with PUNCH_LOCK:
        # Debounce double-taps / immediate retries: don't toggle twice within a few seconds.
        recent = con.execute("SELECT clock_in, clock_out FROM punches WHERE emp_id=? ORDER BY id DESC LIMIT 1",
                             (emp["id"],)).fetchone()
        if recent:
            last_event = recent["clock_out"] if recent["clock_out"] is not None else recent["clock_in"]
            if last_event and 0 <= (now - last_event) < PUNCH_DEBOUNCE_S:
                action = "in" if recent["clock_out"] is None else "out"
                return jsonify({"ok": True, "action": action, "name": emp["name"],
                                "time": last_event, "dup": True})
        open_p = con.execute("SELECT id FROM punches WHERE emp_id=? AND clock_out IS NULL ORDER BY clock_in DESC",
                             (emp["id"],)).fetchone()
        if open_p:
            con.execute("UPDATE punches SET clock_out=?, photo_out=? WHERE id=?", (now, photo_name, open_p["id"]))
            audit(con, emp["name"], "clock_out", f"punch {open_p['id']}")
            action = "out"
        else:
            con.execute("""INSERT INTO punches(emp_id,clock_in,clock_out,source,note,photo,created_at)
                           VALUES(?,?,?,?,?,?,?)""", (emp["id"], now, None, "kiosk", "", photo_name, now))
            audit(con, emp["name"], "clock_in", "")
            action = "in"
        con.commit()
    notify_punch_async(emp["name"], action, now)
    return jsonify({"ok": True, "action": action, "name": emp["name"], "time": now})

@app.route("/api/punch/sync", methods=["POST"])
def api_punch_sync():
    """Replay punches the kiosk recorded while it couldn't reach the server.
    Each event {pin, at, cid} is applied in order with its ORIGINAL time, and
    deduped by cid so a retry never double-punches."""
    data = request.get_json(force=True, silent=True) or {}
    events = data.get("events") or []
    con = db()
    results = []
    # oldest first so clock-in/out alternation replays correctly; under the punch lock so
    # a replay and a live punch for the same person can't both see "no open punch".
    with PUNCH_LOCK:
      for ev in sorted(events, key=lambda e: e.get("at", 0)):
        cid = str(ev.get("cid", "")).strip()
        pin = str(ev.get("pin", "")).strip()
        at = int(ev.get("at") or 0)
        if not cid or not pin or not at:
            results.append({"cid": cid, "ok": False, "error": "bad event"}); continue
        if con.execute("SELECT 1 FROM kiosk_synced WHERE cid=?", (cid,)).fetchone():
            results.append({"cid": cid, "ok": True, "dup": True}); continue
        emp = con.execute("SELECT * FROM employees WHERE pin=? AND active=1", (pin,)).fetchone()
        if not emp:
            # record so we don't retry a bad PIN forever
            con.execute("INSERT OR IGNORE INTO kiosk_synced(cid,at,processed) VALUES(?,?,1)", (cid, at))
            con.commit()
            results.append({"cid": cid, "ok": False, "error": "PIN not recognized"}); continue
        openp = con.execute("SELECT * FROM punches WHERE emp_id=? AND clock_out IS NULL ORDER BY clock_in DESC",
                            (emp["id"],)).fetchone()
        if openp and at > (openp["clock_in"] or 0):
            con.execute("UPDATE punches SET clock_out=? WHERE id=?", (at, openp["id"]))
            audit(con, emp["name"], "clock_out", f"offline-sync punch {openp['id']}")
            action = "out"
        else:
            con.execute("""INSERT INTO punches(emp_id,clock_in,clock_out,source,note,photo,created_at)
                           VALUES(?,?,?,?,?,?,?)""", (emp["id"], at, None, "kiosk-offline", "", None, int(time.time())))
            audit(con, emp["name"], "clock_in", "offline-sync")
            action = "in"
        con.execute("INSERT OR IGNORE INTO kiosk_synced(cid,at,processed) VALUES(?,?,1)", (cid, at))
        con.commit()
        results.append({"cid": cid, "ok": True, "action": action, "name": emp["name"]})
    return jsonify({"ok": True, "results": results})

@app.route("/employee")
def employee_page():
    if not valid_owner_cookie(db()):
        return redirect("/owner/login")
    return render_template("employee.html")

@app.route("/api/employee/<int:eid>")
def api_employee(eid):
    require_owner()
    con = db()
    e = con.execute("SELECT * FROM employees WHERE id=?", (eid,)).fetchone()
    if not e:
        return jsonify({"error": "not found"}), 404
    now = int(time.time())
    openp = con.execute("SELECT clock_in FROM punches WHERE emp_id=? AND clock_out IS NULL ORDER BY clock_in DESC",
                        (eid,)).fetchone()
    today_start = int(datetime.now(TZ()).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    wk = this_week_key(); wk_start, _ = week_bounds(wk)

    def hours_between(a, b):
        tot = 0.0
        for p in con.execute("""SELECT clock_in, clock_out FROM punches WHERE emp_id=?
                                AND clock_in < ? AND COALESCE(clock_out,?) > ?""", (eid, b, now, a)):
            s = max(p["clock_in"], a); en = min(p["clock_out"] or now, b)
            tot += max(0, en - s) / 3600.0
        return round(tot, 2)

    keys = e.keys()
    punches = []
    for p in con.execute("""SELECT id, clock_in, clock_out, source, photo, photo_out, edited FROM punches
                            WHERE emp_id=? ORDER BY clock_in DESC LIMIT 40""", (eid,)):
        dur = ((p["clock_out"] or now) - p["clock_in"]) / 3600.0
        punches.append({"id": p["id"], "in": p["clock_in"], "out": p["clock_out"], "hours": round(dur, 2),
                        "open": p["clock_out"] is None, "source": p["source"],
                        "edited": bool(p["edited"]),
                        "photo": p["photo"], "photo_out": p["photo_out"]})
    shifts = []
    for s in con.execute("""SELECT id, day, area, start_min, end_min, note FROM sched_shifts
                            WHERE emp_id=? AND day>=? ORDER BY day, start_min LIMIT 30""", (eid, _today_key())):
        shifts.append({"id": s["id"], "day": s["day"], "area": s["area"], "start": s["start_min"],
                       "end": s["end_min"], "note": s["note"]})
    g = con.execute("""SELECT ytd_gross,ytd_net,ytd_tips,ytd_taxes,last_check_date,last_check_net,
                         last_check_gross,last_check_tips,updated FROM emp_gusto WHERE emp_id=?""", (eid,)).fetchone()
    gusto = None
    if g and (g["updated"] or 0):
        gusto = {"ytd_gross": g["ytd_gross"], "ytd_net": g["ytd_net"], "ytd_tips": g["ytd_tips"],
                 "ytd_taxes": g["ytd_taxes"], "last_check_date": g["last_check_date"],
                 "last_check_net": g["last_check_net"], "last_check_gross": g["last_check_gross"],
                 "last_check_tips": g["last_check_tips"], "updated": g["updated"]}
    rate = e["rate"] or 0
    h_week = hours_between(wk_start, now)
    return jsonify({
        "gusto": gusto,
        "id": eid, "name": e["name"],
        "pin": (e["pin"] if "pin" in keys else "") or "",
        "email": (e["email"] if "email" in keys else "") or "",
        "phone": (e["phone"] if "phone" in keys else "") or "",
        "active": bool(e["active"]),
        "pay_type": (e["pay_type"] if "pay_type" in keys else "check") or "check",
        "ot_threshold": (e["ot_threshold"] if "ot_threshold" in keys else 40) or 40,
        "rate": rate, "ot_rate": (e["ot_rate"] if "ot_rate" in keys else None),
        "on_clock": bool(openp), "since": (openp["clock_in"] if openp else None),
        "hours": {"today": hours_between(today_start, now), "week": h_week,
                  "last_week": hours_between(wk_start - 7 * 86400, wk_start)},
        "week_pay": round(h_week * rate, 2),
        "punches": punches, "shifts": shifts,
    })

def save_photo(emp_id, b64):
    try:
        import base64
        head, _, body = b64.partition(",")
        raw = base64.b64decode(body or head)
        fn = f"{emp_id}_{int(time.time())}.jpg"
        with open(os.path.join(PHOTOS, fn), "wb") as f:
            f.write(raw)
        return fn
    except Exception:
        return None

@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    data = request.get_json(force=True, silent=True) or {}
    con = db()
    if str(data.get("pin", "")) == get_setting(con, "admin_pin", "1234"):
        audit(con, "admin", "login", ""); con.commit()
        resp = make_response(jsonify({"ok": True, "token": new_token(),
                                      "store": get_setting(con, "store_name")}))
        resp.set_cookie(MGR_COOKIE, make_mgr_cookie(con), max_age=12 * 3600,
                        httponly=True, samesite="Lax", secure=is_public_host(), path="/")
        return resp
    return jsonify({"ok": False, "error": "Incorrect manager PIN"}), 401

def _labor_between(con, start, end):
    """Hours and labor $ worked within [start, end), counting each punch's overlap."""
    now = int(time.time())
    rows = con.execute("""SELECT p.clock_in, p.clock_out, e.rate FROM punches p
                          JOIN employees e ON e.id=p.emp_id
                          WHERE p.clock_in < ? AND COALESCE(p.clock_out, ?) > ?""", (end, now, start)).fetchall()
    hrs = lab = 0.0
    for p in rows:
        a = max(p["clock_in"], start); b = min(p["clock_out"] or now, end)
        if b > a:
            h = (b - a) / 3600.0; hrs += h; lab += h * (p["rate"] or 0)
    return round(hrs, 2), round(lab, 2)

@app.route("/api/admin/dashboard")
def admin_dashboard():
    require_admin()
    con = db()
    wk = this_week_key()
    rows, tot = compute_week(con, wk)
    now = int(time.time())
    open_p = con.execute("""SELECT p.*, e.name, e.rate FROM punches p JOIN employees e ON e.id=p.emp_id
                            WHERE p.clock_out IS NULL ORDER BY p.clock_in""").fetchall()
    on_now = [{"id": r["emp_id"], "name": r["name"], "since": r["clock_in"], "photo": r["photo"],
               "elapsed_h": round((now - r["clock_in"]) / 3600.0, 2)} for r in open_p]
    today_start = int(datetime.now(TZ()).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    today_punches = con.execute("""SELECT p.clock_in, p.clock_out, e.rate FROM punches p
                                   JOIN employees e ON e.id=p.emp_id WHERE p.clock_in>=?""", (today_start,)).fetchall()
    today_hours = sum(((p["clock_out"] or now) - p["clock_in"]) / 3600.0 for p in today_punches)
    today_labor = sum(((p["clock_out"] or now) - p["clock_in"]) / 3600.0 * (p["rate"] or 0) for p in today_punches)
    rec = con.execute("""SELECT p.clock_in, p.clock_out, p.photo, p.photo_out, p.emp_id, e.name
                         FROM punches p JOIN employees e ON e.id=p.emp_id
                         ORDER BY p.clock_in DESC LIMIT 25""").fetchall()
    events = []
    for p in rec:
        events.append({"id": p["emp_id"], "name": p["name"], "action": "in", "ts": p["clock_in"], "photo": p["photo"]})
        if p["clock_out"]:
            events.append({"id": p["emp_id"], "name": p["name"], "action": "out", "ts": p["clock_out"], "photo": p["photo_out"]})
    events.sort(key=lambda x: x["ts"], reverse=True)
    recent = events[:8]
    wk_start, _ = week_bounds(wk)
    tw_h, tw_l = _labor_between(con, wk_start, now)
    lw_h, lw_l = _labor_between(con, wk_start - 7 * 86400, now - 7 * 86400)
    td_h, td_l = _labor_between(con, today_start, now)
    ltd_h, ltd_l = _labor_between(con, today_start - 7 * 86400, now - 7 * 86400)
    compare = {
        "wtd":   {"hours": tw_h, "labor": tw_l, "prev_hours": lw_h, "prev_labor": lw_l},
        "today": {"hours": td_h, "labor": td_l, "prev_hours": ltd_h, "prev_labor": ltd_l},
    }
    warn = [r for r in rows if r["ot"] > 0 or (r["hrs"] >= 0.85 * (
             (con.execute("SELECT ot_threshold FROM employees WHERE id=?", (r["id"],)).fetchone()[0]) or 40))]
    return jsonify({
        "store": get_setting(con, "store_name"),
        "week": wk, "rows": rows, "totals": tot,
        "on_now": on_now,
        "today_hours": round(today_hours, 2),
        "today_labor": round(today_labor, 2),
        "compare": compare,
        "recent": recent,
        "ot_warnings": [{"id": r["id"], "name": r["name"], "hrs": r["hrs"], "ot": r["ot"]} for r in warn],
        "wages_placeholder": get_setting(con, "wages_placeholder") == "1",
    })

@app.route("/api/admin/report")
def admin_report():
    require_admin()
    con = db()
    wk = request.args.get("week") or this_week_key()
    rows, tot = compute_week(con, wk)
    s, e = week_bounds(wk)
    return jsonify({"week": wk, "rows": rows, "totals": tot,
                    "range": [s, e], "this_week": wk == this_week_key(),
                    "wages_placeholder": get_setting(con, "wages_placeholder") == "1"})

@app.route("/api/admin/report.csv")
def admin_report_csv():
    require_admin()
    con = db()
    wk = request.args.get("week") or this_week_key()
    rows, tot = compute_week(con, wk)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([get_setting(con, "store_name"), "Week of", wk])
    w.writerow(["Employee", "Reg hrs", "OT hrs", "Total hrs", "Rate", "OT rate", "Gross pay"])
    for r in rows:
        w.writerow([r["name"], r["reg"], r["ot"], r["hrs"],
                    f'{r["rate"]:.2f}', f'{r["ot_rate"]:.2f}', f'{r["pay"]:.2f}'])
    w.writerow(["TOTAL", tot["reg"], tot["ot"], tot["hrs"], "", "", f'{tot["pay"]:.2f}'])
    out = buf.getvalue()
    return app.response_class(out, mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="hours_{wk}.csv"'})

def payroll_week_data(con, wk):
    """Per-employee payroll figures for the week, split by check/cash, with daily breakdown."""
    start, end = week_bounds(wk)
    emps = con.execute("SELECT * FROM employees WHERE active=1 ORDER BY sort_order,name").fetchall()
    check, cash = [], []
    for e in emps:
        ps = con.execute("SELECT * FROM punches WHERE emp_id=? AND clock_in>=? AND clock_in<? ORDER BY clock_in",
                         (e["id"], start, end)).fetchall()
        total = round(sum(hours_of(p) for p in ps), 2)
        rate = e["rate"] or 0.0
        otr = e["ot_rate"] if e["ot_rate"] is not None else rate
        thr = e["ot_threshold"] or 40
        days = []
        for i in range(7):
            ds = start + i * 86400; de = ds + 86400
            dps = [p for p in ps if ds <= p["clock_in"] < de]
            dh = round(sum(hours_of(p) for p in dps), 2)
            din = min((p["clock_in"] for p in dps), default=None)
            douts = [p["clock_out"] for p in dps if p["clock_out"]]
            dout = max(douts) if douts else None
            days.append({"in": din, "out": dout, "hrs": dh})
        rec = {"name": e["name"], "total": total, "rate": rate, "ot_rate": otr,
               "tip_hrs": round(min(total, 40), 2), "days": days}
        if (e["pay_type"] or "check") == "cash":
            rec["cash_pay"] = round(total * rate, 2)
            cash.append(rec)
        else:
            reg = round(min(total, thr), 2); ot = round(max(0, total - thr), 2)
            rec.update({"reg": reg, "ot": ot, "gross_check": round(reg * rate, 2),
                        "cash_ot_pay": round(ot * otr, 2)})
            check.append(rec)
    return check, cash

PAYROLL_TEMPLATE = os.path.join(BASE, "templates", "payroll_template.xlsx")

def generate_payroll_xlsx(con, wk):
    """Fill the owner's OWN payroll workbook (formulas intact) with this week's employees"""
    import openpyxl
    start, end = week_bounds(wk)
    wb = openpyxl.load_workbook(PAYROLL_TEMPLATE)
    def _sheet(key):
        for n in wb.sheetnames:
            if key in n:
                return wb[n]
        return None
    setup = _sheet("Setup"); tt = _sheet("Time Tracker")
    emps = con.execute("SELECT * FROM employees WHERE active=1 ORDER BY sort_order,name").fetchall()
    checks_all = [e for e in emps if (e["pay_type"] or "check") != "cash"]
    cashes_all = [e for e in emps if (e["pay_type"] or "check") == "cash"]
    checks = checks_all[:10]
    cashes = cashes_all[:10]

    # Clear every name/rate/time slot first so a removed employee never lingers in
    # a lower row and a newly-added one always lands in the next open slot. Only the
    # input cells are touched — the template's formula columns are left intact.
    IN_OUT_COLS = [c for d in range(7) for c in (4 + 3 * d, 5 + 3 * d)]  # clock-in/out per day
    for i in range(10):  # check block: Setup rows 8-17, Time Tracker rows 7-16
        setup.cell(row=8 + i, column=2, value=None)
        setup.cell(row=8 + i, column=3, value=None)
        setup.cell(row=8 + i, column=4, value=None)
        for c in IN_OUT_COLS:
            tt.cell(row=7 + i, column=c, value=None)
    for j in range(10):  # cash block: Setup rows 21-30, Time Tracker rows 19-28
        setup.cell(row=21 + j, column=2, value=None)
        setup.cell(row=21 + j, column=3, value=None)
        for c in IN_OUT_COLS:
            tt.cell(row=19 + j, column=c, value=None)

    def day_times(eid):
        ps = con.execute("SELECT * FROM punches WHERE emp_id=? AND clock_in>=? AND clock_in<? ORDER BY clock_in",
                         (eid, start, end)).fetchall()
        out = []
        for i in range(7):
            ds = start + i * 86400; de = ds + 86400
            dps = [p for p in ps if ds <= p["clock_in"] < de]
            worked = sum((round_ts(p["clock_out"]) - round_ts(p["clock_in"])) for p in dps if p["clock_out"])
            if worked > 0:
                fin = round_ts(min(p["clock_in"] for p in dps))
                out.append((local_dt(fin).time(), local_dt(fin + worked).time()))
            else:
                out.append((None, None))
        return out

    TFMT = "h:mm AM/PM"
    def fill_times(ttrow, times):
        for d, (ci, co) in enumerate(times):
            if ci:
                a = tt.cell(row=ttrow, column=4 + 3 * d, value=ci); a.number_format = TFMT
                b = tt.cell(row=ttrow, column=5 + 3 * d, value=co); b.number_format = TFMT

    for i, e in enumerate(checks):
        setup.cell(row=8 + i, column=2, value=e["name"])
        setup.cell(row=8 + i, column=3, value=round(e["rate"] or 0, 2))
        setup.cell(row=8 + i, column=4, value=round(e["ot_rate"] if e["ot_rate"] is not None else 0, 2))
        fill_times(7 + i, day_times(e["id"]))
    for j, e in enumerate(cashes):
        setup.cell(row=21 + j, column=2, value=e["name"])
        setup.cell(row=21 + j, column=3, value=round(e["rate"] or 0, 2))
        fill_times(19 + j, day_times(e["id"]))

    bio = io.BytesIO(); wb.save(bio); return bio.getvalue()


def payroll_overflow(con):
    """How many active employees won't fit the workbook's 10-per-block layout."""
    emps = con.execute("SELECT pay_type FROM employees WHERE active=1").fetchall()
    nc = sum(1 for e in emps if (e["pay_type"] or "check") != "cash")
    ncash = sum(1 for e in emps if (e["pay_type"] or "check") == "cash")
    return max(0, nc - 10), max(0, ncash - 10)


@app.route("/api/admin/payroll.xlsx")
def admin_payroll_xlsx():
    require_admin()
    con = db()
    wk = request.args.get("week") or this_week_key()
    try:
        data = generate_payroll_xlsx(con, wk)
    except ImportError:
        return jsonify({"ok": False, "error": "Spreadsheet library not installed. Run: pip install openpyxl"}), 500
    audit(con, "admin", "payroll_export", wk); con.commit()
    return app.response_class(data,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="payroll_{wk}.xlsx"'})

@app.route("/api/admin/timesheet")
def admin_timesheet():
    require_admin()
    con = db()
    wk = request.args.get("week") or this_week_key()
    start, end = week_bounds(wk)
    emps = con.execute("SELECT * FROM employees ORDER BY sort_order,name").fetchall()
    out = []
    for e in emps:
        ps = con.execute("SELECT * FROM punches WHERE emp_id=? AND clock_in>=? AND clock_in<? ORDER BY clock_in",
                         (e["id"], start, end)).fetchall()
        if not ps and not e["active"]:
            continue
        shifts = [{"id": p["id"], "clock_in": p["clock_in"], "clock_out": p["clock_out"],
                   "edited": p["edited"], "auto_closed": p["auto_closed"], "note": p["note"],
                   "hours": round(hours_of(p), 2)} for p in ps]
        out.append({"emp_id": e["id"], "name": e["name"],
                    "hours": round(sum(hours_of(p) for p in ps), 2), "shifts": shifts})
    return jsonify({"week": wk, "employees": out, "this_week": wk == this_week_key()})

@app.route("/api/admin/punch", methods=["POST"])
def admin_edit_punch():
    require_admin()
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    pid = d.get("id")
    ci, co = d.get("clock_in"), d.get("clock_out")
    if co is not None and ci is not None and co < ci:
        return jsonify({"ok": False, "error": "Clock-out is before clock-in"}), 400
    if pid:
        con.execute("UPDATE punches SET clock_in=?,clock_out=?,edited=1,note=? WHERE id=?",
                    (ci, co, d.get("note", ""), pid))
        audit(con, "admin", "edit_punch", f"punch {pid}")
    else:
        emp = con.execute("SELECT * FROM employees WHERE id=?", (d.get("emp_id"),)).fetchone()
        if not emp:
            return jsonify({"ok": False, "error": "Unknown employee"}), 400
        con.execute("""INSERT INTO punches(emp_id,clock_in,clock_out,source,note,edited,created_at)
                       VALUES(?,?,?,?,?,1,?)""",
                    (emp["id"], ci, co, "admin", d.get("note", ""), int(time.time())))
        audit(con, "admin", "add_punch", f'{emp["name"]}')
    con.commit()
    return jsonify({"ok": True})

@app.route("/api/admin/punch/<int:pid>", methods=["DELETE"])
def admin_delete_punch(pid):
    require_admin()
    con = db()
    con.execute("DELETE FROM punches WHERE id=?", (pid,))
    audit(con, "admin", "delete_punch", f"punch {pid}")
    con.commit()
    return jsonify({"ok": True})

@app.route("/api/admin/employees", methods=["GET", "POST"])
def admin_employees():
    require_admin()
    con = db()
    if request.method == "GET":
        emps = con.execute("SELECT * FROM employees WHERE active=1 ORDER BY sort_order,name").fetchall()
        return jsonify([dict(e) for e in emps])
    d = request.get_json(force=True, silent=True) or {}
    pin = str(d.get("pin", "")).strip()
    eid = d.get("id")
    if pin:
        clash = con.execute("SELECT name FROM employees WHERE pin=? AND active=1 AND id IS NOT ?",
                            (pin, eid or -1)).fetchone()
        if clash:
            return jsonify({"ok": False, "error": f'PIN already used by {clash["name"]}'}), 400
    ot_rate = d.get("ot_rate")
    ot_rate = None if ot_rate in (None, "", "null") else float(ot_rate)
    email = (d.get("email") or "").strip()
    ptype = "cash" if d.get("pay_type") == "cash" else "check"
    if eid:
        con.execute("""UPDATE employees SET name=?,pin=?,email=?,pay_type=?,rate=?,ot_rate=?,ot_threshold=?,active=? WHERE id=?""",
                    (d.get("name"), pin, email, ptype, float(d.get("rate") or 0), ot_rate,
                     float(d.get("ot_threshold") or 40), 1 if d.get("active", True) else 0, eid))
        audit(con, "admin", "edit_employee", d.get("name", ""))
        con.commit()
        return jsonify({"ok": True, "id": eid})
    else:
        mx = con.execute("SELECT COALESCE(MAX(sort_order),0) FROM employees").fetchone()[0]
        cur = con.execute("""INSERT INTO employees(name,pin,email,pay_type,rate,ot_rate,ot_threshold,active,sort_order,created_at)
                       VALUES(?,?,?,?,?,?,?,1,?,?)""",
                    (d.get("name", "New employee"), pin, email, ptype, float(d.get("rate") or 0), ot_rate,
                     float(d.get("ot_threshold") or 40), mx + 1, int(time.time())))
        audit(con, "admin", "add_employee", d.get("name", ""))
        con.commit()
        return jsonify({"ok": True, "id": cur.lastrowid})

@app.route("/api/admin/employees/<int:eid>", methods=["DELETE"])
def admin_employee_delete(eid):
    require_admin()
    con = db()
    e = con.execute("SELECT name FROM employees WHERE id=?", (eid,)).fetchone()
    if not e:
        return jsonify({"ok": False, "error": "Not found"}), 404
    con.execute("UPDATE employees SET active=0 WHERE id=?", (eid,))
    con.execute("DELETE FROM sched_shifts WHERE emp_id=?", (eid,))
    audit(con, "admin", "remove_employee", e["name"])
    con.commit()
    return jsonify({"ok": True})

@app.route("/api/admin/photos")
def admin_photos():
    require_admin()
    con = db()
    rows = con.execute("""SELECT p.clock_in, p.clock_out, p.photo, p.photo_out, e.name
                          FROM punches p JOIN employees e ON e.id=p.emp_id
                          WHERE p.photo IS NOT NULL OR p.photo_out IS NOT NULL
                          ORDER BY p.clock_in DESC LIMIT 80""").fetchall()
    out = []
    for p in rows:
        if p["photo"]:
            out.append({"name": p["name"], "ts": p["clock_in"], "dir": "in", "file": p["photo"]})
        if p["photo_out"]:
            out.append({"name": p["name"], "ts": p["clock_out"] or p["clock_in"], "dir": "out", "file": p["photo_out"]})
    out.sort(key=lambda x: x["ts"], reverse=True)
    return jsonify(out[:100])

@app.route("/api/admin/audit")
def admin_audit():
    require_admin()
    con = db()
    rows = con.execute("SELECT * FROM audit ORDER BY ts DESC LIMIT 300").fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/admin/settings", methods=["GET", "POST"])
def admin_settings():
    require_admin()
    con = db()
    if request.method == "GET":
        rows = con.execute("SELECT key,value FROM settings").fetchall()
        s = {r["key"]: r["value"] for r in rows}
        s.pop("smtp_pass", None)
        s["smtp_pass_set"] = "1" if get_setting(con, "smtp_pass") else "0"
        s.pop("brevo_api_key", None)
        s["brevo_key_set"] = "1" if get_setting(con, "brevo_api_key") else "0"
        s.pop("owner_pass_hash", None); s.pop("cookie_secret", None)
        s["owner_login_set"] = "1" if get_setting(con, "owner_pass_hash") else "0"
        s["lan_ip"] = lan_ip()
        s["port"] = str(PORT)
        return jsonify(s)
    d = request.get_json(force=True, silent=True) or {}
    for k, v in d.items():
        if k in ("smtp_pass", "brevo_api_key") and v == "":
            continue
        if k == "owner_password":
            if str(v):
                set_setting(con, "owner_pass_hash", hash_pw(str(v)))
            continue
        if k in DEFAULT_SETTINGS:
            set_setting(con, k, v)
    audit(con, "admin", "settings", ",".join(d.keys()))
    con.commit()
    refresh_round(con)
    return jsonify({"ok": True})

@app.route("/api/admin/send_test", methods=["POST"])
def admin_send_test():
    require_admin()
    con = db()
    kind = (request.get_json(force=True, silent=True) or {}).get("kind", "weekly")
    if kind == "daily":
        y = (datetime.now(TZ()).date() - timedelta(days=1))
        ok, msg = send_daily_email(con, y, test=True)
    elif kind == "employee":
        prev = shift_add_days(this_week_key(), -7)
        ok, msg = send_employee_weekly(con, prev, test=True, only_to=get_setting(con, "report_email"))
    elif kind == "sales_daily":
        y = (datetime.now(TZ()).date() - timedelta(days=1))
        ok, msg = send_daily_sales_email(con, y, test=True)
    elif kind == "sales_weekly":
        today = datetime.now(TZ()).date()
        mon = today - timedelta(days=today.weekday() + 7)
        ok, msg = send_weekly_sales_email(con, mon, test=True)
    else:
        ok, msg = send_weekly_email(con, this_week_key(), test=True)
    return jsonify({"ok": ok, "msg": msg})

@app.route("/api/admin/run_report", methods=["POST"])
def admin_run_report():
    """Send a real (non-test) report on demand for the most recently completed
    week — the same report the Monday scheduler sends. Marks it sent so the
    scheduler won't duplicate it."""
    require_admin()
    con = db()
    kind = (request.get_json(force=True, silent=True) or {}).get("kind", "hours")
    if kind == "sales":
        today = datetime.now(TZ()).date()
        mon = today - timedelta(days=today.weekday() + 7)
        ok, msg = send_weekly_sales_email(con, mon)
        log_report(con, "weekly_sales", mon.isoformat() + " (manual)", ok, msg)
        if ok:
            set_setting(con, "last_weekly_sales_report", mon.isoformat()); con.commit()
        return jsonify({"ok": ok, "msg": msg, "range": mon.isoformat()})
    # hours (default)
    last_wk = shift_add_days(this_week_key(), -7)
    ok, msg = send_weekly_email(con, last_wk)
    log_report(con, "weekly_hours", last_wk + " (manual)", ok, msg)
    if ok:
        set_setting(con, "last_report_week", last_wk); con.commit()
    return jsonify({"ok": ok, "msg": msg, "week": last_wk})

@app.route("/api/admin/report_log")
def admin_report_log():
    require_admin()
    con = db()
    rows = con.execute("SELECT name,target,ok,msg,at FROM report_log ORDER BY id DESC LIMIT 40").fetchall()
    NAMES = {"daily_hours": "Daily hours", "daily_sales": "Daily sales",
             "weekly_hours": "Weekly hours", "weekly_sales": "Weekly sales",
             "employee_stubs": "Pay stubs"}
    out = []
    for r in rows:
        out.append({"name": NAMES.get(r["name"], r["name"]), "target": r["target"],
                    "ok": bool(r["ok"]), "msg": r["msg"], "at": r["at"]})
    return jsonify({"log": out,
                    "recipient": get_setting(con, "report_email", ""),
                    "cc_hours": get_setting(con, "report_cc", ""),
                    "cc_sales": get_setting(con, "sales_report_cc", "")})

@app.route("/api/admin/backup", methods=["POST"])
def admin_backup():
    require_admin()
    path = make_backup()
    return jsonify({"ok": True, "path": os.path.basename(path)})

@app.route("/api/admin/db")
def admin_db_download():
    """Download a consistent snapshot of the whole database. Token-authed so the
    always-on laptop can pull it for the migration and for nightly backups."""
    con = db()
    if request.args.get("key", "") != get_setting(con, "sales_token", ""):
        abort(403)
    try:
        path = make_backup()
    except Exception:
        path = DB
    from flask import send_file
    return send_file(path, as_attachment=True, download_name="timeclock.db",
                     mimetype="application/octet-stream")

def _git(args, timeout=120):
    return subprocess.run(["git", "-C", BASE] + args, capture_output=True, text=True, timeout=timeout)

def _git_info():
    try:
        if not os.path.isdir(os.path.join(BASE, ".git")):
            return {"git": False}
        commit = _git(["rev-parse", "--short", "HEAD"]).stdout.strip()
        date = _git(["log", "-1", "--date=format:%b %-d, %Y %-I:%M %p", "--format=%cd"]).stdout.strip()
        msg = _git(["log", "-1", "--format=%s"]).stdout.strip()
        return {"git": True, "commit": commit, "date": date, "message": msg}
    except Exception as ex:
        return {"git": False, "error": str(ex)[:120]}

@app.route("/api/admin/version")
def admin_version():
    require_admin()
    info = _git_info()
    if not info.get("git"):
        con = db()
        sha = get_setting(con, "installed_commit", "")
        if sha:
            info = {"git": False, "zip": True, "commit": sha[:7],
                    "date": get_setting(con, "installed_date", ""),
                    "message": get_setting(con, "installed_msg", "")}
        else:
            info["zip"] = True  # one-click zip updates are available
    return jsonify(info)

GH_REPO = "khuziedin/shahs-groton"
GH_ZIP = f"https://github.com/{GH_REPO}/archive/refs/heads/main.zip"
GH_API_HEAD = f"https://api.github.com/repos/{GH_REPO}/commits/main"
# Never overwritten by one-click update (local data / secrets / caches).
_UPD_SKIP_DIRS = {"data", ".git", "__pycache__", ".github"}
_UPD_SKIP_NAMES = {"config.json", "config.json.bak", "creds.py"}
_UPD_SKIP_EXT = {".db", ".db-wal", ".db-shm", ".pyc", ".log"}

def _gh_head():
    """Latest commit on main from the GitHub API: (sha, short, date_str, message)."""
    import urllib.request
    req = urllib.request.Request(GH_API_HEAD, headers={"User-Agent": "shahs-updater",
                                                       "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        j = json.loads(r.read().decode("utf-8"))
    sha = j.get("sha", "")
    msg = (j.get("commit", {}).get("message", "") or "").split("\n")[0][:120]
    raw = j.get("commit", {}).get("committer", {}).get("date", "")  # 2026-12-31T07:30:00Z
    date_str = raw
    try:
        dt = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(TZ())
        date_str = dt.strftime(_win("%b %-d, %Y %-I:%M %p"))
    except Exception:
        pass
    return sha, sha[:7], date_str, msg

def _zip_update(con):
    """One-click update for a plain-folder (no-git) install: download the latest
    GitHub zip, verify the new app.py compiles, copy only changed files over the
    app folder (never touching data/config/db), record the version, and restart."""
    import urllib.request, zipfile, tempfile, shutil
    sha, short, date_str, msg = _gh_head()
    if sha and get_setting(con, "installed_commit", "") == sha:
        return {"ok": True, "updated": False, "msg": "You're already on the latest version."}
    tmp = tempfile.mkdtemp(prefix="shahs_upd_")
    try:
        zpath = os.path.join(tmp, "src.zip")
        urllib.request.urlretrieve(GH_ZIP, zpath)
        with zipfile.ZipFile(zpath) as z:
            z.extractall(tmp)
        roots = [d for d in os.listdir(tmp)
                 if os.path.isdir(os.path.join(tmp, d)) and d != "__MACOSX"]
        src = os.path.join(tmp, roots[0]) if roots else ""
        if not src or not os.path.isfile(os.path.join(src, "app.py")):
            return {"ok": False, "error": "The downloaded update looked incomplete — nothing was changed."}
        # Safety: the new app.py must compile before we touch the live copy.
        chk = subprocess.run([sys.executable, "-m", "py_compile", os.path.join(src, "app.py")],
                             capture_output=True, text=True)
        if chk.returncode != 0:
            return {"ok": False, "error": "Update was rejected — the new version failed a safety check, "
                    "so your clock keeps running the current version."}
        changed, skipped = [], []
        for root, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d not in _UPD_SKIP_DIRS]
            for fn in files:
                ext = os.path.splitext(fn)[1].lower()
                if fn in _UPD_SKIP_NAMES or ext in _UPD_SKIP_EXT:
                    continue
                sp = os.path.join(root, fn)
                rel = os.path.relpath(sp, src)
                dp = os.path.join(BASE, rel)
                try:
                    new_b = open(sp, "rb").read()
                    if os.path.isfile(dp) and open(dp, "rb").read() == new_b:
                        continue
                    os.makedirs(os.path.dirname(dp) or BASE, exist_ok=True)
                    tmp_dp = dp + ".new"
                    with open(tmp_dp, "wb") as f:
                        f.write(new_b)
                    os.replace(tmp_dp, dp)  # atomic
                    changed.append(rel)
                except Exception:
                    skipped.append(rel)  # likely a script file in use; harmless
        if not changed and not skipped:
            if sha:
                set_setting(con, "installed_commit", sha); con.commit()
            return {"ok": True, "updated": False, "msg": "You're already on the latest version."}
        # Pull any new dependencies before restarting, so the new code can import.
        try:
            subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "-r",
                            os.path.join(BASE, "requirements.txt")], timeout=300)
        except Exception:
            pass
        if sha:
            set_setting(con, "installed_commit", sha)
            set_setting(con, "installed_date", date_str)
            set_setting(con, "installed_msg", msg)
        audit(con, "admin", "update_zip", f"{short} · {len(changed)} files"); con.commit()
        bat_skipped = [s for s in skipped if s.lower().endswith(".bat")]
        note = ""
        if bat_skipped:
            note = " (Launcher scripts changed but were in use — run SERVER-ALWAYSON.bat once to pick those up.)"
        def _restart():
            time.sleep(1.3)
            try:
                os.execv(sys.executable, [sys.executable, os.path.join(BASE, "app.py")])
            except Exception:
                os._exit(0)  # RUN-SERVER loop relaunches with the new code
        threading.Thread(target=_restart, daemon=True).start()
        return {"ok": True, "updated": True, "commit": short,
                "msg": f"Updated {len(changed)} file(s) to {short} — restarting now." + note}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

@app.route("/api/admin/update", methods=["POST"])
def admin_update():
    require_admin()
    con = db()
    if not os.path.isdir(os.path.join(BASE, ".git")):
        try:
            return jsonify(_zip_update(con))
        except Exception as ex:
            return jsonify({"ok": False, "error": f"Update failed: {str(ex)[:160]}"})
    try:
        old = _git(["rev-parse", "HEAD"]).stdout.strip()
        _git(["fetch", "origin", "main"], timeout=120)
        pull = _git(["pull", "--ff-only", "origin", "main"], timeout=120)
        out = (pull.stdout + "\n" + pull.stderr).strip()
        if pull.returncode != 0:
            return jsonify({"ok": False, "error": "Couldn't fetch the update: " + out[-200:]})
        if "Already up to date" in out or "Already up-to-date" in out:
            return jsonify({"ok": True, "updated": False, "msg": "You're already on the latest version."})
        chk = subprocess.run([sys.executable, "-m", "py_compile", os.path.join(BASE, "app.py")],
                             capture_output=True, text=True)
        if chk.returncode != 0:
            _git(["reset", "--hard", old])
            audit(con, "system", "update_rollback", chk.stderr[:160]); con.commit()
            return jsonify({"ok": False, "error": "Update was rolled back — the new version failed a safety check, "
                            "so your clock keeps running the current version."})
        new = _git(["rev-parse", "--short", "HEAD"]).stdout.strip()
        audit(con, "admin", "update", f"{old[:7]} -> {new}"); con.commit()
        def _restart():
            time.sleep(1.3)
            try:
                os.execv(sys.executable, [sys.executable, os.path.join(BASE, "app.py")])
            except Exception:
                os._exit(3)
        threading.Thread(target=_restart, daemon=True).start()
        return jsonify({"ok": True, "updated": True, "commit": new, "msg": "Updated — restarting now."})
    except Exception as ex:
        return jsonify({"ok": False, "error": f"Update failed: {ex}"})

import math

INV_CATS = ["Frozen", "Cooler", "Produce", "Dry", "Paper", "Drinks", "Cleaning", "Specialty"]
INV_VNAME = {"shahs": "Shah's (IMS)", "rd": "Restaurant Depot", "pfg": "PFG", "other": "Other"}

INV_IMS_ORDER = ["S4","B5","Philly4","PhillyC","HW","SN","SSN","SSBCF","KK","SBCF","ShahsFF","SPPF","SHR","SHB","SH6","SHUM","Fish","Chu M","WSP","SHS","SGS","SFAL","SC","SO","L","TO","CU","RO","GP","SB5","SAT","WS","SSWS","PANINI","BBQ","ShahsR","RM","MAYOH4","ChickP","BB","Fry","Oil","K","PCK","PCBC","T","MG4","PK","WATER","SGO","SHAHSP","SHAHSL","F","N","MF","LF","1","1LID","GB46","WP","SWP","LWP","CW","BBB","CBB","FFC","SHFL","SNB","AHALF","ALID","SHAHSPB","SP","KN","Straw","FS","TRP","SLB","STGB","NMB","NSB","SFS","SBLG","BMG","SBXLG","SBC","GS","969","Bleach","SLC","MOPS","SWMC","FLP","WPP","ST","PICKLES","TP","SLG","SBBB","SFALP","TS","LJ","SALTG","CA","CS","SPW","GPS","SRCS","CHBBQ","KBWS","LPS","SFB","SPOP","SFSB","PM"]
INV_RANK = {c: i for i, c in enumerate(INV_IMS_ORDER)}

INV_CATALOG = [
 ("S4","Halal Gyro 4/10","Frozen","4/10 lb cones","shahs","S4","",118,2),
 ("B5","Beef Burgers","Frozen","10 lb box","shahs","B5","",45,5),
 ("Philly4","Halal Beef Steak","Frozen","10 lb box","shahs","Philly4","",52,4),
 ("PhillyC","Halal Chicken Steak","Frozen","10 lb box","shahs","PhillyC","",40,2),
 ("HW","Spicy Chicken Wings","Frozen","20 lb box","shahs","HW","",83,2),
 ("SN","Chicken Nuggets","Frozen","10 lb box","shahs","SN","",30,1),
 ("SSN","Spicy Nuggets","Frozen","10 lb box","shahs","SSN","",30,1),
 ("SSBCF","Spicy Breaded Chicken Fillet","Frozen","10 lb box","shahs","SSBCF","",49,2),
 ("KK","Kofta Kebab","Frozen","80 pc box","shahs","KK","",100,1),
 ("SBCF","Breaded Chicken Fillet","Frozen","10 lb box","shahs","SBCF","",47,2),
 ("ShahsFF","French Fries","Frozen","6/5 lb case","shahs","ShahsFF","",55,4),
 ("SPPF","Potato Pakora Fries","Frozen","24 lb case","shahs","SPPF","",49,5),
 ("SHR","Hero Roll 10in","Frozen","48 pc box","shahs","SHR","",35,3),
 ("SHB","Burger Brioche Buns","Frozen","72 pc box","shahs","SHB","",35,4),
 ("SH6","Hummus 6oz","Frozen","18 pk","shahs","SH6","",50,1),
 ("SHUM","Hummus Tub","Frozen","4/5 lb tubs","shahs","SHUM","",65,2),
 ("Fish","Fish 8-10oz","Frozen","22 lb box","rd","Fish","9165000221",None,2),
 ("ChuM","Marinated Chicken","Cooler","4/5 lb bags","shahs","Chu M","",104,10),
 ("WSP","White Sauce Packets 2oz","Cooler","120 ct","shahs","WSP","",42,1),
 ("SHS","Hot Sauce","Cooler","4/1 gal","shahs","SHS","",68,1),
 ("SGS","Green Sauce","Cooler","4/1 gal","shahs","SGS","",76,1),
 ("SFAL","Falafel Mix","Cooler","6/5 lb","shahs","SFAL","",65,1),
 ("WC","White American Cheese","Cooler","160 ct","rd","","76069501063",43.69,2),
 ("SB5","Baklava 5oz","Cooler","36 ct","shahs","SB5","",96,1),
 ("SAT","Assorted Treats","Cooler","36 pc","shahs","SAT","",108,1),
 ("SO","Spanish Onion","Produce","50 lb","rd","SO","2060042545",32.86,2),
 ("L","Lettuce","Produce","24 ct case","rd","L","2060042638",61.86,2),
 ("TO","Tomato 5x6","Produce","25 lb box","rd","TO","",27.2,2),
 ("CU","Cucumber","Produce","50 lb","rd","CU","2060042503",20.99,2),
 ("RO","Red Onion","Produce","25 lb","rd","RO","2060042658",23.45,2),
 ("CIL","Cilantro","Produce","24 ct","rd","","2060651730",None,1),
 ("GP","Green Pepper","Produce","25 lb","rd","GP","2060042704",24,1),
 ("WS","White Sauce","Dry","4/1 gal","shahs","WS","",50,5),
 ("SSWS","Standcap White Sauce","Dry","12 pk","shahs","SSWS","",49,2),
 ("PANINI","Panini 8in","Dry","10 pk box","shahs","PANINI","",36,1),
 ("BBQ","BBQ Sauce","Dry","4/1 gal","rd","BBQ","73214673618",40,1),
 ("ShahsR","Shah's Rice","Dry","40 lb bag","shahs","ShahsR","",45,5),
 ("RM","Rice Masala","Dry","24 pk","shahs","RM","",48,1),
 ("MAYOH4","Hellman's Mayo","Dry","4/1 gal","rd","MAYOH4","76069500326",39,1),
 ("ChickP","Chickpeas","Dry","6/10 lb cans","rd","ChickP","76069501473",26,2),
 ("BB","Black Beans","Dry","6/10 lb cans","rd","BB","76069501475",23,2),
 ("Fry","Frying Oil","Dry","35 lb","rd","Fry","76069500938",39,4),
 ("Oil","Soybean Oil (rice)","Dry","35 lb","rd","Oil","",None,1),
 ("K","Ketchup Jar","Dry","6 ct","rd","K","76069501848",32,1),
 ("PCK","PC Ketchup","Dry","1000 ct","rd","PCK","76069500288",21,1),
 ("PCBC","PC Blue Cheese","Dry","60 ct","rd","PCBC","76069500989",16,1),
 ("T","Fish Breading","Dry","40 lb","rd","T","71832834001",55,1),
 ("MG4","Master Gravy","Dry","4/1 gal","rd","MG4","2816001371",106,1),
 ("PK","B&G Pickle Chips","Dry","4/1 gal","rd","PK","3150000942",23,1),
 ("WATER","Water 16oz","Dry","40 pk","rd","WATER","7572090450",8,4),
 ("SGO","Sliced Green Olives","Dry","6/10 lb cans","rd","SGO","76069500799",46,1),
 ("SHAHSP","Plates (bowls)","Paper","400 ct","shahs","SHAHSP","",35,3),
 ("SHAHSL","Lids","Paper","500 ct","shahs","SHAHSL","",35,2),
 ("F","Heavy Duty Forks","Paper","1000 ct","rd","F","76069503025",20,2),
 ("N","Napkins","Paper","8000 ct","rd","N","76069501916",27,1),
 ("MF","Medium Foil Roll","Paper","12/1000","rd","MF","",None,1),
 ("LF","Large Foil Roll","Paper","18/500","rd","LF","",None,1),
 ("1","1oz Cups","Paper","2500 ct","rd","1","4159439382",27,1),
 ("1LID","1oz Lids","Paper","2500 ct","rd","1LID","4159408259",18,1),
 ("GB46","Black Garbage Bags 40gal","Paper","case","rd","GB46","2320097",53,1),
 ("WP","Junior Wax Paper","Paper","3000 ct","rd","WP","23024",45,1),
 ("SWP","Shah's Wax Paper","Paper","3000 ct","shahs","SWP","",51,1),
 ("LWP","Large Wax Paper 15x10","Paper","3000 ct","rd","LWP","",None,1),
 ("CW","Plastic Clear Wrap","Paper","24x2000","rd","CW","",None,1),
 ("BBB","Beef Burger Box","Paper","402 ct","shahs","BBB","",89,1),
 ("CBB","Chicken Burger Box","Paper","400 ct","shahs","CBB","",89,1),
 ("FFC","French Fries Cup","Paper","1000 ct","shahs","FFC","",90,1),
 ("SHFL","Halal Flame Labels","Paper","roll","shahs","SHFL","",None,1),
 ("SNB","Nugget Box","Paper","600 pc","shahs","SNB","",88,1),
 ("AHALF","Half Aluminum Pans","Paper","case","rd","AHALF","",None,1),
 ("ALID","Half Aluminum Lids","Paper","case","rd","ALID","",None,1),
 ("SHAHSPB","Paper Bags (Med Black)","Paper","250 ct","shahs","SHAHSPB","",45,1),
 ("SP","Spoons","Paper","1000 ct","rd","SP","76069503023",20,1),
 ("KN","Knives","Paper","1000 ct","rd","KN","",None,1),
 ("Straw","Straws","Paper","300x6","rd","Straw","",None,1),
 ("FS","Pop-Up Foil Sheets","Paper","500 ct","rd","FS","1160080",91,3),
 ("TRP","Thermal Register Roll","Paper","3 1/8in","other","TRP","",None,1),
 ("SLB","DoorDash Labels","Paper","roll","shahs","SLB","",19,1),
 ("STGB","Wings Takeout Box","Paper","600 pc","shahs","STGB","",90,1),
 ("NMB","Medium 1/8 Bags","Paper","case","shahs","NMB","",60,1),
 ("NSB","Small Red 1/10 Bags","Paper","1500 pc","shahs","NSB","",50,1),
 ("SFS","Foil Sheets","Paper","3000 pc","shahs","SFS","",180,1),
 ("SBLG","Black Large Gloves","Paper","10/100","shahs","SBLG","",30,1),
 ("BMG","Black Medium Gloves","Paper","10/100","shahs","BMG","",35,1),
 ("SBXLG","Black XL Gloves","Paper","10/100","shahs","SBXLG","",30,1),
 ("SBC","Briefcase Bags","Paper","360 pc","shahs","SBC","",115,1),
 ("COKE","Coca-Cola 20oz","Drinks","24 pk","other","","",None,1),
 ("DIETCOKE","Diet Coke 20oz","Drinks","24 pk","other","","",None,1),
 ("SPRITE","Sprite 20oz","Drinks","24 pk","other","","",None,1),
 ("FANTA","Fanta Orange 20oz","Drinks","24 pk","other","","",None,0),
 ("WATER20","Bottled Water 20oz","Drinks","24 pk","other","","",None,1),
 ("SNAP_APPLE","Snapple Apple","Drinks","12/16oz case","rd","","7618300328",24,1),
 ("SNAP_KIWI","Snapple Kiwi Strawberry","Drinks","12/16oz case","rd","","7618300310",24,1),
 ("SNAP_LEMON","Snapple Lemon (Sugar Free)","Drinks","12/16oz case","rd","","7618300320",24,1),
 ("SNAP_MANGO","Snapple Mango","Drinks","12/16oz case","rd","","7618300312",24,1),
 ("SNAP_PEACH","Snapple Peach","Drinks","12/16oz case","rd","","7618300311",24,1),
 ("969","969 Grill Cleaner","Cleaning","9 gal","shahs","969","",None,1),
 ("GS","Green Stud Dish Soap","Cleaning","ea","other","GS","",None,1),
 ("Bleach","Bleach","Cleaning","ea","other","Bleach","",None,1),
 ("SLC","Lavender Cleaner","Cleaning","ea","rd","SLC","",None,1),
 ("MOPS","Mop Head","Cleaning","ea","other","MOPS","",None,1),
 ("SWMC","Shah Warma Marinated Chicken","Specialty","ea","shahs","SWMC","",None,0),
 ("FLP","Flat Large Pita 20oz","Specialty","ea","shahs","FLP","",None,0),
 ("WPP","Pocket Pita","Specialty","60/3.5","shahs","WPP","",None,0),
 ("ST","Toum Garlic Spread","Specialty","2-4 lb","shahs","ST","",None,1),
 ("PICKLES","Shawarma Pickles","Specialty","6/4 lb","shahs","PICKLES","",None,0),
 ("TP","Tomato Paste","Specialty","6/5 lb cans","rd","TP","2700038835",66,1),
 ("SLG","Lamb Gyro","Specialty","ea","shahs","SLG","",None,0),
 ("SBBB","Beef Bacon Bites","Specialty","ea","shahs","SBBB","",None,0),
 ("SFALP","Falafel Patties","Specialty","ea","shahs","SFALP","",None,0),
 ("TS","Tartar Sauce","Specialty","4/1 gal","rd","TS","76069521246",50,1),
 ("LJ","Lemon Juice","Specialty","4/1 gal","shahs","LJ","",None,0),
 ("SALTG","Salt","Specialty","4/1 gal","shahs","SALTG","",None,0),
 ("CA","Citric Acid","Specialty","4/1 gal","shahs","CA","",None,0),
 ("CS","Cheese Sauce","Specialty","6/5 lb cans","rd","CS","76069502456",49,1),
 ("SPW","Party Wings","Specialty","ea","shahs","SPW","",None,0),
 ("GPS","Garlic Parmesan Sauce","Specialty","ea","shahs","GPS","",None,0),
 ("SRCS","Sweet Red Chili Wing Sauce","Specialty","4/2 qt","rd","SRCS","1340951639",44,0),
 ("CHBBQ","Chipotle Honey BBQ","Specialty","ea","shahs","CHBBQ","",None,0),
 ("KBWS","Buffalo Wing Sauce","Specialty","2/1 gal","rd","KBWS","1340951648",60,0),
 ("LPS","Lemon Pepper Wing Sauce","Specialty","4/2 qt","rd","LPS","1340951796",53,0),
 ("SFB","Fish Boxes","Specialty","ea","shahs","SFB","",None,0),
 ("SPOP","Popup Foil Sheets","Specialty","ea","shahs","SPOP","",None,0),
 ("SFSB","Falafel Sandwich Box","Specialty","ea","shahs","SFSB","",None,0),
 ("PM","Pomegranate Molasses","Specialty","24/10 oz","shahs","PM","",None,0),
 ("SC","Yellow Cheese 120 slice","Specialty","ea","shahs","SC","",None,0),
]

def _inv_pw_ok(con, pw):
    real = get_setting(con, "inv_password", "1234")
    return bool(pw) and str(pw) == str(real)

def inv_compute(con, counts, overrides=None):
    """counts: {code: on_hand}. Returns (rows_to_order, vendor_totals, est, num_counted)."""
    overrides = overrides or {}
    rows = {r["code"]: r for r in con.execute("SELECT * FROM inv_items").fetchall()}
    out = []
    vtot = {"shahs": 0, "rd": 0, "pfg": 0, "other": 0}
    est = 0.0
    ncount = 0
    for code, oh in (counts or {}).items():
        r = rows.get(code)
        if r is None:
            continue
        try:
            oh = float(oh)
        except (TypeError, ValueError):
            continue
        ncount += 1
        par = r["par"] or 0
        qty = max(0, math.ceil(par - oh))
        if code in overrides:
            try:
                qty = max(0, int(round(float(overrides[code]))))
            except (TypeError, ValueError):
                pass
        if qty <= 0:
            continue
        v = r["vendor"] if r["vendor"] in vtot else "other"
        vtot[v] += 1
        price = r["price"] or 0
        est += price * qty
        out.append({"code": code, "name": r["name"], "cat": r["cat"], "unit": r["unit"],
                    "vendor": v, "ims": r["ims"], "rd": r["rd"], "price": r["price"],
                    "par": par, "on_hand": oh, "order": qty})

    def _key(x):
        if x["vendor"] == "shahs":
            return (0, INV_RANK.get(x["ims"], 999), x["name"])
        return (1, INV_CATS.index(x["cat"]) if x["cat"] in INV_CATS else 99, x["name"])
    out.sort(key=_key)
    return out, vtot, round(est, 2), ncount

def inv_order_text(con, computed, counted_by, comment, ncount):
    if not computed:
        return "Nothing below par — no order needed."
    byv = {}
    for r in computed:
        byv.setdefault(r["vendor"], []).append(r)
    datestr = datetime.now(TZ()).strftime(_win("%a %b %-d, %Y"))
    parts = ["INVENTORY ORDER - " + datestr + (" - counted by " + counted_by if counted_by else "")]
    for v in ("shahs", "rd", "pfg", "other"):
        items = byv.get(v)
        if not items:
            continue
        parts.append("")
        if v == "shahs":
            parts.append("SHAH'S (IMS) - ims.shahshalalfood.com/requisitions/add  (type qty next to each code):")
            for r in items:
                parts.append("  %-10s %s - %s" % (r["ims"] or r["code"], r["name"], _inv_num(r["order"])))
        else:
            parts.append(INV_VNAME[v].upper() + ":")
            est = 0
            for r in items:
                sub = (r["price"] or 0) * r["order"]
                est += sub
                line = "  [ ] " + r["name"] + (" (#%s)" % r["rd"] if r["rd"] else "") + " - " + _inv_num(r["order"]) + " x " + (r["unit"] or "")
                if r["price"]:
                    line += "  ~$%.0f" % sub
                parts.append(line)
            if est > 0:
                parts.append("  Est. $%.0f" % est)
    if comment:
        parts += ["", "Note: " + comment]
    return "\n".join(parts)

def _inv_num(n):
    n = float(n)
    return str(int(n)) if n == int(n) else ("%g" % n)

def inv_order_html(con, computed, counted_by, comment, ncount):
    byv = {}
    for r in computed:
        byv.setdefault(r["vendor"], []).append(r)
    html = ['<p style="font:14px Arial">Counted by <b>%s</b> - <b>%d</b> item(s) to order.</p>'
            % (counted_by or "staff", len(computed))]
    for v in ("shahs", "rd", "pfg", "other"):
        items = byv.get(v)
        if not items:
            continue
        html.append('<h3 style="margin:16px 0 4px;color:#1a1206;font:700 15px Arial">%s</h3>' % INV_VNAME[v])
        if v == "shahs":
            html.append('<div style="color:#888;font:12px Arial;margin-bottom:6px">ims.shahshalalfood.com/requisitions/add - in page order</div>')
        rows = ['<table style="border-collapse:collapse;width:100%">',
                '<tr><th %s>Item</th><th %s>Code/#</th><th %s>Qty</th></tr>' % (TH, TH, THR)]
        est = 0
        for r in items:
            est += (r["price"] or 0) * r["order"]
            cd = r["ims"] if v == "shahs" else ("#" + r["rd"] if r["rd"] else "")
            rows.append('<tr><td %s>%s</td><td %s>%s</td><td %s><b>%s</b></td></tr>'
                        % (TD, r["name"], TD, cd or "", TDR, _inv_num(r["order"])))
        rows.append("</table>")
        if v != "shahs" and est > 0:
            rows.append('<div style="text-align:right;font:600 13px Arial;margin-top:4px">Est. $%.0f</div>' % est)
        html.append("".join(rows))
    if comment:
        html.append('<p style="margin-top:14px;font:14px Arial"><b>Note:</b> %s</p>' % comment)
    return email_wrap(con, "Inventory order", "".join(html))

@app.route("/inventory")
def inventory_page():
    return render_template("inventory.html")

def _hhmm_to_min(s):
    try:
        h, m = str(s).split(":"); return int(h) * 60 + int(m)
    except Exception:
        return None

def _min_to_hhmm12(m):
    m = int(m); h = m // 60; mm = m % 60
    ap = "AM" if h < 12 else "PM"; hh = (h % 12) or 12
    return f"{hh}:{mm:02d} {ap}"

def _week_days(week_key_str):
    y, mo, da = [int(x) for x in week_key_str.split("-")]
    start = date(y, mo, da)
    return [(start + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]

@app.route("/schedule")
def schedule_page():
    if not valid_owner_cookie(db()):
        return redirect("/owner/login")
    return render_template("schedule.html")

@app.route("/finances")
def finances_page():
    if not valid_owner_cookie(db()):
        return redirect("/owner/login")
    return render_template("finances.html", embed=request.args.get("embed"))

@app.route("/api/sched")
def api_sched():
    require_owner()
    con = db()
    wk = request.args.get("week") or this_week_key()
    days = _week_days(wk)
    emps = [{"id": e["id"], "name": e["name"], "rate": e["rate"]}
            for e in con.execute("SELECT id,name,rate FROM employees WHERE active=1 ORDER BY sort_order,name").fetchall()]
    allnames = {r["id"]: r["name"] for r in con.execute("SELECT id,name FROM employees").fetchall()}
    shifts = []
    for r in con.execute("""SELECT id,day,emp_id,area,start_min,end_min,note FROM sched_shifts
                            WHERE day>=? AND day<=? ORDER BY start_min""", (days[0], days[6])).fetchall():
        s = dict(r); s["name"] = allnames.get(s["emp_id"], "—"); shifts.append(s)
    areas = [a.strip() for a in get_setting(con, "sched_areas", "Kitchen,Front").split(",") if a.strip()]
    return jsonify({
        "week": wk, "days": days, "employees": emps, "shifts": shifts, "areas": areas,
        "open": get_setting(con, "sched_open", "10:00"),
        "close": get_setting(con, "sched_close", "23:00"),
        "close_wknd": get_setting(con, "sched_close_wknd", "24:00"),
        "store": get_setting(con, "store_name"),
    })

@app.route("/api/sched/shift", methods=["POST"])
def api_sched_shift():
    require_owner()
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    day = str(d.get("day", "")).strip()
    emp_id = d.get("emp_id")
    area = (str(d.get("area", "Kitchen")).strip() or "Kitchen")
    sm = _hhmm_to_min(d.get("start")); em = _hhmm_to_min(d.get("end"))
    note = str(d.get("note", ""))[:120]
    if not day or not emp_id or sm is None or em is None:
        return jsonify({"ok": False, "error": "Pick a person, area, and times."}), 400
    if em <= sm:
        em += 1440
    if em - sm > 20 * 60:
        return jsonify({"ok": False, "error": "That shift is over 20 hours — check the times."}), 400
    sid = d.get("id")
    if sid:
        con.execute("UPDATE sched_shifts SET day=?,emp_id=?,area=?,start_min=?,end_min=?,note=? WHERE id=?",
                    (day, emp_id, area, sm, em, note, sid))
    else:
        con.execute("""INSERT INTO sched_shifts(day,emp_id,area,start_min,end_min,note,created_at)
                       VALUES(?,?,?,?,?,?,?)""", (day, emp_id, area, sm, em, note, int(time.time())))
    audit(con, "admin", "sched_shift", f"{day} emp{emp_id} {area}")
    con.commit()
    return jsonify({"ok": True})

@app.route("/api/sched/shift/<int:sid>", methods=["DELETE"])
def api_sched_del(sid):
    require_owner()
    con = db()
    con.execute("DELETE FROM sched_shifts WHERE id=?", (sid,))
    audit(con, "admin", "sched_del", str(sid)); con.commit()
    return jsonify({"ok": True})

@app.route("/api/sched/copy", methods=["POST"])
def api_sched_copy():
    """Copy the previous week's shifts onto the target week (replaces it), matched by weekday."""
    require_owner()
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    dest = str(d.get("week", "")).strip() or this_week_key()
    src = shift_add_days(dest, -7)
    src_days = _week_days(src); dest_days = _week_days(dest)
    rows = con.execute("SELECT * FROM sched_shifts WHERE day>=? AND day<=?",
                       (src_days[0], src_days[6])).fetchall()
    con.execute("DELETE FROM sched_shifts WHERE day>=? AND day<=?", (dest_days[0], dest_days[6]))
    n = 0
    for r in rows:
        if r["day"] not in src_days:
            continue
        idx = src_days.index(r["day"])
        con.execute("""INSERT INTO sched_shifts(day,emp_id,area,start_min,end_min,note,created_at)
                       VALUES(?,?,?,?,?,?,?)""",
                    (dest_days[idx], r["emp_id"], r["area"], r["start_min"], r["end_min"], r["note"], int(time.time())))
        n += 1
    audit(con, "admin", "sched_copy", f"{src}->{dest} {n}"); con.commit()
    return jsonify({"ok": True, "copied": n})

@app.route("/api/sched/copyday", methods=["POST"])
def api_sched_copyday():
    """Copy the previous day's shifts onto a day (replaces that day)."""
    require_owner()
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    day = str(d.get("day", "")).strip()
    if not day:
        return jsonify({"ok": False, "error": "No day."}), 400
    prev = (date(*[int(x) for x in day.split("-")]) - timedelta(days=1)).strftime("%Y-%m-%d")
    rows = con.execute("SELECT * FROM sched_shifts WHERE day=? ORDER BY start_min", (prev,)).fetchall()
    con.execute("DELETE FROM sched_shifts WHERE day=?", (day,))
    n = 0
    for r in rows:
        con.execute("""INSERT INTO sched_shifts(day,emp_id,area,start_min,end_min,note,created_at)
                       VALUES(?,?,?,?,?,?,?)""",
                    (day, r["emp_id"], r["area"], r["start_min"], r["end_min"], r["note"], int(time.time())))
        n += 1
    audit(con, "admin", "sched_copyday", f"{prev}->{day} {n}"); con.commit()
    return jsonify({"ok": True, "copied": n})

def _public_base(con):
    """Absolute https base the shop is reachable at from the outside — needed so an
    emailed open-tracking pixel can phone home. Auto-captured whenever the owner
    loads the app over the Tailscale Funnel; falls back to the known funnel URL."""
    base = get_setting(con, "public_url", "").strip()
    if base:
        return base.rstrip("/")
    try:
        host = request.host or ""
        if host.endswith("ts.net"):
            auto = request.host_url.rstrip("/")
            set_setting(con, "public_url", auto); con.commit()
            return auto
    except Exception:
        pass
    return "https://localhost-0.tailef128a.ts.net"

@app.route("/api/sched/email", methods=["POST"])
def api_sched_email():
    """Email each employee (with an address) their shifts + total hours for the week."""
    require_owner()
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    wk = str(d.get("week", "")).strip() or this_week_key()
    days = _week_days(wk)
    d0 = date(*[int(x) for x in days[0].split("-")]); d6 = date(*[int(x) for x in days[6].split("-")])
    rng = f"{d0.strftime(_win('%b %-d'))} – {d6.strftime(_win('%b %-d, %Y'))}"
    emp_filter = d.get("emp_id")
    emps = {e["id"]: dict(e) for e in con.execute("SELECT id,name,email FROM employees").fetchall()}
    by_emp = {}
    for s in con.execute("SELECT * FROM sched_shifts WHERE day>=? AND day<=? ORDER BY day,start_min",
                         (days[0], days[6])).fetchall():
        by_emp.setdefault(s["emp_id"], []).append(s)
    sent = 0; skipped = []
    for eid, slist in by_emp.items():
        if emp_filter and int(eid) != int(emp_filter):
            continue
        e = emps.get(eid)
        if not e:
            continue
        to = (e["email"] or "").strip()
        if not to:
            skipped.append(e["name"]); continue
        rows_html = ""; total = 0.0; tl = []
        for s in slist:
            dd = date(*[int(x) for x in s["day"].split("-")]); dn = dd.strftime(_win("%a %b %-d"))
            st = _min_to_hhmm12(s["start_min"]); en = _min_to_hhmm12(s["end_min"])
            hrs = (s["end_min"] - s["start_min"]) / 60.0; total += hrs
            rows_html += (f'<tr><td style="padding:7px 10px;border-bottom:1px solid #eee">{dn}</td>'
                          f'<td style="padding:7px 10px;border-bottom:1px solid #eee">{s["area"]}</td>'
                          f'<td style="padding:7px 10px;border-bottom:1px solid #eee;white-space:nowrap">{st} – {en}</td>'
                          f'<td style="padding:7px 10px;border-bottom:1px solid #eee;text-align:right">{hrs:.1f}h</td></tr>')
            tl.append(f"{dn}: {s['area']} {st}-{en} ({hrs:.1f}h)")
        inner = (f'<p style="font:14px Arial;color:#333">Hi {e["name"].split()[0]}, here is your schedule for <b>{rng}</b>:</p>'
                 f'<table style="border-collapse:collapse;width:100%;font:13px Arial;color:#222;border:1px solid #e5e7eb">'
                 f'<thead><tr style="background:#1a1206;color:#fff"><th style="padding:8px 10px;text-align:left">Day</th>'
                 f'<th style="padding:8px 10px;text-align:left">Area</th><th style="padding:8px 10px;text-align:left">Time</th>'
                 f'<th style="padding:8px 10px;text-align:right">Hours</th></tr></thead><tbody>{rows_html}</tbody>'
                 f'<tfoot><tr><td colspan="3" style="padding:8px 10px;font-weight:bold">Total</td>'
                 f'<td style="padding:8px 10px;text-align:right;font-weight:bold">{total:.1f}h</td></tr></tfoot></table>'
                 f'<p style="font:12px Arial;color:#888;margin-top:12px">Times may change — check with a manager if anything looks off.</p>')
        text = f"Your schedule for {rng}:\n" + "\n".join(tl) + f"\nTotal: {total:.1f}h"
        # Open-tracking pixel: a 1x1 image the recipient's mail app loads when the
        # email is viewed, which pings /t/o/<token> so we can show "Opened".
        token = secrets.token_urlsafe(16)
        pixel = (f'<img src="{_public_base(con)}/t/o/{token}" width="1" height="1" '
                 f'alt="" style="display:block;width:1px;height:1px;border:0;opacity:0">')
        # One send row per employee per send, so the week shows sent + opened status.
        con.execute("DELETE FROM sched_sends WHERE week=? AND emp_id=?", (wk, eid))
        try:
            _send(con, to, f"Your schedule — {rng}", inner + pixel, text, tag="schedule")
            sent += 1
            con.execute("INSERT INTO sched_sends(week,emp_id,email,token,sent_at,ok) VALUES(?,?,?,?,?,1)",
                        (wk, eid, to, token, int(time.time())))
        except Exception as ex:
            skipped.append(e["name"] + " (send failed)")
            con.execute("INSERT INTO sched_sends(week,emp_id,email,token,sent_at,ok,err) VALUES(?,?,?,?,?,0,?)",
                        (wk, eid, to, token, int(time.time()), str(ex)[:160]))
    audit(con, "admin", "sched_email", f"{wk} sent {sent}"); con.commit()
    return jsonify({"ok": True, "sent": sent, "skipped": skipped})

@app.route("/t/o/<token>")
def sched_open_pixel(token):
    """Open-tracking beacon hit by the recipient's mail client. Records the open and
    returns a 1x1 transparent GIF. Public (no auth) and must never error-page.

    Guards against FALSE opens: mail providers and security scanners fetch images at
    delivery time (not a human), and crawlers/proxies have tell-tale user-agents. We
    always count the raw ping, but only mark 'opened' for a fetch that (a) happens
    well after the send and (b) isn't an obvious bot — so 'opened' means a person."""
    try:
        con = db()
        now = int(time.time())
        ua = (request.headers.get("User-Agent", "") or "")
        row = con.execute("SELECT sent_at, opened_at FROM sched_sends WHERE token=?", (token,)).fetchone()
        if row:
            con.execute("UPDATE sched_sends SET last_open=?, opens=opens+1 WHERE token=?", (now, token))
            prefetch = (now - (row["sent_at"] or 0)) < 90      # scanned/prefetched at delivery
            bot = re.search(r"bot\b|crawler|spider|preview|scan|curl|wget|python|Go-http|"
                            r"facebookexternalhit|Slackbot|Twitterbot|HeadlessChrome|"
                            r"Proofpoint|Barracuda|Mimecast|Symantec|Microsoft Office Existence",
                            ua, re.I)
            if (not row["opened_at"]) and (not prefetch) and (not bot):
                con.execute("UPDATE sched_sends SET opened_at=? WHERE token=?", (now, token))
            con.commit()
    except Exception:
        pass
    gif = (b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\x00\x00\x00!"
           b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;")
    resp = make_response(gif)
    resp.headers["Content-Type"] = "image/gif"
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    return resp

@app.route("/api/sched/sends")
def api_sched_sends():
    """Owner view: for a week, who got the schedule, when, and whether they opened it."""
    require_owner()
    con = db()
    wk = str(request.args.get("week", "")).strip() or this_week_key()
    emps = {e["id"]: e["name"] for e in con.execute("SELECT id,name FROM employees").fetchall()}
    rows = []
    last_sent = 0; ok_count = 0
    for r in con.execute("SELECT * FROM sched_sends WHERE week=? ORDER BY sent_at DESC", (wk,)).fetchall():
        last_sent = max(last_sent, r["sent_at"] or 0)
        if r["ok"]:
            ok_count += 1
        rows.append({"emp_id": r["emp_id"], "name": emps.get(r["emp_id"], "Employee"),
                     "email": r["email"], "sent_at": r["sent_at"], "ok": bool(r["ok"]),
                     "err": r["err"], "opened_at": r["opened_at"], "opens": r["opens"],
                     "last_open": r["last_open"]})
    return jsonify({"week": wk, "last_sent": last_sent, "sent_count": ok_count, "rows": rows})

@app.route("/api/inv/unlock", methods=["POST"])
def inv_unlock():
    con = db()
    pw = str((request.get_json(force=True, silent=True) or {}).get("password", "")).strip()
    if not (is_staff(con) or _inv_pw_ok(con, pw)):
        return jsonify({"ok": False, "error": "Wrong inventory password."}), 403
    items = [dict(r) for r in con.execute(
        "SELECT code,name,cat,unit,vendor,ims,rd,price,par,active FROM inv_items ORDER BY sort_order").fetchall()]
    return jsonify({"ok": True, "items": items, "cats": INV_CATS, "vnames": INV_VNAME,
                    "deadline": get_setting(con, "inv_deadline", "Sunday"),
                    "store": get_setting(con, "store_name")})

@app.route("/api/inv/submit", methods=["POST"])
def inv_submit():
    con = db()
    d = request.get_json(force=True, silent=True) or {}
    if not _inv_pw_ok(con, str(d.get("password", "")).strip()):
        return jsonify({"ok": False, "error": "Wrong inventory password."}), 403
    counted_by = str(d.get("counted_by", "")).strip()
    comment = str(d.get("comment", "")).strip()
    computed, vtot, est, ncount = inv_compute(con, d.get("counts", {}) or {}, d.get("orders", {}) or {})
    now = int(time.time())
    cur = con.execute("INSERT INTO inv_counts(ts,counted_by,comment,totals,est,order_text) VALUES(?,?,?,?,?,?)",
                      (now, counted_by, comment, json.dumps(vtot), est, ""))
    cid = cur.lastrowid
    for r in computed:
        con.execute("INSERT INTO inv_count_lines(count_id,code,on_hand,order_qty) VALUES(?,?,?,?)",
                    (cid, r["code"], r["on_hand"], r["order"]))
    text = inv_order_text(con, computed, counted_by, comment, ncount)
    con.execute("UPDATE inv_counts SET order_text=? WHERE id=?", (text, cid))
    audit(con, counted_by or "staff", "inventory_submit", "count %d: %d to order" % (cid, len(computed)))
    con.commit()
    emailed, emsg = False, ""
    to = get_setting(con, "inv_order_to") or get_setting(con, "report_email") or get_setting(con, "smtp_user")
    if to and computed:
        subject = "Inventory order - " + datetime.now(TZ()).strftime(_win("%a %b %-d"))
        emailed, emsg = _send(con, to, subject, inv_order_html(con, computed, counted_by, comment, ncount),
                              text, "inventory")
    return jsonify({"ok": True, "count_id": cid, "vendor_totals": vtot, "est": est,
                    "items": len(computed), "counted": ncount, "emailed": emailed,
                    "email_msg": emsg, "order_text": text})

@app.route("/api/admin/inv/items", methods=["GET", "POST"])
def admin_inv_items():
    require_admin()
    con = db()
    if request.method == "GET":
        items = [dict(r) for r in con.execute(
            "SELECT code,name,cat,unit,vendor,ims,rd,price,par,active FROM inv_items ORDER BY sort_order").fetchall()]
        return jsonify({"items": items, "vnames": INV_VNAME, "cats": INV_CATS})
    d = request.get_json(force=True, silent=True) or {}
    ups = d.get("updates", []) or []
    for u in ups:
        try:
            par = float(u.get("par", 0) or 0)
        except (TypeError, ValueError):
            par = 0
        ven = u.get("vendor", "other")
        if ven not in INV_VNAME:
            ven = "other"
        con.execute("UPDATE inv_items SET par=?, vendor=?, active=? WHERE code=?",
                    (par, ven, 1 if u.get("active", 1) else 0, u.get("code")))
    audit(con, "admin", "inv_items", "%d items" % len(ups))
    con.commit()
    return jsonify({"ok": True})

@app.route("/api/admin/inv/counts")
def admin_inv_counts():
    require_admin()
    con = db()
    rows = con.execute(
        "SELECT id,ts,counted_by,comment,totals,est FROM inv_counts ORDER BY id DESC LIMIT 60").fetchall()
    out = []
    for r in rows:
        try:
            tot = json.loads(r["totals"] or "{}")
        except Exception:
            tot = {}
        out.append({"id": r["id"], "ts": r["ts"], "counted_by": r["counted_by"],
                    "comment": r["comment"], "totals": tot, "est": r["est"]})
    return jsonify({"counts": out})

@app.route("/api/admin/inv/count/<int:cid>")
def admin_inv_count(cid):
    require_admin()
    con = db()
    r = con.execute("SELECT * FROM inv_counts WHERE id=?", (cid,)).fetchone()
    if not r:
        abort(404)
    lines = [dict(x) for x in con.execute(
        "SELECT code,on_hand,order_qty FROM inv_count_lines WHERE count_id=?", (cid,)).fetchall()]
    return jsonify({"id": r["id"], "ts": r["ts"], "counted_by": r["counted_by"],
                    "comment": r["comment"], "order_text": r["order_text"], "lines": lines})

from email.mime.image import MIMEImage
LOGO_EMAIL = os.path.join(BASE, "static", "logo_email.png")

TH  = 'style="text-align:left;padding:8px 10px;border-bottom:2px solid #333;font:12px Arial;text-transform:uppercase;color:#555"'
THR = 'style="text-align:right;padding:8px 10px;border-bottom:2px solid #333;font:12px Arial;text-transform:uppercase;color:#555"'
TD  = 'style="padding:8px 10px;border-bottom:1px solid #eee;font:14px Arial"'
TDR = 'style="padding:8px 10px;border-bottom:1px solid #eee;font:14px Arial;text-align:right"'

def week_range_label(wk):
    s, e = week_bounds(wk)
    return f'{local_dt(s).strftime(_win("%b %-d"))} – {local_dt(e-1).strftime(_win("%b %-d, %Y"))}'

def email_wrap(con, subtitle, inner):
    """Full HTML email with the logo header."""
    store = get_setting(con, "store_name")
    return (
        '<div style="max-width:680px;margin:0 auto;padding:18px;font-family:Arial,Helvetica,sans-serif">'
        '<table style="border-collapse:collapse"><tr>'
        '<td style="vertical-align:middle;padding-right:12px"><img src="cid:logo" width="44" alt="" style="display:block"></td>'
        f'<td style="vertical-align:middle"><div style="font:700 19px Arial;color:#1a1206">{store}</div>'
        f'<div style="color:#b06d10;font:600 13px Arial;letter-spacing:.04em;text-transform:uppercase">{subtitle}</div></td>'
        '</tr></table>'
        f'<div style="margin-top:16px">{inner}</div>'
        '<div style="color:#999;font:12px Arial;margin-top:18px">Sent automatically by your Groton time clock.</div>'
        '</div>'
    )

def _send_brevo(con, to, subject, inner_html, text, tag="", attachments=None, cc=None):
    """Send over HTTPS (port 443) via Brevo's API — works even when SMTP ports are blocked."""
    import base64 as _b64
    key = get_setting(con, "brevo_api_key")
    sender = get_setting(con, "smtp_user") or get_setting(con, "report_email")
    store = get_setting(con, "store_name") or "Time Clock"
    if not key:
        return False, "No email-service API key set (Manager → Settings → Email)."
    if not sender:
        return False, "No sender email set."
    html = ('<div style="max-width:680px;margin:0 auto;padding:18px;font-family:Arial,Helvetica,sans-serif">'
            f'<div style="font:700 19px Arial;color:#1a1206">{store}</div>'
            f'<div style="color:#b06d10;font:600 13px Arial;letter-spacing:.04em;text-transform:uppercase">{subject}</div>'
            f'<div style="margin-top:16px">{inner_html}</div>'
            '<div style="color:#999;font:12px Arial;margin-top:18px">Sent automatically by your Groton time clock.</div></div>')
    body = {
        "sender": {"email": sender, "name": store},
        "to": [{"email": to}],
        "subject": subject,
        "htmlContent": html,
        "textContent": text or " ",
    }
    if cc:
        body["cc"] = [{"email": e} for e in _cc_list(to, cc)]
    if attachments:
        body["attachment"] = [{"name": fn, "content": _b64.b64encode(data).decode()} for fn, data in attachments]
    payload = json.dumps(body).encode()
    req = urllib.request.Request("https://api.brevo.com/v3/smtp/email", data=payload,
        headers={"api-key": key, "content-type": "application/json", "accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            r.read()
        audit(con, "system", "email_sent", f'{tag} -> {to} (api)'); con.commit()
        return True, f"Sent to {to}"
    except urllib.error.HTTPError as e:
        body = ""
        try: body = e.read().decode()[:180]
        except Exception: pass
        audit(con, "system", "email_error", f'api {e.code}: {body}'); con.commit()
        if e.code in (401, 403):
            return False, "The email service rejected the API key — double-check it was copied fully."
        return False, f"Email service error ({e.code}): {body}"
    except Exception as ex:
        audit(con, "system", "email_error", f'api: {str(ex)[:120]}'); con.commit()
        return False, f"Could not reach the email service: {ex}"

def _send_gmail_api(con, to, subject, inner_html, text, tag="", attachments=None, cc=None):
    """Send as your own Gmail via the Gmail API over HTTPS (port 443) — no Brevo, no SMTP ports."""
    import base64 as _b64
    g = (_creds.get("gmail") if _creds else {}) or {}
    cid = g.get("client_id", ""); csec = g.get("client_secret", ""); rtok = g.get("refresh_token", "")
    sender = g.get("sender") or get_setting(con, "smtp_user") or get_setting(con, "report_email")
    if not (cid and csec and rtok) or str(cid).startswith("REPLACE_"):
        return False, "Gmail API isn't set up yet (data/credentials.json → gmail). See CREDENTIALS_SETUP.md."
    if not sender:
        return False, "No sender email set."
    try:
        tok_data = urllib.parse.urlencode({
            "client_id": cid, "client_secret": csec,
            "refresh_token": rtok, "grant_type": "refresh_token"}).encode()
        treq = urllib.request.Request("https://oauth2.googleapis.com/token", data=tok_data,
            headers={"content-type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(treq, timeout=30) as r:
            access = json.loads(r.read().decode()).get("access_token")
    except urllib.error.HTTPError as e:
        detail = ""
        try: detail = e.read().decode()[:160]
        except Exception: pass
        audit(con, "system", "email_error", f'gmail token {e.code}: {detail}'); con.commit()
        return False, "Google rejected the sign-in — the token may have expired (publish the OAuth app) or been revoked."
    except Exception as ex:
        audit(con, "system", "email_error", f'gmail token: {str(ex)[:120]}'); con.commit()
        return False, f"Could not reach Google: {ex}"
    if not access:
        return False, "Google did not return an access token."
    root = MIMEMultipart("mixed")
    root["Subject"] = subject; root["From"] = sender; root["To"] = to
    if cc:
        root["Cc"] = cc
    related = MIMEMultipart("related")
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(text, "plain")); alt.attach(MIMEText(email_wrap(con, subject, inner_html), "html"))
    related.attach(alt)
    try:
        with open(LOGO_EMAIL, "rb") as f:
            img = MIMEImage(f.read()); img.add_header("Content-ID", "<logo>")
            img.add_header("Content-Disposition", "inline", filename="logo.png"); related.attach(img)
    except Exception:
        pass
    root.attach(related)
    for fn, data in (attachments or []):
        from email.mime.application import MIMEApplication
        ap = MIMEApplication(data, _subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        ap.add_header("Content-Disposition", "attachment", filename=fn); root.attach(ap)
    raw = _b64.urlsafe_b64encode(root.as_bytes()).decode()
    try:
        sreq = urllib.request.Request(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            data=json.dumps({"raw": raw}).encode(),
            headers={"Authorization": "Bearer " + access, "content-type": "application/json"})
        with urllib.request.urlopen(sreq, timeout=45) as r:
            r.read()
        audit(con, "system", "email_sent", f'{tag} -> {to} (gmail api)'); con.commit()
        return True, f"Sent to {to}"
    except urllib.error.HTTPError as e:
        detail = ""
        try: detail = e.read().decode()[:160]
        except Exception: pass
        audit(con, "system", "email_error", f'gmail send {e.code}: {detail}'); con.commit()
        return False, f"Gmail API error ({e.code}): {detail}"
    except Exception as ex:
        audit(con, "system", "email_error", f'gmail send: {str(ex)[:120]}'); con.commit()
        return False, f"Could not reach the Gmail API: {ex}"

def _cc_list(to, cc):
    """Clean CC into a de-duped list: accepts comma/space-separated, drops blanks
    and anything equal to the main recipient."""
    if not cc:
        return []
    parts = re.split(r"[,\s;]+", str(cc).strip())
    seen = []
    tol = (to or "").strip().lower()
    for p in parts:
        p = p.strip()
        if not p or "@" not in p:
            continue
        if p.lower() == tol or p.lower() in [x.lower() for x in seen]:
            continue
        seen.append(p)
    return seen

_capture = threading.local()

def _send(con, to, subject, inner_html, text, tag="", attachments=None, cc=None):
    if not to:
        return False, "No recipient address."
    cc_arr = _cc_list(to, cc)
    cc = ", ".join(cc_arr) if cc_arr else None
    # Capture mode: when a /api/report/render request is composing, grab the fully
    # rendered message instead of sending it, so the laptop can deliver it.
    buf = getattr(_capture, "buffer", None)
    if buf is not None:
        import base64 as _b64
        buf.append({
            "to": to, "cc": cc or "", "subject": subject,
            "html": email_wrap(con, subject, inner_html), "text": text,
            "attachments": [{"filename": fn, "b64": _b64.b64encode(data).decode()}
                            for (fn, data) in (attachments or [])],
        })
        return True, "captured"
    method = get_setting(con, "email_method", "smtp")
    if method == "brevo":
        return _send_brevo(con, to, subject, inner_html, text, tag, attachments=attachments, cc=cc)
    if method == "gmail_api":
        return _send_gmail_api(con, to, subject, inner_html, text, tag, attachments=attachments, cc=cc)
    host = get_setting(con, "smtp_host"); port = int(get_setting(con, "smtp_port") or 587)
    user = get_setting(con, "smtp_user"); pw = get_setting(con, "smtp_pass")
    if not (user and pw):
        return False, "No Gmail address / app password set (Manager → Settings → Email)."
    root = MIMEMultipart("mixed")
    root["Subject"] = subject; root["From"] = user; root["To"] = to
    if cc:
        root["Cc"] = cc
    related = MIMEMultipart("related")
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(text, "plain")); alt.attach(MIMEText(email_wrap(con, subject, inner_html), "html"))
    related.attach(alt)
    try:
        with open(LOGO_EMAIL, "rb") as f:
            img = MIMEImage(f.read()); img.add_header("Content-ID", "<logo>")
            img.add_header("Content-Disposition", "inline", filename="logo.png"); related.attach(img)
    except Exception:
        pass
    root.attach(related)
    for fn, data in (attachments or []):
        from email.mime.application import MIMEApplication
        ap = MIMEApplication(data, _subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        ap.add_header("Content-Disposition", "attachment", filename=fn); root.attach(ap)
    raw = root.as_string()
    order = [port, 465 if port != 465 else 587]
    errors = []
    for p in order:
        try:
            if int(p) == 465:
                ctx = ssl.create_default_context()
                sv = smtplib.SMTP_SSL(host, 465, timeout=45, context=ctx)
            else:
                sv = smtplib.SMTP(host, p, timeout=45)
                sv.ehlo(); sv.starttls(context=ssl.create_default_context()); sv.ehlo()
            try:
                sv.login(user, pw)
                sv.sendmail(user, [to] + _cc_list(to, cc), raw)
            finally:
                try: sv.quit()
                except Exception: pass
            audit(con, "system", "email_sent", f'{tag} -> {to} (port {p})'); con.commit()
            return True, f"Sent to {to}"
        except smtplib.SMTPAuthenticationError:
            audit(con, "system", "email_error", f'{tag}: auth rejected'); con.commit()
            return False, ("Gmail rejected the login. Double-check the App Password (16 letters, no spaces) "
                           "and that it was made on this exact Gmail address.")
        except Exception as ex:
            errors.append(f"port {p}: {str(ex)[:80]}")
            continue
    audit(con, "system", "email_error", f'{tag}: {"; ".join(errors)[:160]}'); con.commit()
    return False, "Could not reach Gmail on this network (tried ports 587 and 465). " + " | ".join(errors)

def team_table_html(con, rows, tot):
    t = ['<table style="border-collapse:collapse;width:100%">']
    t.append(f'<tr><th {TH}>Employee</th><th {THR}>Reg</th><th {THR}>OT</th><th {THR}>Total</th>'
             f'<th {THR}>Rate</th><th {THR}>OT rate</th><th {THR}>Gross pay</th></tr>')
    for r in rows:
        nm = r["name"] + (' <span style="color:#1f9d57">● on now</span>' if r["open_now"] else '')
        t.append(f'<tr><td {TD}>{nm}</td><td {TDR}>{r["reg"]:.2f}</td><td {TDR}>{r["ot"]:.2f}</td>'
                 f'<td {TDR}><b>{r["hrs"]:.2f}</b></td><td {TDR}>${r["rate"]:.2f}</td>'
                 f'<td {TDR}>${r["ot_rate"]:.2f}</td><td {TDR}><b>${r["pay"]:.2f}</b></td></tr>')
    t.append(f'<tr><td style="padding:10px;font:bold 14px Arial;border-top:2px solid #333">TOTAL</td>'
             f'<td {TDR}><b>{tot["reg"]:.2f}</b></td><td {TDR}><b>{tot["ot"]:.2f}</b></td>'
             f'<td {TDR}><b>{tot["hrs"]:.2f}</b></td><td></td><td></td><td {TDR}><b>${tot["pay"]:.2f}</b></td></tr></table>')
    return "".join(t)

def cash_wages_section(con, wk):
    """(html, text_lines) for the 'Cash wages to pay' block at the bottom of the"""
    try:
        check, cash = payroll_week_data(con, wk)
    except Exception:
        return "", []
    cash_rows = [c for c in cash if (c.get("total") or c.get("cash_pay"))]
    ot_rows = [c for c in check if c.get("cash_ot_pay", 0) > 0 and c.get("ot", 0) > 0]
    if not cash_rows and not ot_rows:
        return "", []
    total = round(sum(c.get("cash_pay", 0) for c in cash_rows)
                  + sum(c.get("cash_ot_pay", 0) for c in ot_rows), 2)
    h = ['<h3 style="font:700 16px Arial;margin:26px 0 6px;color:#1a1206">Cash wages to pay</h3>',
         '<div style="font:12px Arial;color:#6b5e49;margin:0 0 8px">Hand these out in cash — not run through Gusto.</div>',
         '<table style="border-collapse:collapse;width:100%">',
         f'<tr><th {TH}>Who</th><th {TH}>For</th><th {THR}>Hours</th><th {THR}>Rate</th><th {THR}>Cash</th></tr>']
    for c in cash_rows:
        h.append(f'<tr><td {TD}>{c["name"]}</td><td {TD}>Wages (cash employee)</td>'
                 f'<td {TDR}>{c["total"]:.2f}</td><td {TDR}>${c["rate"]:.2f}</td>'
                 f'<td {TDR}><b>${c.get("cash_pay",0):.2f}</b></td></tr>')
    for c in ot_rows:
        h.append(f'<tr><td {TD}>{c["name"]}</td><td {TD}>Overtime (paid cash)</td>'
                 f'<td {TDR}>{c["ot"]:.2f}</td><td {TDR}>${c["ot_rate"]:.2f}</td>'
                 f'<td {TDR}><b>${c.get("cash_ot_pay",0):.2f}</b></td></tr>')
    h.append(f'<tr><td colspan="4" style="padding:10px;font:bold 14px Arial;border-top:2px solid #333">'
             f'TOTAL CASH TO HAND OUT</td>'
             f'<td {TDR} style="border-top:2px solid #333"><b>${total:.2f}</b></td></tr></table>')
    t = ["", "CASH WAGES TO PAY (hand out in cash — not through Gusto)",
         f'{"Who":<14}{"For":<22}{"Hours":>7}{"Rate":>8}{"Cash":>11}']
    for c in cash_rows:
        t.append(f'{c["name"][:14]:<14}{"Wages (cash)":<22}{c["total"]:>7.2f}'
                 f'{"$"+format(c["rate"],".2f"):>8}{"$"+format(c.get("cash_pay",0),".2f"):>11}')
    for c in ot_rows:
        t.append(f'{c["name"][:14]:<14}{"Overtime (cash)":<22}{c["ot"]:>7.2f}'
                 f'{"$"+format(c["ot_rate"],".2f"):>8}{"$"+format(c.get("cash_ot_pay",0),".2f"):>11}')
    t.append(f'{"TOTAL CASH":<14}{"":<22}{"":>7}{"":>8}{"$"+format(total,".2f"):>11}')
    return "".join(h), t

def send_weekly_email(con, wk, test=False):
    rows, tot = compute_week(con, wk, rounded=True)
    rng = week_range_label(wk)
    inner = []
    still = [r["name"] for r in rows if r["open_now"]]
    if still:
        inner.append('<div style="background:#fff4e0;border:1px solid #f0c060;padding:8px 12px;border-radius:6px;'
                     f'font:13px Arial;margin-bottom:12px">Still clocked in (not counted): <b>{", ".join(still)}</b> — fix in the app Timesheet if needed.</div>')
    if get_setting(con, "wages_placeholder") == "1":
        inner.append('<div style="background:#fdecea;border:1px solid #e2a19a;padding:8px 12px;border-radius:6px;'
                     'font:13px Arial;margin-bottom:12px">Wage rates are placeholders — set real rates in the app (Manager → Team).</div>')
    inner.append('<h3 style="font:700 16px Arial;margin:4px 0 8px;color:#1a1206">Hours &amp; pay</h3>')
    inner.append(team_table_html(con, rows, tot))
    ot_rows = [r for r in rows if r["ot"] > 0]
    if ot_rows:
        tot_ot_pay = round(sum(r["ot"] * r["ot_rate"] for r in ot_rows), 2)
        ot = ['<h3 style="font:700 16px Arial;margin:26px 0 8px;color:#1a1206">Overtime breakdown</h3>',
              '<table style="border-collapse:collapse;width:100%">',
              f'<tr><th {TH}>Employee</th><th {THR}>OT hours</th><th {THR}>OT rate</th><th {THR}>OT pay</th></tr>']
        for r in ot_rows:
            otpay = round(r["ot"] * r["ot_rate"], 2)
            ot.append(f'<tr><td {TD}>{r["name"]}</td><td {TDR}>{r["ot"]:.2f}</td>'
                      f'<td {TDR}>${r["ot_rate"]:.2f}</td><td {TDR}><b>${otpay:.2f}</b></td></tr>')
        ot.append(f'<tr><td style="padding:10px;font:bold 14px Arial;border-top:2px solid #333">TOTAL OVERTIME</td>'
                  f'<td></td><td></td><td {TDR}><b>${tot_ot_pay:.2f}</b></td></tr></table>')
        inner.append("".join(ot))
    text = [f'{get_setting(con,"store_name")} — hours {rng}', "",
            "HOURS & PAY",
            f'{"Employee":<14}{"Reg":>7}{"OT":>7}{"Total":>8}{"Gross":>11}']
    for r in rows:
        text.append(f'{r["name"][:14]:<14}{r["reg"]:>7.2f}{r["ot"]:>7.2f}{r["hrs"]:>8.2f}{"$"+format(r["pay"],".2f"):>11}')
    text.append(f'{"TOTAL":<14}{tot["reg"]:>7.2f}{tot["ot"]:>7.2f}{tot["hrs"]:>8.2f}{"$"+format(tot["pay"],".2f"):>11}')
    if ot_rows:
        text.append("")
        text.append("OVERTIME BREAKDOWN")
        text.append(f'{"Employee":<14}{"OT hrs":>8}{"OT rate":>9}{"OT pay":>11}')
        for r in ot_rows:
            text.append(f'{r["name"][:14]:<14}{r["ot"]:>8.2f}{"$"+format(r["ot_rate"],".2f"):>9}{"$"+format(round(r["ot"]*r["ot_rate"],2),".2f"):>11}')
        text.append(f'{"TOTAL OT":<14}{"":>8}{"":>9}{"$"+format(tot_ot_pay,".2f"):>11}')
    _cash_html, _cash_text = cash_wages_section(con, wk)
    if _cash_html:
        inner.append(_cash_html)
        text.extend(_cash_text)
    subject = f'{"[TEST] " if test else ""}Weekly hours — {rng}'
    attachments = []
    if get_setting(con, "gusto_sync", "0") == "1":
        try:
            ptypes = {e["id"]: (e["pay_type"] or "check") for e in con.execute("SELECT id,pay_type FROM employees").fetchall()}
            sbuf = io.StringIO(); w = csv.writer(sbuf)
            w.writerow(["week", "employee", "pay_type", "total_hours", "regular_hours_le40", "ot_hours_gt40"])
            for r in rows:
                w.writerow([wk, r["name"], ptypes.get(r["id"], "check"), f'{r["hrs"]:.2f}', f'{r["reg"]:.2f}', f'{r["ot"]:.2f}'])
            attachments.append((f"gusto_hours_{wk}.csv", sbuf.getvalue().encode()))
        except Exception as ex:
            audit(con, "system", "gusto_csv_error", str(ex)[:140]); con.commit()
    if get_setting(con, "attach_payroll", "1") == "1":
        try:
            over_c, over_cash = payroll_overflow(con)
            if over_c or over_cash:
                bits = []
                if over_c: bits.append(f"{over_c} check-pay")
                if over_cash: bits.append(f"{over_cash} cash-pay")
                inner.append('<div style="background:#fdecea;border:1px solid #e2a19a;padding:8px 12px;border-radius:6px;'
                             f'font:13px Arial;margin-bottom:12px">⚠ Your payroll workbook holds 10 employees per pay type. '
                             f'{" and ".join(bits)} employee(s) did not fit and are not in the attached file — '
                             'they are still in the hours table above. Tell me and I\'ll widen the workbook.</div>')
            xlsx = generate_payroll_xlsx(con, wk)
            attachments.append((f"payroll_{wk}.xlsx", xlsx))
            gusto_url = get_setting(con, "gusto_url", "https://app.gusto.com/payrolls")
            gusto_link = (f'<div style="margin-top:6px"><a href="{gusto_url}" '
                          'style="color:#0a7d3c;font-weight:bold;text-decoration:none">▶ Run payroll in Gusto →</a></div>'
                          ) if gusto_url else ""
            inner.insert(0, '<div style="background:#eef7f0;border:1px solid #b7dcc3;padding:8px 12px;border-radius:6px;'
                            'font:13px Arial;margin-bottom:12px">📎 Your payroll workbook for this week is attached — '
                            'open it, enter the tip pools on the Tips tab, and use the Gusto Inputs tab to run payroll.'
                            + gusto_link + '</div>')
        except ImportError:
            audit(con, "system", "payroll_attach_error", "openpyxl missing"); con.commit()
            inner.insert(0, '<div style="background:#fdecea;border:1px solid #e2a19a;padding:8px 12px;border-radius:6px;'
                            'font:13px Arial;margin-bottom:12px">⚠ The payroll workbook could not be attached because the '
                            'spreadsheet library isn\'t installed on the tablet. In Termux run: '
                            '<code>pip install openpyxl</code> — then this attachment will appear next time.</div>')
        except Exception as ex:
            audit(con, "system", "payroll_attach_error", str(ex)[:140]); con.commit()
            inner.insert(0, '<div style="background:#fdecea;border:1px solid #e2a19a;padding:8px 12px;border-radius:6px;'
                            f'font:13px Arial;margin-bottom:12px">⚠ The payroll workbook could not be attached ({str(ex)[:120]}). '
                            'The hours table above is still complete.</div>')
    return _send(con, get_setting(con, "report_email"), subject, "".join(inner), "\n".join(text),
                 tag=("test " if test else "")+"weekly "+wk, attachments=(attachments or None),
                 cc=get_setting(con, "report_cc", ""))

def compute_day(con, d, rounded=False):
    """Per-employee hours for one local calendar date d (a date)."""
    start = int(datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=TZ()).timestamp())
    end = start + 86400
    punches = con.execute("SELECT * FROM punches WHERE clock_in>=? AND clock_in<? ORDER BY clock_in", (start, end)).fetchall()
    by = {}
    for p in punches:
        by.setdefault(p["emp_id"], []).append(p)
    rows = []; total = 0.0
    for eid, plist in by.items():
        e = con.execute("SELECT name FROM employees WHERE id=?", (eid,)).fetchone()
        hrs = sum(hours_of(p, rounded) for p in plist)
        open_now = any(p["clock_out"] is None for p in plist)
        rows.append({"name": e["name"] if e else "?", "hrs": round(hrs, 2),
                     "shifts": len(plist), "open_now": open_now,
                     "first": min(p["clock_in"] for p in plist),
                     "last": max((p["clock_out"] or 0) for p in plist)})
        total += hrs
    rows.sort(key=lambda r: r["name"])
    return rows, round(total, 2)

def send_daily_email(con, day, test=False):
    rows, total = compute_day(con, day, rounded=True)
    label = day.strftime(_win("%A, %b %-d"))
    if rows:
        t = ['<table style="border-collapse:collapse;width:100%">',
             f'<tr><th {TH}>Employee</th><th {THR}>In</th><th {THR}>Out</th><th {THR}>Hours</th></tr>']
        for r in rows:
            out = ('<span style="color:#1f9d57">still in</span>' if r["open_now"]
                   else local_dt(r["last"]).strftime(_win("%-I:%M %p")))
            t.append(f'<tr><td {TD}>{r["name"]}</td><td {TDR}>{local_dt(r["first"]).strftime(_win("%-I:%M %p"))}</td>'
                     f'<td {TDR}>{out}</td><td {TDR}><b>{r["hrs"]:.2f}</b></td></tr>')
        t.append(f'<tr><td style="padding:10px;font:bold 14px Arial;border-top:2px solid #333">TOTAL</td>'
                 f'<td></td><td></td><td {TDR}><b>{total:.2f}</b></td></tr></table>')
        inner = "".join(t)
        txt = [f'Hours for {label}', ""] + [f'{r["name"][:16]:<16}{r["hrs"]:>7.2f}' for r in rows] + [f'{"TOTAL":<16}{total:>7.2f}']
    else:
        inner = '<div style="font:14px Arial;color:#555">No one clocked in on this day.</div>'
        txt = [f'Hours for {label}', "", "No punches recorded."]
    subject = f'{"[TEST] " if test else ""}Daily hours — {label}'
    return _send(con, get_setting(con, "report_email"), subject, inner, "\n".join(txt),
                 tag=("test " if test else "")+"daily "+day.isoformat(),
                 cc=get_setting(con, "report_cc", ""))

def finalize_past_days(con):
    """Lock every day before today so historical sales never drift. The live feed
    posts final=0; this flips completed days to final=1 (and ingest then refuses to
    overwrite them). Safe to run repeatedly."""
    today = _today_key()
    con.execute("UPDATE sales_live SET final=1 WHERE day < ? AND final=0", (today,))
    con.commit()

def _sales_day_rows(con, day):
    """Per-channel sales for one day (day = 'YYYY-MM-DD'), in SALES_SOURCES order."""
    got = {r["source"]: r for r in con.execute(
        "SELECT source,gross,net,orders,final FROM sales_live WHERE day=?", (day,)).fetchall()}
    out = []
    tg = tn = to = 0.0
    for s, label in SALES_SOURCES.items():
        r = got.get(s)
        g = (r["gross"] if r else 0.0) or 0.0
        n = (r["net"] if r else 0.0) or 0.0
        o = (r["orders"] if r else 0) or 0
        out.append({"source": s, "label": label, "gross": g, "net": n, "orders": o,
                    "has": r is not None, "final": bool(r["final"]) if r else False})
        tg += g; tn += n; to += o
    return out, {"gross": tg, "net": tn, "orders": int(to)}

def _sales_totals(con, day):
    r = con.execute("SELECT COALESCE(SUM(net),0) net, COALESCE(SUM(gross),0) gross, "
                    "COALESCE(SUM(orders),0) orders FROM sales_live WHERE day=?", (day,)).fetchone()
    return {"net": r["net"] or 0.0, "gross": r["gross"] or 0.0, "orders": int(r["orders"] or 0)}

def _sales_range_net(con, d1, d2):
    r = con.execute("SELECT COALESCE(SUM(net),0) net FROM sales_live WHERE day>=? AND day<=?",
                    (d1, d2)).fetchone()
    return r["net"] or 0.0

def _pct(cur, base):
    if not base:
        return None
    return (cur - base) / base * 100.0

def _cmp_cell(cur, base, caption):
    """Small comparison block: arrow, % change, caption."""
    p = _pct(cur, base)
    if p is None:
        body = '<div style="font:700 15px Arial;color:#9a8f80">—</div>'
    else:
        up = p >= 0
        col = "#1a7f37" if up else "#c0392b"
        arrow = "&#9650;" if up else "&#9660;"
        body = (f'<div style="font:700 15px Arial;color:{col}">{arrow} {abs(p):.0f}%</div>'
                f'<div style="font:12px Arial;color:#8a8072">vs ${base:,.0f}</div>')
    return (f'<td style="padding:10px 12px;border:1px solid #eee;border-radius:10px;vertical-align:top">'
            f'<div style="font:11px Arial;text-transform:uppercase;letter-spacing:.04em;color:#8a8072;margin-bottom:3px">{caption}</div>'
            f'{body}</td>')

def send_daily_sales_email(con, day, test=False):
    """Professional daily sales report for one day (date object), sent from the tablet."""
    dk = day.isoformat()
    rows, tot = _sales_day_rows(con, dk)
    label = day.strftime(_win("%A, %B %-d, %Y"))
    any_data = any(r["has"] for r in rows)

    net = tot["net"]; gross = tot["gross"]; orders = tot["orders"]
    aov = (gross / orders) if orders else 0.0

    # Comparisons
    import calendar as _cal
    prev_wk = (day - timedelta(days=7))
    lw = _sales_totals(con, prev_wk.isoformat())              # same weekday last week
    # week-to-date (Monday..day) vs previous week same span
    mon = day - timedelta(days=(day.weekday()))
    wtd = _sales_range_net(con, mon.isoformat(), dk)
    pmon = mon - timedelta(days=7)
    pwtd = _sales_range_net(con, pmon.isoformat(), (day - timedelta(days=7)).isoformat())
    # month-to-date vs last month same span
    m1 = day.replace(day=1)
    mtd = _sales_range_net(con, m1.isoformat(), dk)
    lm1 = (m1 - timedelta(days=1)).replace(day=1)
    lm_last = _cal.monthrange(lm1.year, lm1.month)[1]
    lm_same = lm1.replace(day=min(day.day, lm_last))
    lmtd = _sales_range_net(con, lm1.isoformat(), lm_same.isoformat())

    COLORS = {"pos": "#d98e2b", "doordash": "#e24536", "ubereats": "#2fa968", "grubhub": "#e8622a"}

    if any_data:
        # Headline band
        head = (
            '<table width="100%" style="border-collapse:collapse;background:#14110e;border-radius:14px">'
            '<tr><td style="padding:22px 24px">'
            f'<div style="font:12px Arial;text-transform:uppercase;letter-spacing:.08em;color:#d6a456">Net sales</div>'
            f'<div style="font:800 40px Arial;color:#ffffff;line-height:1.1;margin:2px 0">${net:,.2f}</div>'
            f'<div style="font:13px Arial;color:#b7ad9c">${gross:,.2f} gross &middot; {orders} orders &middot; ${aov:,.2f} avg order</div>'
            '</td></tr></table>')

        # Comparison row
        cmp_row = ('<table width="100%" style="border-collapse:separate;border-spacing:8px 0;margin:14px 0"><tr>'
                   + _cmp_cell(net, lw["net"], f'vs last {day.strftime("%A")}')
                   + _cmp_cell(wtd, pwtd, "week to date")
                   + _cmp_cell(mtd, lmtd, "month to date")
                   + '</tr></table>')

        # Channel table with mix bar
        trows = []
        for r in rows:
            col = COLORS.get(r["source"], "#999")
            if not r["has"]:
                trows.append(f'<tr><td {TD}><span style="color:{col}">&#9632;</span> {r["label"]}</td>'
                             f'<td {TDR} colspan="4"><span style="color:#b9b0a2">no data</span></td></tr>')
                continue
            share = (r["net"] / net * 100.0) if net else 0.0
            caov = (r["gross"] / r["orders"]) if r["orders"] else 0.0
            bar = (f'<div style="background:#eee;border-radius:6px;height:7px;width:90px;overflow:hidden">'
                   f'<div style="background:{col};height:7px;width:{max(2,min(100,share)):.0f}%"></div></div>')
            trows.append(
                f'<tr><td {TD}><span style="color:{col}">&#9632;</span> <b>{r["label"]}</b></td>'
                f'<td {TDR}>{r["orders"] or "—"}</td>'
                f'<td {TDR}>${r["gross"]:,.2f}</td>'
                f'<td {TDR}><b>${r["net"]:,.2f}</b></td>'
                f'<td style="padding:8px 10px;border-bottom:1px solid #eee">{bar}'
                f'<div style="font:11px Arial;color:#8a8072">{share:.0f}% &middot; ${caov:,.0f}/order</div></td></tr>')
        table = ('<table style="border-collapse:collapse;width:100%">'
                 f'<tr><th {TH}>Channel</th><th {THR}>Orders</th><th {THR}>Gross</th><th {THR}>Net</th>'
                 f'<th {TH} style="text-align:left">Mix</th></tr>'
                 + "".join(trows)
                 + f'<tr><td style="padding:11px 10px;font:bold 14px Arial;border-top:2px solid #333">TOTAL</td>'
                   f'<td {TDR} style="border-top:2px solid #333"><b>{orders or "—"}</b></td>'
                   f'<td {TDR} style="border-top:2px solid #333"><b>${gross:,.2f}</b></td>'
                   f'<td {TDR} style="border-top:2px solid #333"><b>${net:,.2f}</b></td>'
                   f'<td style="border-top:2px solid #333"></td></tr></table>')

        inner = (head + cmp_row
                 + '<div style="font:700 13px Arial;color:#333;margin:6px 0 8px;text-transform:uppercase;letter-spacing:.03em">By channel</div>'
                 + table
                 + '<div style="color:#8a8072;font:12px Arial;margin-top:14px;line-height:1.5">'
                   'Gross = customer sales before platform fees &middot; Net = your payout after fees. '
                   'Each channel reports its own daily total; today locks to final once the day closes.</div>')
        txt = ([f'Sales report — {label}', "",
                f'Net ${net:,.2f} | Gross ${gross:,.2f} | {orders} orders | ${aov:,.2f} avg',
                f'vs last {day.strftime("%A")}: ${lw["net"]:,.2f}',
                f'Week to date ${wtd:,.2f} (last week ${pwtd:,.2f})',
                f'Month to date ${mtd:,.2f} (last month ${lmtd:,.2f})', "", "By channel:"]
               + [f'  {r["label"][:12]:<12} net ${r["net"]:>9,.2f}  gross ${r["gross"]:>9,.2f}  {r["orders"]} ord'
                  for r in rows if r["has"]])
    else:
        inner = '<div style="font:14px Arial;color:#555">No sales recorded for this day.</div>'
        txt = [f'Sales report — {label}', "", "No sales recorded."]

    arrow = ""
    p = _pct(net, lw["net"])
    if p is not None:
        arrow = f' ({"+" if p >= 0 else ""}{p:.0f}% vs last wk)'
    subject = f'{"[TEST] " if test else ""}Sales {day.strftime(_win("%a %b %-d"))} — ${net:,.0f} net{arrow}'
    # 14-day trend sparkline (email-safe CSS bars)
    trend = _sales_trend_bars(con, day, 14)
    if any_data:
        inner = inner.replace('<div style="font:700 13px Arial;color:#333;margin:6px 0 8px;text-transform:uppercase',
            trend + '<div style="font:700 13px Arial;color:#333;margin:6px 0 8px;text-transform:uppercase', 1)

    to = get_setting(con, "report_email")
    cc = get_setting(con, "sales_report_cc") or None
    return _send(con, to, subject, inner, "\n".join(txt), cc=cc,
                 tag=("test " if test else "") + "daily-sales " + dk)

def _sales_trend_bars(con, day, n=14):
    """A compact vertical-bar trend of the last n days of net sales (email-safe:
    uses a table of fixed-height cells). `day` is the most recent day shown."""
    vals = []
    for k in range(n - 1, -1, -1):
        d = day - timedelta(days=k)
        t = _sales_totals(con, d.isoformat())
        vals.append((d, t["net"]))
    mx = max([v for _, v in vals] + [1])
    cells = []
    for d, v in vals:
        h = max(3, int(round(v / mx * 58))) if v else 3
        is_today = (d == day)
        col = "#d98e2b" if is_today else "#e7d2ad"
        lbl = d.strftime(_win("%-d"))
        dim = "#14110e" if is_today else "#b9ad99"
        cells.append(
            f'<td style="vertical-align:bottom;padding:0 2px;text-align:center">'
            f'<div style="height:62px;display:flex;align-items:flex-end;justify-content:center">'
            f'<div style="width:14px;height:{h}px;background:{col};border-radius:3px 3px 0 0"></div></div>'
            f'<div style="font:9px Arial;color:{dim};margin-top:3px">{lbl}</div></td>')
    return ('<div style="font:700 13px Arial;color:#333;margin:14px 0 6px;text-transform:uppercase;letter-spacing:.03em">Last 14 days</div>'
            '<table style="border-collapse:collapse;width:100%"><tr>' + "".join(cells) + '</tr></table>')

def _weekly_sales_data(con, monday):
    """Aggregate a Mon–Sun week starting at `monday` (a date)."""
    days = [monday + timedelta(days=i) for i in range(7)]
    per_day = []
    ch_tot = {s: {"net": 0.0, "gross": 0.0, "orders": 0} for s in SALES_SOURCES}
    tn = tg = 0.0; to = 0
    for d in days:
        rows, t = _sales_day_rows(con, d.isoformat())
        for r in rows:
            if r["has"]:
                ch_tot[r["source"]]["net"] += r["net"]
                ch_tot[r["source"]]["gross"] += r["gross"]
                ch_tot[r["source"]]["orders"] += r["orders"]
        per_day.append({"date": d, "net": t["net"], "gross": t["gross"], "orders": t["orders"]})
        tn += t["net"]; tg += t["gross"]; to += t["orders"]
    return {"days": per_day, "channels": ch_tot,
            "net": tn, "gross": tg, "orders": to}

def send_weekly_sales_email(con, monday, test=False):
    """Monday-morning weekly sales recap for the week Mon..Sun starting `monday`."""
    COLORS = {"pos": "#d98e2b", "doordash": "#e24536", "ubereats": "#2fa968", "grubhub": "#e8622a"}
    cur = _weekly_sales_data(con, monday)
    prev = _weekly_sales_data(con, monday - timedelta(days=7))
    rng = f'{monday.strftime(_win("%b %-d"))} – {(monday + timedelta(days=6)).strftime(_win("%b %-d, %Y"))}'
    net = cur["net"]; gross = cur["gross"]; orders = cur["orders"]
    aov = (gross / orders) if orders else 0.0
    active = [d for d in cur["days"] if d["net"] > 0]
    avg_day = (net / len(active)) if active else 0.0

    # 4-week trend (this week + 3 prior)
    wk_trend = []
    for k in range(3, -1, -1):
        wd = _weekly_sales_data(con, monday - timedelta(days=7 * k))
        wk_trend.append((monday - timedelta(days=7 * k), wd["net"]))

    if net <= 0 and prev["net"] <= 0:
        inner = '<div style="font:14px Arial;color:#555">No sales recorded for this week.</div>'
        txt = [f'Weekly sales — {rng}', "", "No sales recorded."]
        subject = f'{"[TEST] " if test else ""}Weekly sales — {rng}'
        return _send(con, get_setting(con, "report_email"), subject, inner, "\n".join(txt),
                     cc=get_setting(con, "sales_report_cc") or None,
                     tag=("test " if test else "") + "weekly-sales " + monday.isoformat())

    # Headline
    pch = _pct(net, prev["net"])
    head = (
        '<table width="100%" style="border-collapse:collapse;background:#14110e;border-radius:14px">'
        '<tr><td style="padding:22px 24px">'
        f'<div style="font:12px Arial;text-transform:uppercase;letter-spacing:.08em;color:#d6a456">Net sales &middot; {rng}</div>'
        f'<div style="font:800 40px Arial;color:#ffffff;line-height:1.1;margin:2px 0">${net:,.2f}</div>'
        f'<div style="font:13px Arial;color:#b7ad9c">${gross:,.2f} gross &middot; {orders} orders &middot; ${aov:,.2f} avg order &middot; ${avg_day:,.0f}/day</div>'
        '</td></tr></table>')

    cmp_row = ('<table width="100%" style="border-collapse:separate;border-spacing:8px 0;margin:14px 0"><tr>'
               + _cmp_cell(net, prev["net"], "vs last week")
               + _cmp_cell(gross, prev["gross"], "gross vs last wk")
               + _cmp_cell(orders, prev["orders"], "orders vs last wk")
               + '</tr></table>')

    # Day-by-day bars (horizontal, email-safe)
    mxd = max([d["net"] for d in cur["days"]] + [1])
    best = max(cur["days"], key=lambda d: d["net"])
    drows = []
    for d in cur["days"]:
        w = max(1, int(round(d["net"] / mxd * 100)))
        star = ' &#9733;' if (d["net"] == best["net"] and d["net"] > 0) else ''
        drows.append(
            f'<tr><td style="padding:5px 8px;font:13px Arial;color:#333;white-space:nowrap">{d["date"].strftime(_win("%a %-d"))}{star}</td>'
            f'<td style="padding:5px 8px;width:100%"><div style="background:#eee;border-radius:5px;height:16px">'
            f'<div style="background:#d98e2b;height:16px;border-radius:5px;width:{w}%"></div></div></td>'
            f'<td style="padding:5px 8px;font:13px Arial;color:#14110e;text-align:right;white-space:nowrap"><b>${d["net"]:,.0f}</b></td>'
            f'<td style="padding:5px 8px;font:12px Arial;color:#8a8072;text-align:right;white-space:nowrap">{d["orders"] or "—"} ord</td></tr>')
    day_table = ('<div style="font:700 13px Arial;color:#333;margin:6px 0 6px;text-transform:uppercase;letter-spacing:.03em">Day by day</div>'
                 '<table style="border-collapse:collapse;width:100%">' + "".join(drows) + '</table>')

    # Channel mix
    crows = []
    for s in SALES_SOURCES:
        c = cur["channels"][s]; pc = prev["channels"][s]
        if c["net"] <= 0 and pc["net"] <= 0:
            continue
        col = COLORS.get(s, "#999")
        share = (c["net"] / net * 100.0) if net else 0.0
        caov = (c["gross"] / c["orders"]) if c["orders"] else 0.0
        p = _pct(c["net"], pc["net"])
        delta = (f'<span style="color:{"#1a7f37" if p>=0 else "#c0392b"}">{"&#9650;" if p>=0 else "&#9660;"} {abs(p):.0f}%</span>') if p is not None else '<span style="color:#9a8f80">—</span>'
        bar = (f'<div style="background:#eee;border-radius:6px;height:7px;width:120px;overflow:hidden">'
               f'<div style="background:{col};height:7px;width:{max(2,min(100,share)):.0f}%"></div></div>')
        crows.append(
            f'<tr><td {TD}><span style="color:{col}">&#9632;</span> <b>{SALES_SOURCES[s]}</b></td>'
            f'<td {TDR}>{c["orders"] or "—"}</td>'
            f'<td {TDR}>${c["gross"]:,.0f}</td>'
            f'<td {TDR}><b>${c["net"]:,.0f}</b></td>'
            f'<td {TDR}>{delta}</td>'
            f'<td style="padding:8px 10px;border-bottom:1px solid #eee">{bar}'
            f'<div style="font:11px Arial;color:#8a8072">{share:.0f}% &middot; ${caov:,.0f}/order</div></td></tr>')
    ch_table = ('<div style="font:700 13px Arial;color:#333;margin:18px 0 8px;text-transform:uppercase;letter-spacing:.03em">By channel</div>'
                '<table style="border-collapse:collapse;width:100%">'
                f'<tr><th {TH}>Channel</th><th {THR}>Orders</th><th {THR}>Gross</th><th {THR}>Net</th><th {THR}>WoW</th><th {TH} style="text-align:left">Mix</th></tr>'
                + "".join(crows)
                + f'<tr><td style="padding:11px 10px;font:bold 14px Arial;border-top:2px solid #333">TOTAL</td>'
                  f'<td {TDR} style="border-top:2px solid #333"><b>{orders}</b></td>'
                  f'<td {TDR} style="border-top:2px solid #333"><b>${gross:,.0f}</b></td>'
                  f'<td {TDR} style="border-top:2px solid #333"><b>${net:,.0f}</b></td>'
                  f'<td style="border-top:2px solid #333"></td><td style="border-top:2px solid #333"></td></tr></table>')

    # 4-week trend bars
    mxw = max([v for _, v in wk_trend] + [1])
    wcells = []
    for wkd, v in wk_trend:
        h = max(3, int(round(v / mxw * 58))) if v else 3
        is_cur = (wkd == monday)
        col = "#d98e2b" if is_cur else "#e7d2ad"
        wcells.append(
            f'<td style="vertical-align:bottom;padding:0 6px;text-align:center">'
            f'<div style="height:62px;display:flex;align-items:flex-end;justify-content:center">'
            f'<div style="width:40px;height:{h}px;background:{col};border-radius:4px 4px 0 0"></div></div>'
            f'<div style="font:11px Arial;color:{"#14110e" if is_cur else "#b9ad99"};margin-top:4px">{wkd.strftime(_win("%b %-d"))}</div>'
            f'<div style="font:11px Arial;color:#8a8072">${v:,.0f}</div></td>')
    wk_bars = ('<div style="font:700 13px Arial;color:#333;margin:18px 0 6px;text-transform:uppercase;letter-spacing:.03em">4-week trend</div>'
               '<table style="border-collapse:collapse"><tr>' + "".join(wcells) + '</tr></table>')

    insight = (f'<div style="background:#faf6ee;border:1px solid #e9dcc2;border-radius:10px;padding:12px 14px;margin:16px 0;font:13px Arial;color:#5c4a2e;line-height:1.5">'
               f'Best day was <b>{best["date"].strftime("%A")}</b> at <b>${best["net"]:,.0f}</b>. '
               f'You averaged <b>${avg_day:,.0f}</b> across {len(active)} active day(s)'
               + (f', <b>{abs(pch):.0f}% {"up" if pch>=0 else "down"}</b> from last week.' if pch is not None else '.')
               + '</div>')

    inner = (head + cmp_row + wk_bars + day_table + insight + ch_table
             + '<div style="color:#8a8072;font:12px Arial;margin-top:14px;line-height:1.5">'
               'Gross = customer sales before platform fees &middot; Net = your payout after fees. '
               'Weekly recap covers Monday through Sunday.</div>')

    txt = [f'Weekly sales — {rng}', "",
           f'Net ${net:,.2f} | Gross ${gross:,.2f} | {orders} orders | ${aov:,.2f} avg | ${avg_day:,.0f}/day',
           (f'vs last week: ${prev["net"]:,.2f} ({"+" if (pch or 0)>=0 else ""}{pch:.0f}%)' if pch is not None else f'vs last week: ${prev["net"]:,.2f}'),
           "", "By day:"]
    txt += [f'  {d["date"].strftime(_win("%a %b %-d"))}: ${d["net"]:,.2f} ({d["orders"]} ord)' for d in cur["days"]]
    txt += ["", "By channel:"]
    txt += [f'  {SALES_SOURCES[s]:<12} net ${cur["channels"][s]["net"]:>9,.2f}  {cur["channels"][s]["orders"]} ord'
            for s in SALES_SOURCES if cur["channels"][s]["net"] > 0]

    arrow = f' ({"+" if (pch or 0)>=0 else ""}{pch:.0f}% WoW)' if pch is not None else ''
    subject = f'{"[TEST] " if test else ""}Weekly sales {rng} — ${net:,.0f} net{arrow}'
    return _send(con, get_setting(con, "report_email"), subject, inner, "\n".join(txt),
                 cc=get_setting(con, "sales_report_cc") or None,
                 tag=("test " if test else "") + "weekly-sales " + monday.isoformat())

def send_employee_weekly(con, wk, test=False, only_to=None):
    rows, _ = compute_week(con, wk, rounded=True)
    rng = week_range_label(wk)
    by_id = {r["id"]: r for r in rows}
    emps = con.execute("SELECT * FROM employees WHERE active=1 AND email<>'' ORDER BY sort_order,name").fetchall()
    sent = 0; errors = []
    for e in emps:
        r = by_id.get(e["id"])
        reg = r["reg"] if r else 0.0; ot = r["ot"] if r else 0.0
        hrs = r["hrs"] if r else 0.0; pay = r["pay"] if r else 0.0
        rate = e["rate"] or 0.0; otr = e["ot_rate"] if e["ot_rate"] is not None else rate
        inner = (
            f'<div style="font:15px Arial;color:#333">Hi {e["name"].split(" ")[0]}, here are your hours for <b>{rng}</b>.</div>'
            '<table style="border-collapse:collapse;margin-top:14px">'
            f'<tr><td {TD}>Regular hours</td><td {TDR}><b>{reg:.2f}</b></td></tr>'
            f'<tr><td {TD}>Overtime hours</td><td {TDR}><b>{ot:.2f}</b></td></tr>'
            f'<tr><td {TD}>Total hours</td><td {TDR}><b>{hrs:.2f}</b></td></tr>'
            f'<tr><td {TD}>Rate</td><td {TDR}>${rate:.2f}/hr{(" · OT $"+format(otr,".2f")) if ot>0 else ""}</td></tr>'
            f'<tr><td {TD}><b>Gross pay</b></td><td {TDR}><b>${pay:.2f}</b></td></tr>'
            '</table>'
            '<div style="color:#888;font:12px Arial;margin-top:14px">Questions about your hours? Talk to your manager.</div>'
        )
        txt = (f'Hi {e["name"].split(" ")[0]}, your hours for {rng}:\n'
               f'Regular {reg:.2f} | Overtime {ot:.2f} | Total {hrs:.2f}\nGross pay ${pay:.2f}')
        to = only_to or e["email"]
        ok, msg = _send(con, to, f'{"[TEST] " if test else ""}Your hours — {rng}', inner, txt,
                        tag=("test " if test else "")+"emp-weekly "+e["name"])
        if ok: sent += 1
        else: errors.append(f'{e["name"]}: {msg}')
        if only_to: break
    if not emps:
        return False, "No active employees have an email address set (Manager → Team)."
    if errors:
        return sent > 0, f"Sent {sent}; issues: " + "; ".join(errors[:3])
    return True, f"Sent to {sent} employee(s)."

def make_backup():
    stamp = datetime.now(TZ()).strftime("%Y%m%d_%H%M%S")
    dst = os.path.join(BACKUP, f"timeclock_{stamp}.db")
    try:
        src = sqlite3.connect(DB); dst_con = sqlite3.connect(dst)
        src.backup(dst_con); dst_con.close(); src.close()
    except Exception:
        shutil.copy2(DB, dst)
    backups = sorted(os.listdir(BACKUP))
    for old in backups[:-30]:
        try: os.remove(os.path.join(BACKUP, old))
        except Exception: pass
    return dst

def auto_clockout(con):
    """Close punches left open too long, so one forgotten punch can't bill 24h."""
    max_h = float(get_setting(con, "auto_clockout_hours") or 14)
    now = int(time.time())
    open_p = con.execute("SELECT * FROM punches WHERE clock_out IS NULL").fetchall()
    n = 0
    for p in open_p:
        if (now - p["clock_in"]) / 3600.0 > max_h:
            close = p["clock_in"] + int(max_h * 3600)
            con.execute("UPDATE punches SET clock_out=?,auto_closed=1,note=? WHERE id=?",
                        (close, "auto-closed: forgotten punch — review", p["id"]))
            emp = con.execute("SELECT name FROM employees WHERE id=?", (p["emp_id"],)).fetchone()
            audit(con, "system", "auto_clockout", f'{emp["name"] if emp else p["emp_id"]} punch {p["id"]}')
            n += 1
    if n: con.commit()
    return n

def prune_photos(con):
    """Delete punch photos older than photo_keep_days to protect tablet storage."""
    days = int(get_setting(con, "photo_keep_days") or 60)
    cutoff = time.time() - days * 86400
    removed = 0
    for fn in os.listdir(PHOTOS):
        fp = os.path.join(PHOTOS, fn)
        try:
            if os.path.isfile(fp) and os.path.getmtime(fp) < cutoff:
                os.remove(fp); removed += 1
        except Exception:
            pass
    return removed

def _due(now_min, sched_min, window=180):
    """True inside a catch-up window starting at the scheduled time (handles a late wake)."""
    return sched_min <= now_min < sched_min + window

def _daily_reached(now_min, sched_min):
    """True any time at/after the scheduled minute today — so a daily report still
    goes out even if the tablet only woke up hours later. The per-day 'already sent'
    guard prevents duplicates."""
    return now_min >= sched_min

def log_report(con, name, target, ok, msg):
    """Record every send attempt so the owner can see what went out and why a
    failure happened. Trimmed to the last 200 rows."""
    try:
        con.execute("INSERT INTO report_log(name,target,ok,msg,at) VALUES(?,?,?,?,?)",
                    (name, target or "", 1 if ok else 0, (msg or "")[:200], int(time.time())))
        con.execute("DELETE FROM report_log WHERE id NOT IN (SELECT id FROM report_log ORDER BY id DESC LIMIT 200)")
        con.commit()
    except Exception:
        pass

def report_sent_ok(con, name, target):
    r = con.execute("SELECT 1 FROM report_log WHERE name=? AND target=? AND ok=1 LIMIT 1",
                    (name, target)).fetchone()
    return r is not None

def _daily_catchup_days(con, name, marker_key, reached, now_date, back=3):
    """Days (oldest first, max `back`) whose daily report still needs sending.
    Uses the saved marker as a floor so it never re-sends old days or floods on
    first run; `reached` says today's scheduled time has passed."""
    last = get_setting(con, marker_key, "")
    yday = now_date - timedelta(days=1)
    try:
        floor = datetime.strptime(last, "%Y-%m-%d").date() if last else yday
    except Exception:
        floor = yday
    start = max(floor + timedelta(days=1) if last else yday, yday - timedelta(days=back - 1))
    out = []
    d = start
    while d <= yday:
        # yesterday only counts once today's send time has passed
        if d == yday and not reached:
            break
        if not report_sent_ok(con, name, d.isoformat()):
            out.append(d)
        d += timedelta(days=1)
    return out

def _weekly_reached(now, sched_day, sched_min):
    """True from the scheduled time on the scheduled weekday, and on every later day
    of that week — so a weekly report that missed its morning window still sends the
    moment the tablet is next on. The 'already sent this week' guard prevents repeats."""
    wd = now.weekday()
    now_min = now.hour * 60 + now.minute
    if wd < sched_day:
        return False
    if wd == sched_day:
        return now_min >= sched_min
    return True  # later in the same week — catch up

def scheduler_loop():
    """Checks every 30s: nightly maintenance, daily digest, owner weekly, employee weekly."""
    while True:
        try:
            con = sqlite3.connect(DB); con.row_factory = sqlite3.Row
            now = datetime.now(TZ())
            now_min = now.hour * 60 + now.minute
            gi = lambda k, d: int(get_setting(con, k) or d)

            if _due(now_min, gi("auto_clockout_run_hour", 3) * 60, window=120):
                tag = now.date().isoformat()
                if get_setting(con, "last_maint") != tag:
                    auto_clockout(con); make_backup(); prune_photos(con)
                    set_setting(con, "last_maint", tag); con.commit()

            # Lock completed days so history stays accurate before any digest.
            finalize_past_days(con)

            # When the always-on laptop owns delivery, the tablet renders reports on
            # demand (/api/report/render) but does not send them itself.
            via_laptop = get_setting(con, "reports_via_laptop", "1") == "1"

            # --- Daily hours report (catches up the last few missed days) ---
            if not via_laptop and get_setting(con, "daily_report") == "1":
                reached = _daily_reached(now_min, gi("daily_report_hour", 7) * 60 + gi("daily_report_min", 40))
                for d in _daily_catchup_days(con, "daily_hours", "last_daily_report", reached, now.date()):
                    ok, msg = send_daily_email(con, d)
                    log_report(con, "daily_hours", d.isoformat(), ok, msg)
                    if ok:
                        set_setting(con, "last_daily_report", d.isoformat()); con.commit()

            # --- Daily sales report (catches up the last few missed days) ---
            if not via_laptop and get_setting(con, "daily_sales_report") == "1":
                reached = _daily_reached(now_min, gi("daily_sales_hour", 8) * 60 + gi("daily_sales_min", 10))
                for d in _daily_catchup_days(con, "daily_sales", "last_daily_sales_report", reached, now.date()):
                    ok, msg = send_daily_sales_email(con, d)
                    log_report(con, "daily_sales", d.isoformat(), ok, msg)
                    if ok:
                        set_setting(con, "last_daily_sales_report", d.isoformat()); con.commit()

            # --- Weekly hours (toggleable; self-heals all week until it sends) ---
            if not via_laptop and get_setting(con, "weekly_hours_report", "1") == "1" and _weekly_reached(now, gi("report_day", 0), gi("report_hour", 7) * 60 + gi("report_min", 50)):
                last_wk = shift_add_days(this_week_key(), -7)
                if get_setting(con, "last_report_week") != last_wk:
                    ok, msg = send_weekly_email(con, last_wk)
                    log_report(con, "weekly_hours", last_wk, ok, msg)
                    if ok:
                        set_setting(con, "last_report_week", last_wk); con.commit()

            # --- Weekly sales recap (Mon–Sun), self-healing the same way ---
            if not via_laptop and get_setting(con, "weekly_sales_report") == "1" and _weekly_reached(now, gi("weekly_sales_day", 0), gi("weekly_sales_hour", 8) * 60 + gi("weekly_sales_min", 30)):
                last_mon = now.date() - timedelta(days=now.weekday() + 7)
                if get_setting(con, "last_weekly_sales_report") != last_mon.isoformat():
                    ok, msg = send_weekly_sales_email(con, last_mon)
                    log_report(con, "weekly_sales", last_mon.isoformat(), ok, msg)
                    if ok:
                        set_setting(con, "last_weekly_sales_report", last_mon.isoformat()); con.commit()

            # --- Sunday push: place the weekly Gul-M (Shah's) food order ---
            # Fires once on Sunday at/after the set hour (default 10am) so it lands
            # before noon; self-heals if the tablet was off earlier Sunday.
            if get_setting(con, "sunday_order_reminder", "1") == "1" and now.weekday() == 6 and now_min >= gi("sunday_order_hour", 10) * 60:
                wk = now.date().isoformat()
                if get_setting(con, "last_sunday_order_reminder") != wk:
                    try:
                        send_push(con, "Gul-M Shah's order",
                                  "It's Sunday — place this week's Gul-M (Shah's) food order before noon.")
                    except Exception:
                        pass
                    set_setting(con, "last_sunday_order_reminder", wk); con.commit()

            # --- Employee pay stubs ---
            if not via_laptop and get_setting(con, "employee_reports") == "1" and _weekly_reached(now, gi("payroll_day", 2), gi("payroll_hour", 8) * 60 + gi("payroll_min", 5)):
                last_wk = shift_add_days(this_week_key(), -7)
                if get_setting(con, "last_payroll_week") != last_wk:
                    ok, msg = send_employee_weekly(con, last_wk)
                    log_report(con, "employee_stubs", last_wk, ok, msg)
                    if ok:
                        set_setting(con, "last_payroll_week", last_wk); con.commit()

            con.close()
        except Exception:
            pass
        time.sleep(30)

def start_scheduler():
    t = threading.Thread(target=scheduler_loop, daemon=True)
    t.start()

def ensure_deps():
    """Install optional libraries on first run (or after an update) if missing."""
    for mod, pkg in (("openpyxl", "openpyxl"), ("ecdsa", "ecdsa"), ("cryptography", "cryptography")):
        try:
            __import__(mod)
        except ImportError:
            try:
                subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", pkg], timeout=300)
            except Exception:
                pass

if __name__ == "__main__":
    init_db()
    ensure_deps()
    _c0 = sqlite3.connect(DB); _c0.row_factory = sqlite3.Row
    refresh_round(_c0)
    try: ensure_vapid(_c0)
    except Exception: pass
    if not get_setting(_c0, "sales_token", ""):
        set_setting(_c0, "sales_token", _pb64u(os.urandom(18))); _c0.commit()
    _c0.close()
    start_scheduler()
    ip = lan_ip()
    print("=" * 52)
    print("  Shah's Time Clock is running.")
    print(f"  On THIS tablet:      http://localhost:{PORT}")
    print(f"  From your laptop/phone on the same Wi-Fi:")
    print(f"     Kiosk:   http://{ip}:{PORT}")
    print(f"     Manager: http://{ip}:{PORT}/admin")
    print("=" * 52)
    try:
        from waitress import serve
        serve(app, host="0.0.0.0", port=PORT, threads=8)
    except ImportError:
        print(f"[dev] waitress not installed; using Flask dev server on {PORT}")
        app.run(host="0.0.0.0", port=PORT)
