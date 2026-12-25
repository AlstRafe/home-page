#!/usr/bin/env bash
# Kernel and systemd settings for the 1 GB, 1/8-OCPU VM (root; sites-tune.service at every boot, and setup.sh
# --sync when this file changes). Each setting is tried on its own: one the kernel lacks is skipped, never fatal.
#
# - zswap: pages bound for swap are first compressed in RAM (zstd, at most 25 % of it). The swap file is
#   on a network block volume; the server's idle memory goes there, and reading it back was what made
#   the sites stall for seconds (2026-11-29). page-cluster 0: no readahead of 8 swap pages at a time.
# - MGLRU min_ttl_ms: when the working set of the last second cannot stay in memory, the kernel kills
#   (the OOM killer: VAL Tracker's process first, OOMScoreAdjust) instead of thrashing for minutes.
# - min_free_kbytes 16 MB and each service's MemoryHigh/MemoryMax (deploy/systemd): a site that grows is
#   killed and restarted alone; the VM itself keeps answering (2026-12-02 it hung for two days).
# - MemoryLow (the sites' units, Caddy below): what stays in memory when something else wants it. It counts only
#   as far as the slice above grants it too, and system.slice granted nothing until 2026-12-25.
# - The disk: Linux read up to 2 MB around each 4 KB it needed (the volume reports 1 MB as its best size), which
#   takes this volume 80 ms and pushes 2 MB of something else out of memory.
# - Upkeep (upkeep.slice): what Ubuntu and Oracle run by themselves gets a share of the CPU, never all of it, and
#   what runs once a day or a week runs in Japan's night. The VM's clock is UTC: Ubuntu's "daily" is 09:00 JST, its
#   updates came at 15:00-16:00, and with a new library every service was restarted, all sites at once (2026-12-25).
# - TCP: BBR + fq (faster on lossy mobile links), no slow start again after a pause on a kept-open
#   connection.
# - journald: at most 200 MB on disk (was 656 MB), fewer writes to the slow disk.
# - Services a cloud VM without modems, USB disks, firmware updates, NFS, iSCSI or multipath disks never needs
#   (masked, so D-Bus does not start them again; `systemctl unmask` undoes it). The boot volume is a plain SCSI
#   disk (/_ops diag.storage: no iSCSI session, nothing in /dev/mapper); a volume attached over iSCSI later needs
#   iscsid again.
set -uo pipefail

put() {  # put FILE VALUE: write it when the file exists and differs
  local file="$1" value="$2"
  [ -w "$file" ] || return 0
  [ "$(cat "$file" 2>/dev/null)" = "$value" ] && return 0
  echo "$value" > "$file" 2>/dev/null && echo "$file = $value" || echo "$file: 書けませんでした（$value）"
}

RELOAD=""
drop_in() {  # drop_in UNIT LINES: settings on top of a unit that is not ours, when the VM has it
  local file="/etc/systemd/system/$1.d/90-sites.conf" want
  want="# deploy/tune.sh (Home Page)"$'\n'"$2"
  case "$1" in *.slice) ;; *) systemctl cat "$1" >/dev/null 2>&1 || return 0 ;; esac
  [ "$(cat "$file" 2>/dev/null)" = "$want" ] && return 0
  mkdir -p "${file%/*}"
  printf '%s\n' "$want" > "$file"
  RELOAD=1
  echo "$1: ${2//$'\n'/, }"
}

modprobe -q tcp_bbr 2>/dev/null || true
modprobe -q zstd 2>/dev/null || true
put /sys/module/zswap/parameters/compressor zstd
put /sys/module/zswap/parameters/zpool zsmalloc
put /sys/module/zswap/parameters/max_pool_percent 25
put /sys/module/zswap/parameters/enabled Y
put /sys/kernel/mm/lru_gen/enabled y
put /sys/kernel/mm/lru_gen/min_ttl_ms 1000

for queue in /sys/block/sd*/queue; do
  put "$queue/rotational" 0
  # write-back steps aside once reads take longer than this (75 ms is meant for a spinning disk)
  put "$queue/wbt_lat_usec" 2000
  put "$queue/read_ahead_kb" 128  # last: the kernel works it out anew when another of these is written
done
# No note of when each file was last read (a write per file), no TRIM with every delete (fstrim.timer: once a week)
case ",$(findmnt -no OPTIONS / 2>/dev/null)," in
  *,noatime,*) ;;
  *) mount -o remount,noatime,nodiscard / && echo "/ を noatime,nodiscard に" ;;
esac

cat > /etc/sysctl.d/90-sites.conf <<'CONF'
# deploy/tune.sh (Home Page) — do not edit here
vm.page-cluster = 0
vm.swappiness = 100
# The kernel's own reserve (it was 2.4 MB): with too little free memory, reclaim itself stalls and the
# VM stopped answering for two days (2026-12-02). 16 MB of 952 is left free for that.
vm.min_free_kbytes = 16384
# Written pages go out early and little by little: 10 % of the memory at once keeps this disk busy for 4 s,
# and whoever then needs a write on the disk (SQLite) waits behind it.
vm.dirty_background_bytes = 16777216
vm.dirty_bytes = 67108864
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr
net.ipv4.tcp_slow_start_after_idle = 0
net.core.somaxconn = 4096
net.ipv4.tcp_max_syn_backlog = 4096
CONF
sysctl -q -e -p /etc/sysctl.d/90-sites.conf || true

mkdir -p /etc/systemd/journald.conf.d
conf=/etc/systemd/journald.conf.d/90-sites.conf
want=$'# deploy/tune.sh (Home Page)\n[Journal]\nSystemMaxUse=200M'
if [ "$(cat "$conf" 2>/dev/null)" != "$want" ]; then
  printf '%s\n' "$want" > "$conf"
  systemctl restart systemd-journald || true
  journalctl --vacuum-size=200M -q || true
fi
for unit in ModemManager.service fwupd.service fwupd-refresh.timer udisks2.service rpcbind.service rpcbind.socket \
  motd-news.timer multipathd.socket multipathd.service iscsid.socket iscsid.service open-iscsi.service; do
  case "$unit" in
    multipathd.* | iscsid.* | open-iscsi.*)
      # only where no disk hangs on them
      [ -z "$(find /sys/class/iscsi_session /dev/mapper -mindepth 1 ! -name control 2>/dev/null)" ] || continue ;;
  esac
  if [ "$(systemctl is-enabled "$unit" 2>/dev/null)" != "masked" ] && systemctl cat "$unit" >/dev/null 2>&1; then
    systemctl disable --now "$unit" >/dev/null 2>&1
    systemctl mask "$unit" >/dev/null 2>&1 && echo "$unit を止めました"
  fi
done

# What the sites' units and Caddy ask for with MemoryLow, granted by the slice they are in.
drop_in system.slice $'[Slice]\nMemoryLow=448M'
# Every page of every site goes through Caddy: it is not to wait behind the one that is being worked out.
drop_in caddy.service $'[Service]\nCPUWeight=500\nMemoryLow=40M'
# Ubuntu's own jobs run among the upkeep from their next start on; what never stops gets a limit where it is.
for unit in apt-daily apt-daily-upgrade man-db logrotate fstrim dpkg-db-backup update-notifier-download \
  update-notifier-motd e2scrub_all sysstat-collect sysstat-summary systemd-tmpfiles-clean; do
  drop_in "$unit.service" $'[Service]\nSlice=upkeep.slice'
done
for unit in snapd snap.oracle-cloud-agent.oracle-cloud-agent snap.oracle-cloud-agent.oracle-cloud-agent-updater; do
  drop_in "$unit.service" $'[Service]\nCPUQuota=15%\nCPUWeight=20'
done
at_night() {  # at_night TIMER WHEN, in Japan's time
  drop_in "$1.timer" $'[Timer]\nOnCalendar=\nOnCalendar='"$2"$' Asia/Tokyo\nRandomizedDelaySec=5min'
}
at_night apt-daily "*-*-* 03:10"
at_night apt-daily-upgrade "*-*-* 03:40"
at_night logrotate "*-*-* 04:10"
at_night dpkg-db-backup "*-*-* 04:10"
at_night man-db "*-*-* 04:15"
at_night fstrim "Mon *-*-* 04:40"
at_night e2scrub_all "Mon *-*-* 04:40"
[ -z "$RELOAD" ] || systemctl daemon-reload

# A new library: Ubuntu (needrestart) restarts whatever runs with the old one. The sites' servers see it themselves
# and take it up one after another without closing (homepage/server.py libraries_replaced).
if [ -d /etc/needrestart/conf.d ]; then
  printf '%s\n' '# deploy/tune.sh (Home Page)' '$nrconf{override_rc}->{qr(^homepage)} = 0;' > /etc/needrestart/conf.d/90-sites.conf
fi

# snapd refreshes snaps (and itself) whenever it likes, 4 times a day, each a few minutes at full CPU: once
# a week, Sunday 03:00-04:00 JST (the VM's clock is UTC). The Oracle agent stays held as it was.
if command -v snap >/dev/null 2>&1 && [ "$(snap get system refresh.timer 2>/dev/null)" != "sat,18:00-19:00" ]; then
  snap set system refresh.timer=sat,18:00-19:00 && echo "snap の更新: 週 1 回（日曜 03:00 JST）"
fi
exit 0
