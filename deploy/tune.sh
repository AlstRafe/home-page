#!/usr/bin/env bash
# Kernel settings for the 1 GB, 1/8-OCPU VM (root; sites-tune.service at every boot, and setup.sh --sync
# when this file changes). Each setting is tried on its own: one the kernel lacks is skipped, never fatal.
#
# - zswap: pages bound for swap are first compressed in RAM (zstd, at most 25 % of it). The swap file is
#   on a network block volume; the server's idle memory goes there, and reading it back was what made
#   the sites stall for seconds (2026-11-29). page-cluster 0: no readahead of 8 swap pages at a time.
# - MGLRU min_ttl_ms: when the working set of the last second cannot stay in memory, the kernel kills
#   (the OOM killer: VAL Tracker's process first, OOMScoreAdjust) instead of thrashing for minutes.
# - min_free_kbytes 16 MB and each service's MemoryHigh/MemoryMax (deploy/systemd): a site that grows is
#   killed and restarted alone; the VM itself keeps answering (2026-12-02 it hung for two days).
# - TCP: BBR + fq (faster on lossy mobile links), no slow start again after a pause on a kept-open
#   connection, a longer accept queue.
# - journald: at most 200 MB on disk (was 656 MB), fewer writes to the slow disk.
# - Services a cloud VM without modems, USB disks, firmware updates or NFS never needs (masked, so D-Bus
#   does not start them again; `systemctl unmask` undoes it). Not multipathd/iscsid: the boot volume may use them.
set -uo pipefail

put() {  # put FILE VALUE: write it when the file exists and differs
  local file="$1" value="$2"
  [ -w "$file" ] || return 0
  [ "$(cat "$file" 2>/dev/null)" = "$value" ] && return 0
  echo "$value" > "$file" 2>/dev/null && echo "$file = $value" || echo "$file: 書けませんでした（$value）"
}

modprobe -q tcp_bbr 2>/dev/null || true
modprobe -q zstd 2>/dev/null || true
put /sys/module/zswap/parameters/compressor zstd
put /sys/module/zswap/parameters/zpool zsmalloc
put /sys/module/zswap/parameters/max_pool_percent 25
put /sys/module/zswap/parameters/enabled Y
put /sys/kernel/mm/lru_gen/enabled y
put /sys/kernel/mm/lru_gen/min_ttl_ms 1000

cat > /etc/sysctl.d/90-sites.conf <<'CONF'
# deploy/tune.sh (Home Page) — do not edit here
vm.page-cluster = 0
vm.swappiness = 100
# The kernel's own reserve (it was 2.4 MB): with too little free memory, reclaim itself stalls and the
# VM stopped answering for two days (2026-12-02). 16 MB of 952 is left free for that.
vm.min_free_kbytes = 16384
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr
net.ipv4.tcp_slow_start_after_idle = 0
net.ipv4.tcp_fastopen = 3
net.core.somaxconn = 1024
net.ipv4.tcp_max_syn_backlog = 1024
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
  motd-news.timer; do
  if [ "$(systemctl is-enabled "$unit" 2>/dev/null)" != "masked" ] && systemctl cat "$unit" >/dev/null 2>&1; then
    systemctl disable --now "$unit" >/dev/null 2>&1
    systemctl mask "$unit" >/dev/null 2>&1 && echo "$unit を止めました"
  fi
done
# snapd refreshes snaps (and itself) whenever it likes, 4 times a day, each a few minutes at full CPU: once
# a week, Sunday 03:00-04:00 JST (the VM's clock is UTC). The Oracle agent stays held as it was.
if command -v snap >/dev/null 2>&1 && [ "$(snap get system refresh.timer 2>/dev/null)" != "sat,18:00-19:00" ]; then
  snap set system refresh.timer=sat,18:00-19:00 && echo "snap の更新: 週 1 回（日曜 03:00 JST）"
fi
exit 0
