#!/usr/bin/env python3
"""
Shah's Time Clock — end-to-end regression suite.

Spins up the real app against a throwaway database and replays the flows that
actually broke in the field (tablet clock-in/out over the funnel, the owner phone
load, concurrency) plus security and report generation. Exits non-zero on any
failure so it can gate an update.

Run from the repo root:   python tests/run_tests.py
"""
import os, sys, time, json, subprocess, tempfile, shutil, signal, sqlite3
import concurrent.futures as cf

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
PORT = int(os.environ.get("TEST_PORT", "8190"))
BASE = f"http://127.0.0.1:{PORT}"
LAN  = {"Host": f"10.1.10.120:{PORT}"}
FUN  = {"Host": "desktop-47otgn8.tailef128a.ts.net"}
KEY  = "TESTKIOSKKEY"

try:
    import requests
except ImportError:
    print("This suite needs 'requests':  pip install requests"); sys.exit(2)

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("  PASS " if cond else "  FAIL ") + name + (" :: " + detail if detail and not cond else ""))

def seed(data_dir):
    os.environ["SHAHS_DATA"] = data_dir
    import importlib
    import app as _app
    importlib.reload(_app)   # pick up SHAHS_DATA
    _app.init_db()
    con = sqlite3.connect(_app.DB); con.row_factory = sqlite3.Row
    S = lambda k, v: con.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=?", (k, v, v))
    S("owner_pass_hash", _app.hash_pw("testpass")); S("kiosk_key", KEY)
    S("cookie_secret", "test-secret"); S("admin_pin", "1234"); S("photo_on_punch", "0")
    S("sales_token", "TESTSALESTOKEN")   # fixed so the suite and the server agree
    now = int(time.time())
    for i,(n,pin,rate) in enumerate([("Raj","1111",18.0),("Alani","2222",16.5),("Sara","3333",17.0)]):
        con.execute("INSERT INTO employees(name,pin,email,rate,ot_threshold,active,sort_order,created_at) VALUES(?,?,?,?,40,1,?,?)",
                    (n,pin,n.lower()+"@x.com",rate,i+10,now))
    import datetime
    for d in range(7,0,-1):
        day=(datetime.date.today()-datetime.timedelta(days=d)).isoformat()
        for src in ("pos","doordash","ubereats","grubhub"):
            con.execute("INSERT OR REPLACE INTO sales_live(source,day,gross,net,orders,updated,final) VALUES(?,?,?,?,?,?,1)",
                        (src,day,800,680,40,now))
    con.commit()
    tok = con.execute("SELECT value FROM settings WHERE key='sales_token'").fetchone()
    con.close()
    return tok[0] if tok else ""

def main():
    data_dir = tempfile.mkdtemp(prefix="shahs_test_")
    token = seed(data_dir)
    env = dict(os.environ); env["SHAHS_DATA"] = data_dir; env["PORT"] = str(PORT)
    proc = subprocess.Popen([sys.executable, os.path.join(REPO,"app.py")], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            try:
                requests.get(BASE+"/api/whoami", headers=LAN, timeout=2); break
            except Exception: time.sleep(0.25)

        print("\n[ Clock-in/out — LAN (open) ]")
        r=requests.post(BASE+"/api/punch",headers=LAN,json={"pin":"1111"},timeout=10)
        check("LAN punch works", r.status_code==200 and r.json().get("ok"))
        time.sleep(9)  # clear debounce
        r2=requests.post(BASE+"/api/punch",headers=LAN,json={"pin":"1111"},timeout=10)
        check("LAN punch toggles", r.json().get("action")!=r2.json().get("action"))
        check("bad PIN -> 404", requests.post(BASE+"/api/punch",headers=LAN,json={"pin":"0"},timeout=10).status_code==404)

        print("\n[ Clock-in/out — funnel + self-healing kiosk key ]")
        check("funnel punch WITHOUT key blocked",
              requests.post(BASE+"/api/punch",headers=FUN,json={"pin":"1111"},timeout=10).status_code==401)
        r=requests.post(BASE+"/api/punch",headers={**FUN,"X-Kiosk-Key":KEY,"Content-Type":"application/json"},json={"pin":"2222"},timeout=10)
        check("funnel punch WITH key header works", r.status_code==200 and r.json().get("ok"))
        check("self-heal re-plants cookie", r.cookies.get("tc_kiosk")==KEY)
        check("wrong key blocked", requests.post(BASE+"/api/punch",headers={**FUN,"X-Kiosk-Key":"NOPE","Content-Type":"application/json"},json={"pin":"2222"},timeout=10).status_code==401)
        check("kiosk/key needs credential", requests.get(BASE+"/api/kiosk/key",headers=FUN,timeout=10).status_code==401)
        check("kiosk/key with cookie returns key", requests.get(BASE+"/api/kiosk/key",headers=FUN,cookies={"tc_kiosk":KEY},timeout=10).json().get("key")==KEY)

        print("\n[ Reconnect watchdog probe ]")
        check("/api/ping open without auth (funnel)", requests.get(BASE+"/api/ping",headers=FUN,timeout=10).status_code==200)
        check("/api/ping open without auth (LAN)", requests.get(BASE+"/api/ping",headers=LAN,timeout=10).json().get("ok")==True)

        print("\n[ Security separation ]")
        check("kiosk can't reach /admin", requests.get(BASE+"/admin",headers=FUN,cookies={"tc_kiosk":KEY},timeout=10,allow_redirects=False).status_code in (301,302,401,403))
        check("kiosk can't reach owner API", requests.get(BASE+"/api/employee/1",headers=FUN,cookies={"tc_kiosk":KEY},timeout=10).status_code==401)
        check("anon funnel API -> 401", requests.get(BASE+"/api/state",headers=FUN,timeout=10).status_code==401)

        print("\n[ Owner login + dashboard ]")
        lr=requests.post(BASE+"/owner/login",headers=FUN,json={"password":"testpass"},timeout=10)
        OWN={"tc_owner":lr.cookies.get("tc_owner","")}
        check("owner login", lr.json().get("ok") and OWN["tc_owner"])
        for p in ["/owner","/admin","/api/whoami","/api/state"]:
            check(f"owner GET {p}", requests.get(BASE+p,headers=FUN,cookies=OWN,timeout=10).status_code==200)

        print("\n[ Push test returns a plain-English verdict ]")
        r=requests.post(BASE+"/api/push/test",headers=FUN,cookies=OWN,timeout=15)
        j=r.json() if r.status_code==200 else {}
        check("push/test ok + has verdict", r.status_code==200 and bool(j.get("verdict")), f"{r.status_code} {str(j)[:80]}")
        check("push/test with no devices gives guidance", j.get("devices",0)==0 and "Enable" in (j.get("verdict") or ""), j.get("verdict","")[:60])

        print("\n[ Report generation (email path) ]")
        for kind in ["daily_sales","daily_hours","weekly_sales","weekly_hours","pay_stubs"]:
            r=requests.get(BASE+"/api/report/render",headers=FUN,params={"key":token,"kind":kind},timeout=30)
            check(f"render {kind}", r.status_code==200 and r.json().get("ok"), f"{r.status_code} {r.text[:60]}")

        print("\n[ Sales ingest (watcher path) ]")
        import datetime; day=datetime.date.today().isoformat()
        check("ingest accepts", requests.post(BASE+"/api/sales/ingest",headers=FUN,json={"token":token,"source":"pos","day":day,"gross":100,"net":85,"orders":5},timeout=10).json().get("ok"))
        check("ingest bad token rejected", requests.post(BASE+"/api/sales/ingest",headers=FUN,json={"token":"x","source":"pos","day":day,"gross":1},timeout=10).status_code in (401,403))

        print("\n[ Concurrency — no races, no lost/duplicate open punches ]")
        errs=[]
        def punch(pin):
            try:
                rr=requests.post(BASE+"/api/punch",headers={**FUN,"X-Kiosk-Key":KEY,"Content-Type":"application/json"},json={"pin":pin},timeout=10)
                if rr.status_code!=200: errs.append(rr.status_code)
            except Exception as e: errs.append(str(e))
        with cf.ThreadPoolExecutor(max_workers=15) as ex:
            for f in [ex.submit(punch,["1111","2222","3333"][i%3]) for i in range(45)]: f.result()
        check("45 concurrent punches: no errors", not errs, str(errs[:3]))
        # rapid double-tap on one employee -> at most 1 open punch
        c=sqlite3.connect(os.path.join(data_dir,"timeclock.db"))
        eid=c.execute("SELECT id FROM employees WHERE pin='3333'").fetchone()[0]; c.close()
        with cf.ThreadPoolExecutor(max_workers=8) as ex:
            for f in [ex.submit(punch,"3333") for _ in range(8)]: f.result()
        c=sqlite3.connect(os.path.join(data_dir,"timeclock.db"))
        openn=c.execute("SELECT COUNT(*) FROM punches WHERE emp_id=? AND clock_out IS NULL",(eid,)).fetchone()[0]; c.close()
        check("double-tap: <=1 open punch", openn<=1, f"open={openn}")

        print("\n[ Offline punch queue replay (idempotent) ]")
        ev=[{"pin":"1111","at":int(time.time())-7200,"cid":"sync-a"},
            {"pin":"1111","at":int(time.time())-3600,"cid":"sync-b"}]
        hb={**FUN,"X-Kiosk-Key":KEY,"Content-Type":"application/json"}
        r=requests.post(BASE+"/api/punch/sync",headers=hb,json={"events":ev},timeout=10)
        check("offline sync applies", r.status_code==200 and all(x.get("ok") for x in r.json().get("results",[])), r.text[:80])
        r=requests.post(BASE+"/api/punch/sync",headers=hb,json={"events":ev},timeout=10)
        check("offline sync dedups on retry", all(x.get("dup") for x in r.json().get("results",[])), r.text[:80])

        print("\n[ Robustness — malformed input never 500s ]")
        for name,kw in [("garbage body",dict(data="xx")),("missing pin",dict(json={})),("huge pin",dict(json={"pin":"9"*4000}))]:
            rr=requests.post(BASE+"/api/punch",headers={**LAN,"Content-Type":"application/json"},timeout=10,**kw)
            check(f"punch [{name}] no 500", rr.status_code<500, str(rr.status_code))
    finally:
        proc.send_signal(signal.SIGTERM); 
        try: proc.wait(timeout=5)
        except Exception: proc.kill()
        shutil.rmtree(data_dir, ignore_errors=True)

    p=sum(1 for _,ok,_ in RESULTS if ok); f=len(RESULTS)-p
    print(f"\n===== {p}/{len(RESULTS)} passed, {f} failed =====")
    if f:
        for n,ok,d in RESULTS:
            if not ok: print("  FAILED:",n,"::",d)
    sys.exit(1 if f else 0)

if __name__=="__main__":
    main()
