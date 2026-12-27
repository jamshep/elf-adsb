#!/usr/bin/env bash
# Nightly: pull the station's history from the Pi, then copy it to the NAS.
# Runs on the devbox, because the Pi can't reach the NAS.
#
#   sudo ./pull-to-nas.sh            # run now
#   sudo ./pull-to-nas.sh install    # install the nightly systemd timer
#
# Pull: rsync over SSH with a key that the Pi only allows to read
# ~/plane-ticker/data (rrsync -ro in its authorized_keys, from the devbox's
# address only), into a mirror on the devbox, so each run fetches only what's
# new. Push: rclone's SMB client copies new and changed files (same size and
# modification time are skipped) to the share. That's all in user space: the
# devbox is an unprivileged LXC container, where the kernel refuses CIFS mounts.
# Nothing is deleted on either side: tar1090's old days pile up after the Pi
# rotates them out, and the NAS's own snapshots keep earlier copies.
#
# Config, /etc/plane-ticker/pull.env:
#   PI_HOST=<pi hostname>
#   PULL_USER=<devbox user that owns the key and the mirror>
#   PULL_KEY=/home/<user>/.ssh/plane-ticker-pull
#   MIRROR=/home/<user>/plane-ticker-backup/mirror
#   NAS_SMB_SHARE=//<nas address>/<share>
# and /etc/plane-ticker/nas-credentials (root-only, mode 600):
#   username=<nas account>
#   password=<its password>
#
# Needs: rsync, openssh-client, rclone (1.60+ for SMB).
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  exec sudo bash "$0" "$@"
fi

CONFIG=/etc/plane-ticker/pull.env
CREDENTIALS=/etc/plane-ticker/nas-credentials
UNIT=plane-ticker-pull
SELF=$(readlink -f "$0")

die() { echo "ERROR  $1" >&2; exit 1; }

install_timer() {
  cat > "/etc/systemd/system/$UNIT.service" <<EOF
# Written by plane-ticker scripts/pull-to-nas.sh install
[Unit]
Description=Pull plane-ticker history from the Pi and copy it to the NAS
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=$SELF
TimeoutStartSec=1h
Nice=10
IOSchedulingClass=idle
EOF
  # 03:40, after the Pi's 03:00-ish heatmap rollover and clear of its 04:00 reboot window.
  # In this machine's timezone, so keep it the same as the Pi's (FEEDER_TZ).
  cat > "/etc/systemd/system/$UNIT.timer" <<EOF
# Written by plane-ticker scripts/pull-to-nas.sh install
[Unit]
Description=Nightly plane-ticker pull to the NAS

[Timer]
OnCalendar=*-*-* 03:40
RandomizedDelaySec=10m
Persistent=true

[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now "$UNIT.timer"
  systemctl list-timers "$UNIT.timer" --no-pager
}

if [[ ${1:-} == install ]]; then
  install_timer
  exit 0
fi

[[ -f $CONFIG ]] || die "missing $CONFIG (see the header of this script)"
# shellcheck source=/dev/null
source "$CONFIG"
for v in PI_HOST PULL_USER PULL_KEY MIRROR NAS_SMB_SHARE; do
  [[ -n ${!v:-} ]] || die "set $v in $CONFIG"
done
[[ -f $CREDENTIALS ]] || die "missing $CREDENTIALS (see the header of this script)"
[[ $(stat -c %a "$CREDENTIALS") == 600 ]] || die "$CREDENTIALS must be mode 600"
for tool in rclone rsync ssh runuser; do
  command -v "$tool" >/dev/null || die "$tool not found (apt install rclone rsync openssh-client)"
done
[[ $NAS_SMB_SHARE =~ ^//([^/]+)/([^/]+)/?$ ]] || die "NAS_SMB_SHARE should look like //host/share"
nas_host=${BASH_REMATCH[1]}
nas_share=${BASH_REMATCH[2]}

# --- Pull (as PULL_USER, who owns the key and the mirror) ---------------------
ssh_cmd="ssh -i $PULL_KEY -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=20"
as_user() { runuser -u "$PULL_USER" -- "$@"; }

# Paths are relative to ~/plane-ticker/data on the Pi (rrsync's root).
available=$(as_user rsync --list-only -e "$ssh_cmd" "$PI_HOST:" | awk '{print $NF}')
as_user mkdir -p "$MIRROR"
pull() {  # pull SRC DEST [rsync filter args...]
  local src=$1 dest=$2 top=${1%%/*}
  shift 2
  if grep -qx "$top" <<<"$available"; then
    echo "==> $PI_HOST:$src -> $MIRROR/$dest"
    as_user mkdir -p "$MIRROR/$dest"
    as_user rsync -rt --timeout=300 "$@" -e "$ssh_cmd" "$PI_HOST:$src/" "$MIRROR/$dest/"
  else
    echo "--   skipping $src (not on the Pi)"
  fi
}
# tar1090's heatmaps and saved tracks: the dated folders (YYYY/MM/DD) only.
# The rest of globe_history is tar1090's own web code and database checkout
# (tar1090-update/, re-downloaded at will) and readsb's restart state
# (internal_state/), neither of which is history.
pull ultrafeeder/globe_history globe_history --include='/20??/***' --exclude='*'
# graphs1090's RRD files. collectd may be mid-write on one, which at worst costs
# a few minutes of that graph in the copy.
pull ultrafeeder/graphs1090 graphs1090
# The renderer's pass history. Never copy the live SQLite file, which could be
# caught mid-transaction: the renderer writes a consistent copy of ticker.sqlite
# into data/renderer-backup/ after 03:00 each day (ticker.store, BACKUP_DIR).
pull renderer-backup renderer

# The renderer writes that copy just after 03:00, so one older than 26 h means
# today's never came (renderer down, BACKUP_DIR unset, a full card...). Push
# what there is anyway, then fail, so the timer's status shows it. A copy that
# fails quick_check isn't pushed: it would replace the good one on the NAS.
problems=()
skip_renderer=
copy=$MIRROR/renderer/ticker.sqlite
if [[ ! -f $copy ]]; then
  problems+=("no renderer history copy at $copy")
else
  age_h=$(( ($(date +%s) - $(stat -c %Y "$copy")) / 3600 ))
  (( age_h < 26 )) || problems+=("renderer history copy is ${age_h} h old: today's wasn't written")
  if command -v sqlite3 >/dev/null; then
    check=$(sqlite3 -readonly "$copy" 'PRAGMA quick_check' 2>&1 || true)
    if [[ $check != ok ]]; then
      problems+=("renderer history copy fails quick_check, so it wasn't pushed: $check")
      skip_renderer=1
    fi
  fi
fi

# --- Push to the NAS ------------------------------------------------------------
# An rclone remote named "nas", defined in the environment (readable only by
# this process and root), so the password is never on a command line or on disk
# outside the credentials file.
nas_user=$(sed -n 's/^username=//p' "$CREDENTIALS")
nas_pass=$(sed -n 's/^password=//p' "$CREDENTIALS")
[[ -n $nas_user && -n $nas_pass ]] || die "$CREDENTIALS needs username= and password= lines"
export RCLONE_CONFIG_NAS_TYPE=smb RCLONE_CONFIG_NAS_HOST=$nas_host RCLONE_CONFIG_NAS_USER=$nas_user
RCLONE_CONFIG_NAS_PASS=$(rclone obscure - <<<"$nas_pass")
export RCLONE_CONFIG_NAS_PASS
unset nas_pass

for dir in globe_history graphs1090 renderer; do
  [[ $dir == renderer && -n $skip_renderer ]] && continue
  if [[ -d $MIRROR/$dir ]]; then
    echo "==> $MIRROR/$dir -> $NAS_SMB_SHARE/$dir"
    rclone copy "$MIRROR/$dir" "nas:$nas_share/$dir" --config /dev/null \
      --stats-one-line --stats 0 --stats-log-level NOTICE
  fi
done
if (( ${#problems[@]} )); then
  printf 'ERROR  %s\n' "${problems[@]}" >&2
  exit 1
fi
echo "==> Done"
