#!/data/data/com.termux/files/usr/bin/bash
# Shah's tablet supervisor — keeps ALL THREE pieces alive forever:
#   1) tailscaled (the Tailscale daemon)
#   2) the public Funnel on :8080  (what makes the ts.net URL reach the app)
#   3) the time-clock app itself
# Started on boot by ~/.termux/boot/00-shahs, and loops restarting whatever dies.
# This is the piece that was missing when the app went dark on Dec 20.

TS_DIR="$HOME/ts"
SOCK="$TS_DIR/tsd.sock"
TS="$TS_DIR/tailscale --socket=$SOCK"
PORT=8080
LOG="$HOME/shahs-supervise.log"

# App folder: prefer ~/shahs-groton, else locate it by its app.py.
APP_DIR="$HOME/shahs-groton"
if [ ! -f "$APP_DIR/app.py" ]; then
  FOUND="$(find "$HOME" -maxdepth 3 -name app.py -path '*shahs*' 2>/dev/null | head -1)"
  [ -n "$FOUND" ] && APP_DIR="$(dirname "$FOUND")"
fi

log(){ echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >>"$LOG"; }

command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock   # keep CPU awake

tsd_running(){ pgrep -f "tailscaled.*tsd.sock" >/dev/null 2>&1; }
ts_up(){ $TS status >/dev/null 2>&1; }
funnel_up(){ { $TS funnel status 2>/dev/null; $TS serve status 2>/dev/null; } | grep -q "$PORT"; }
app_up(){ python -c "import socket;socket.create_connection(('127.0.0.1',$PORT),2).close()" >/dev/null 2>&1; }

start_tsd(){
  log "tailscaled not running -> starting it"
  mkdir -p "$TS_DIR/state"
  ( cd "$TS_DIR" && ./tailscaled --tun=userspace-networking \
      --statedir="$TS_DIR/state" --socket="$SOCK" >"$TS_DIR/tsd.log" 2>&1 & )
}
start_funnel(){
  log "funnel not serving :$PORT -> enabling it"
  $TS funnel --bg "$PORT" >>"$LOG" 2>&1
  FQDN=$($TS status --json 2>/dev/null | python -c "import sys,json;print(json.load(sys.stdin).get('Self',{}).get('DNSName','').rstrip('.'))" 2>/dev/null)
  [ -n "$FQDN" ] && $TS cert "$FQDN" >>"$LOG" 2>&1 || true
}
start_app(){
  if [ ! -f "$APP_DIR/app.py" ]; then log "app.py not found under $APP_DIR"; return; fi
  log "app not answering on :$PORT -> starting it from $APP_DIR"
  ( cd "$APP_DIR" && PORT=$PORT nohup python app.py >"$HOME/shahs-app.log" 2>&1 & )
}

log "=== supervisor started (app_dir=$APP_DIR) ==="
while true; do
  tsd_running || { start_tsd; sleep 6; }
  i=0; while [ $i -lt 8 ]; do ts_up && break; sleep 2; i=$((i+1)); done
  if ts_up; then funnel_up || start_funnel; fi
  app_up || { start_app; sleep 5; }
  sleep 45
done
