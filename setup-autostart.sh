#!/data/data/com.termux/files/usr/bin/bash
# Run ONCE on the tablet (in Termux):  bash setup-autostart.sh
# Installs the supervisor so Tailscale + Funnel + the app start on boot and stay up.
set -e
cd "$(dirname "$0")"
echo "Installing Shah's tablet auto-start..."

# 1) Put the supervisor in home and make it executable.
cp -f shahs-supervise.sh "$HOME/shahs-supervise.sh"
chmod +x "$HOME/shahs-supervise.sh"

# 2) Boot hook — Termux:Boot runs everything in ~/.termux/boot/ at device startup.
mkdir -p "$HOME/.termux/boot"
cat > "$HOME/.termux/boot/00-shahs" <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock
exec bash "$HOME/shahs-supervise.sh"
EOF
chmod +x "$HOME/.termux/boot/00-shahs"

# 3) Remove the old app-only boot script so the app can't be launched twice
#    (that double-launch is what caused "Address already in use").
rm -f "$HOME/.termux/boot/start-timeclock"

# 4) Start the supervisor now, so it's live without waiting for a reboot.
#    It adopts whatever is already running and only starts what's missing.
if pgrep -f shahs-supervise.sh >/dev/null 2>&1; then
  echo "Supervisor already running."
else
  nohup bash "$HOME/shahs-supervise.sh" >/dev/null 2>&1 &
  echo "Supervisor started."
fi

echo ""
echo "Done. Tailscale, the Funnel, and the app will now come up on boot and be"
echo "restarted automatically if any of them dies."
echo "Log:  ~/shahs-supervise.log"
echo ""
echo "IMPORTANT (do once in Android settings):"
echo "  Settings > Apps > Termux > Battery > Unrestricted,"
echo "  so Android stops killing it in the background."
