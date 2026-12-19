#!/usr/bin/env bash
# Prepare a fresh Raspberry Pi OS install to host the stack. Safe to re-run.
# Installs Docker, jq, tmux, mosh, and the backup tools, stops the kernel's DVB drivers claiming
# the RTL-SDR, starts interactive logins in tmux, turns on automatic security
# updates, keeps the journal across reboots, and (on WiFi) logs the link's
# health with wifi-watch.
# Reboot afterward. Blacklist list from the sdr-enthusiasts ADS-B guide.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  exec sudo bash "$0" "$@"
fi

MODULES=(dvb_core dvb_usb_rtl2832u dvb_usb_rtl28xxu dvb_usb_v2 r820t rtl2830 rtl2832 rtl2832_sdr rtl2838)
BLACKLIST_FILE=/etc/modprobe.d/exclusions-rtl2832.conf

echo "==> Installing packages"
apt-get update -qq
# tmux and mosh keep shells alive when an iPhone/iPad SSH client is suspended.
apt-get install -y -qq ca-certificates curl jq tmux mosh
# The devbox pulls history with rsync (rrsync -ro on this side; see scripts/pull-to-nas.sh),
# and sqlite3 snapshots the renderer's database once it runs here.
apt-get install -y -qq rsync sqlite3
# wifi-watch (below) reads the radio with iw and rfkill.
apt-get install -y -qq iw rfkill

echo "==> Blacklisting RTL-SDR kernel modules"
{
  for module in "${MODULES[@]}"; do echo "blacklist $module"; done
  echo
  for module in "${MODULES[@]}"; do echo "install $module /bin/false"; done
} > "$BLACKLIST_FILE"

for module in "${MODULES[@]}"; do
  modprobe -r "$module" 2>/dev/null || true
done
depmod -a
# Upstream treats this step as optional.
update-initramfs -u 2>/dev/null || echo "    update-initramfs skipped"

if command -v docker >/dev/null; then
  echo "==> Docker already installed: $(docker --version)"
else
  echo "==> Installing Docker"
  curl -fsSL https://get.docker.com | sh
fi

if [[ -n "${SUDO_USER:-}" ]]; then
  usermod -aG docker "$SUDO_USER"
fi

# Interactive logins land in one shared tmux session, so a shell survives iOS
# suspending Termius. Skipped if the user's .bashrc already starts it.
if [[ -n "${SUDO_USER:-}" ]]; then
  user_home=$(getent passwd "$SUDO_USER" | cut -d: -f6)
  bashrc="$user_home/.bashrc"
  if ! grep -qs 'tmux new -As main' "$bashrc"; then
    echo "==> Auto-attaching $SUDO_USER's logins to tmux"
    cat >> "$bashrc" <<'EOF'

# Added by plane-ticker scripts/prepare-pi.sh: land every interactive login in
# the shared tmux session "main". Plain shell: ssh -t <host> 'bash --norc'
if [[ $- == *i* && -z "$TMUX" ]] && command -v tmux >/dev/null; then
  exec tmux new -As main
fi
EOF
    chown "$SUDO_USER": "$bashrc"
  fi
fi

# Debian's defaults (stable point releases and Debian-Security), plus Raspberry
# Pi OS's own main component, which carries the kernel and firmware. Docker's repo
# is left out on purpose: an engine upgrade restarts every container, so it's
# done by hand alongside image updates. Kernel updates need a reboot, taken at
# 04:00 when nobody is watching the displays. Containers come back by themselves
# (restart: unless-stopped).
echo "==> Enabling automatic security updates"
apt-get install -y -qq unattended-upgrades
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
EOF
cat > /etc/apt/apt.conf.d/52plane-ticker-upgrades <<'EOF'
// Written by plane-ticker scripts/prepare-pi.sh. Adds to Debian's
// 50unattended-upgrades, which already covers Debian-Security.
Unattended-Upgrade::Origins-Pattern {
  "origin=Raspberry Pi Foundation,codename=${distro_codename},component=main";
};
Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:00";
EOF

# Pi OS keeps the journal in RAM (40-rpi-volatile-storage.conf), so a reboot or
# power cut erases the evidence. When WiFi died on 2026-12-10, nothing was left
# to read afterward. The writes are small, a few MB a day at normal log levels,
# synced every 30 s, so the microSD doesn't notice.
echo "==> Keeping the journal across reboots"
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/90-persistent.conf <<'EOF'
# Written by plane-ticker scripts/prepare-pi.sh. Keeps the journal across
# reboots and power cuts (overrides Pi OS's 40-rpi-volatile-storage.conf).
[Journal]
Storage=persistent
SystemMaxUse=200M
SyncIntervalSec=30s
EOF
systemctl restart systemd-journald
journalctl --flush

# wifi-watch logs the WiFi link once a minute and the nearby access points every
# 10 minutes, so a drop-out can be read back with `journalctl -u wifi-watch`.
# A WiFi firmware or kernel update only takes effect at the next reboot, so a
# problem can start days after the update that caused it; this shows when the
# link went bad and what the radio could hear. For more detail while chasing a
# problem, turn on NetworkManager's debug logging until the next restart:
#   sudo nmcli general logging level DEBUG domains WIFI,SUPPLICANT
# Skipped on a Pi without WiFi.
if [[ -e /sys/class/net/wlan0 ]]; then
  echo "==> Installing wifi-watch"
  cat > /usr/local/sbin/wifi-watch <<'EOF'
#!/bin/bash
# Written by plane-ticker scripts/prepare-pi.sh. Logs WiFi state to the
# journal (journalctl -u wifi-watch):
#   every 60 s: link, signal, retries/failures, NM state, address, gateway ping
#   every 10 min (and at start): every access point the radio can hear
# Stop it with: sudo systemctl disable --now wifi-watch
IF=wlan0

scan() {
  local out
  out=$(iw dev $IF scan 2>&1) || out=$(iw dev $IF scan dump 2>&1)
  awk '/^BSS /{b=substr($2,1,17)} /freq:/{f=$2} /signal:/{s=$2} /SSID:/{ssid=substr($0, index($0,$2)); printf "scan: %s %5s MHz %7s dBm %s\n", b, f, s, ssid}' <<<"$out" | sort -k5,5 -g -r | head -30
  [ -z "$out" ] || grep -q "^BSS" <<<"$out" || echo "scan failed: $(head -2 <<<"$out" | tr '\n' ' ')"
}

echo "start: $(iw reg get 2>&1 | grep -m1 country) | rfkill: $(rfkill -n -o TYPE,SOFT,HARD 2>&1 | tr -s ' \n' ' ')"
i=0
while true; do
  link=$(iw dev $IF link 2>&1 | awk '/Connected to/{print $3} /SSID:/{print $2} /freq:/{print $2"MHz"} /signal:/{print $2"dBm"}' | tr '\n' ' ')
  [ -n "$link" ] || link="NOT CONNECTED ($(iw dev $IF link 2>&1 | head -1))"
  sta=$(iw dev $IF station dump 2>/dev/null | awk '/^[ \t]*(signal|tx retries|tx failed|beacon loss|tx bitrate|connected time):/{k=$0; sub(/:.*/,"",k); gsub(/^[ \t]+/,"",k); v=$0; sub(/^[^:]*:[ \t]*/,"",v); printf "%s=%s; ", k, v}')
  nm=$(nmcli -t -f DEVICE,STATE,CONNECTION dev 2>&1 | grep "^$IF:" | cut -d: -f2-)
  addr=$(ip -4 -br addr show $IF 2>/dev/null | awk '{print $3}')
  gw=$(ip -4 route show default 2>/dev/null | awk '{print $3; exit}')
  if [ -n "$gw" ] && ping -c1 -W2 "$gw" >/dev/null 2>&1; then gwok="gw $gw ok"; else gwok="gw ${gw:-none} FAIL"; fi
  echo "link: $link| nm: $nm | ip: ${addr:-none} | $gwok | $sta"
  (( i % 10 == 0 )) && scan
  i=$((i + 1))
  sleep 60
done
EOF
  chmod 755 /usr/local/sbin/wifi-watch
  cat > /etc/systemd/system/wifi-watch.service <<'EOF'
# Written by plane-ticker scripts/prepare-pi.sh.
[Unit]
Description=Log WiFi link state and nearby access points (diagnostics)
After=NetworkManager.service

[Service]
ExecStart=/usr/local/sbin/wifi-watch
Restart=always
RestartSec=30
Nice=10

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable wifi-watch
  systemctl restart wifi-watch
fi

echo "==> Done. Reboot now: sudo reboot"
