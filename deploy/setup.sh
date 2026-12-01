#!/usr/bin/env bash
# Sets this Linux server up as the server of the sites: Home Page (the site list and the server
# itself), News Site under /news, Infra Game (CoreLab) under /infra and VAL Tracker under /val, each
# cloned from its GitHub repository, served on https://<this machine>.<tailnet>.ts.net/ through
# Tailscale Funnel, or straight from this machine on its own DuckDNS name (--direct).
#
#   sudo bash setup.sh                  first time, and again after adding the deploy keys it prints
#   sudo bash setup.sh --repos          after a repository was added to repos(): makes its deploy key and
#                                       prints it; once it is registered, again to clone it and load it (--sync
#                                       does the same every minute and shows the key on the site list's owner part)
#   sudo bash setup.sh --import FILE    take in News Site's data from the PC (made by migrate.py)
#   sudo bash setup.sh --units          reinstall the systemd units only (update.sh does this when deploy/ changed)
#   sudo bash setup.sh --funnel         publish port 5000 again (after the machine was renamed)
#   sudo bash setup.sh --direct NAME    serve https://NAME.duckdns.org/ from here too (Caddy); sites.toml [server]
#                                       public names it for the server, moved_to sends the Funnel name's pages there
#   sudo bash setup.sh --owner [off]    set (or drop) the password the owner signs in with at /owner, to get
#                                       everything under the public names too (homepage/owner.py)
#   sudo bash setup.sh --sync           what update.sh runs after pulling (units, packages, VERSION as needed)
#
# Safe to run again: whatever is in place already is kept. Ubuntu 22.04 or newer.
# Layout (the same relative places as on the PC, so sites.toml works as it is):
#   /srv/sites/Home Page   /srv/sites/News Site/work/app   /srv/sites/Infra Game   /srv/sites/VALORANT-Project
#   /srv/sites/venv (Python packages)   /srv/sites/state   /srv/sites/backup
set -euo pipefail

OWNER="${OWNER:-AlstRafe}"
ROOT=/srv/sites
ACCOUNT=sites
VENV="$ROOT/venv"
STATE="$ROOT/state"
PORT=5000
DIRECT=/etc/sites  # --direct: the DuckDNS name and its token (root only)
NOTES="$ROOT/Home Page/instance/owner-notes"  # shown to the owner on the site list (homepage: Portal.owner_notes)
PACKAGES=("waitress>=3.0,<4" "keyrings.alt>=5,<6")
# Set when the running server has to start again to load what was put in place (reload_server).
LOAD_AGAIN=""
export PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring

# GitHub repository <TAB> folder under /srv/sites (the same list is in update.sh)
repos() {
  printf '%s\t%s\n' home-page "Home Page" news-site "News Site/work/app" infra-game "Infra Game" \
    valorant-project "VALORANT-Project"
}

as_site() { runuser -u "$ACCOUNT" -- env HOME="$ROOT" PYTHON_KEYRING_BACKEND="$PYTHON_KEYRING_BACKEND" "$@" </dev/null; }
say() { printf '\n== %s\n' "$*"; }

pick_python() {
  local candidate
  for candidate in python3.13 python3.12 python3.11 python3; do
    if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys, venv; sys.exit(sys.version_info < (3, 11))' 2>/dev/null \
       && "$candidate" -c 'import ensurepip' 2>/dev/null; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

install_packages() {
  say "パッケージ"
  export DEBIAN_FRONTEND=noninteractive
  apt-get -o DPkg::Lock::Timeout=600 update -q
  apt-get -o DPkg::Lock::Timeout=600 install -y -q git curl ca-certificates python3 python3-venv
  if ! pick_python >/dev/null; then  # Ubuntu 22.04: Python 3.10 only by default
    apt-get -o DPkg::Lock::Timeout=600 install -y -q python3.11 python3.11-venv
  fi
  if ! command -v tailscale >/dev/null; then
    curl -fsSL https://tailscale.com/install.sh | sh
  fi
}

# A small VM (the 1 GB VM.Standard.E2.1.Micro) gets 2 GB of swap: installing the packages, the server
# and an hourly collection at once would not fit in its memory otherwise.
add_swap() {
  local memory
  memory="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)"
  if [ "${memory:-0}" -lt 3000000 ] && [ -z "$(swapon --show --noheadings)" ]; then
    say "スワップ（メモリが少ないので 2 GB）"
    [ -f /swapfile ] || { fallocate -l 2G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none; }
    chmod 600 /swapfile
    mkswap -q /swapfile
    swapon /swapfile
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  fi
}

make_account() {
  if ! id "$ACCOUNT" >/dev/null 2>&1; then
    useradd --system --home-dir "$ROOT" --shell /usr/sbin/nologin "$ACCOUNT"
  fi
  install -d -o "$ACCOUNT" -g "$ACCOUNT" -m 700 "$ROOT" "$ROOT/.ssh" "$STATE" "$ROOT/backup"
}

# One read-only deploy key per repository (GitHub accepts a key for one repository only).
make_keys() {
  local name dir config="$ROOT/.ssh/config"
  : > "$config.new"
  while IFS=$'\t' read -r name dir; do
    [ -f "$ROOT/.ssh/deploy_$name" ] || as_site ssh-keygen -q -t ed25519 -N "" -C "sites-server $name" -f "$ROOT/.ssh/deploy_$name"
    printf 'Host github-%s\n  HostName github.com\n  User git\n  IdentityFile %s\n  IdentitiesOnly yes\n  StrictHostKeyChecking accept-new\n\n' \
      "$name" "$ROOT/.ssh/deploy_$name" >> "$config.new"
  done < <(repos)
  if cmp -s "$config.new" "$config"; then
    rm -f "$config.new"
    return 0
  fi
  mv "$config.new" "$config"
  chown "$ACCOUNT:$ACCOUNT" "$config"
  chmod 600 "$config"
}

# Clones one repository. 1: GitHub does not take its deploy key (not registered yet); 2: the clone failed.
clone_repo() {
  local name="$1" dir="$2"
  as_site timeout 30 git ls-remote -q "git@github-$name:$OWNER/$name.git" HEAD >/dev/null 2>&1 || return 1
  install -d -o "$ACCOUNT" -g "$ACCOUNT" "$(dirname "$ROOT/$dir")" || return 2
  as_site git clone -q -b master "git@github-$name:$OWNER/$name.git" "$ROOT/$dir" || return 2
  rm -f "$NOTES/deploy-key-$name.txt"
  echo "$dir: 取得しました"
  LOAD_AGAIN=1
}

# The key to register, on the site list for the owner (signed in at /owner), so that a phone will do.
leave_key_note() {
  local name="$1" dir="$2" file="$NOTES/deploy-key-$1.txt"
  [ -d "$ROOT/Home Page/.git" ] || return 0  # the very first setup: the list itself is not here yet
  as_site mkdir -p "$NOTES"
  as_site sh -c 'f="$1"; shift; printf "%s\n" "$@" > "$f.tmp"; if cmp -s "$f.tmp" "$f"; then rm -f "$f.tmp"; else mv "$f.tmp" "$f"; fi' \
    - "$file" \
    "$dir（GitHub の $name）をまだ取得できません。下のページで、その下の鍵を Deploy key として登録してください（Title は sites-server、Allow write access は付けない）。登録すると 1 分ほどでサーバーが取得して読み込み、この欄は消えます。" \
    "https://github.com/$OWNER/$name/settings/keys/new" \
    "$(cat "$ROOT/.ssh/deploy_$name.pub")"
}

clone_repos() {
  say "GitHub のリポジトリ（$OWNER）"
  local name dir status missing=()
  while IFS=$'\t' read -r name dir; do
    if [ -d "$ROOT/$dir/.git" ]; then
      echo "$dir: あり"
      continue
    fi
    status=0
    clone_repo "$name" "$dir" || status=$?
    if [ "$status" = 1 ]; then
      missing+=("$name")
      leave_key_note "$name" "$dir"
    elif [ "$status" != 0 ]; then
      echo "$dir: 取得できませんでした" >&2
      exit 1
    fi
  done < <(repos)
  if [ ${#missing[@]} -gt 0 ]; then
    echo
    echo "次のリポジトリを読めません。GitHub の各ページで、下の鍵を Deploy key として登録してください"
    echo "（Title は sites-server、「Allow write access」は付けない）。登録したらもう一度このスクリプトを実行します。"
    for name in "${missing[@]}"; do
      echo
      echo "[$name] https://github.com/$OWNER/$name/settings/keys/new"
      cat "$ROOT/.ssh/deploy_$name.pub"
    done
    exit 3
  fi
}

# Every minute (update.sh): a repository added to repos() gets its deploy key, and is cloned as soon as GitHub
# takes the key; until then the site list shows the owner the key to register (leave_key_note).
fetch_new_repos() {
  local name dir status
  while IFS=$'\t' read -r name dir; do
    if [ -d "$ROOT/$dir/.git" ]; then
      continue
    fi
    [ -f "$ROOT/.ssh/deploy_$name" ] || make_keys
    status=0
    clone_repo "$name" "$dir" || status=$?
    if [ "$status" = 1 ]; then
      leave_key_note "$name" "$dir"
    elif [ "$status" != 0 ]; then
      echo "$dir: 取得できませんでした（次の回にもう一度）"
    fi
  done < <(repos)
}

# The requirements.txt of each repository cloned here that has one: the Python sites (News Site, VAL Tracker).
requirement_files() {
  local name dir
  while IFS=$'\t' read -r name dir; do
    if [ -f "$ROOT/$dir/requirements.txt" ]; then
      printf '%s\n' "$ROOT/$dir/requirements.txt"
    fi
  done < <(repos)
}

requirements_stamp() {
  local files=()
  mapfile -t files < <(requirement_files)
  { printf '%s\n' "${PACKAGES[@]}"; [ ${#files[@]} -eq 0 ] || cat "${files[@]}"; } | sha256sum | cut -d' ' -f1
}

# Every minute (update.sh): nothing but a checksum while the venv and the packages are in place.
install_python_packages() {
  local stamp file files=() wanted=()
  stamp="$(requirements_stamp)"
  if [ -x "$VENV/bin/python" ] && [ "$(cat "$STATE/requirements" 2>/dev/null)" = "$stamp" ]; then
    return 0
  fi
  if [ ! -x "$VENV/bin/python" ]; then
    as_site "$(pick_python)" -m venv "$VENV"
  fi
  if [ "$(cat "$STATE/requirements" 2>/dev/null)" != "$stamp" ]; then
    say "Python のパッケージ"
    as_site "$VENV/bin/python" -m pip install -q --upgrade pip
    mapfile -t files < <(requirement_files)
    for file in "${files[@]}"; do
      wanted+=(-r "$file")
    done
    as_site "$VENV/bin/python" -m pip install -q "${PACKAGES[@]}" "${wanted[@]}"
    echo "$stamp" > "$STATE/requirements"
    "$VENV/bin/python" --version
    LOAD_AGAIN=1
  fi
}

# The server loads the Python sites and their packages once, at its start (a site's new commit restarts it by
# itself, possibly before its new packages are in): after a new repository or new packages, start it again.
reload_server() {
  if [ -n "$LOAD_AGAIN" ] && systemctl is-active --quiet homepage.service; then
    systemctl restart homepage.service homepage-news.service homepage-val.service
    echo "サーバーを再起動しました（新しいリポジトリかパッケージを読み込むため）"
  fi
  LOAD_AGAIN=""
}

# News Site's VERSION (ignored by git) names the commit being served; the server restarts into
# the new code when it changes (homepage/server.py).
write_version() {
  local app="$ROOT/News Site/work/app" version
  [ -d "$app/.git" ] || return 0  # not cloned yet (its deploy key is not registered): nothing to name
  version="$(as_site git -C "$app" log -1 --format='git %h %cI')"
  if [ "$(cat "$app/VERSION" 2>/dev/null)" != "$version" ]; then
    as_site sh -c 'printf "%s\n" "$1" > "$2.tmp" && mv "$2.tmp" "$2"' - "$version" "$app/VERSION"
    echo "News Site: $version"
  fi
}

units_stamp() {
  cat "$ROOT/Home Page/deploy/systemd/"* | sha256sum | cut -d' ' -f1
}

keepalive_stamp() {
  sha256sum "$ROOT/Home Page/deploy/keepalive.py" | cut -d' ' -f1
}

install_units() {
  say "常駐の設定（systemd）"
  local unit
  for unit in "$ROOT/Home Page/deploy/systemd/"*; do
    install -m 644 "$unit" /etc/systemd/system/
  done
  systemctl daemon-reload
  systemctl enable --now homepage.service homepage-news.service homepage-val.service sites-keepalive.service \
    sites-update.timer news-collector.timer sites-backup.timer sites-duckdns.timer sites-diag.timer sites-watchdog.timer sites-tune.service
  units_stamp > "$STATE/units"
}

# What update.sh runs every minute after pulling: each step only when what it depends on changed,
# so a step that failed (PyPI unreachable, say) is simply tried again a minute later. VERSION is
# written last: the server restarts into the new News Site only once its packages are in place.
sync_changes() {
  if [ "$(cat "$STATE/units" 2>/dev/null)" != "$(units_stamp)" ]; then
    # Only the services whose own unit changed start again (a new timer must not take the sites down).
    local unit restart=()
    for unit in homepage.service homepage-news.service homepage-val.service sites-keepalive.service; do
      cmp -s "$ROOT/Home Page/deploy/systemd/$unit" "/etc/systemd/system/$unit" || restart+=("$unit")
    done
    install_units
    [ ${#restart[@]} -eq 0 ] || systemctl try-restart "${restart[@]}"
    systemctl stop --no-block sites-diag.service  # a run that hung (before its timeout existed) ends; the timer goes on
  fi
  if [ "$(cat "$STATE/tune" 2>/dev/null)" != "$(sha256sum "$ROOT/Home Page/deploy/tune.sh" | cut -d' ' -f1)" ]; then
    bash "$ROOT/Home Page/deploy/tune.sh" && sha256sum "$ROOT/Home Page/deploy/tune.sh" | cut -d' ' -f1 > "$STATE/tune"
  fi
  if [ "$(cat "$STATE/keepalive" 2>/dev/null)" != "$(keepalive_stamp)" ]; then
    systemctl try-restart sites-keepalive.service  # runs the new keepalive.py; the server is left alone
    keepalive_stamp > "$STATE/keepalive"
  fi
  fetch_new_repos
  install_python_packages
  write_version
  reload_server
  if [ -f "$DIRECT/duckdns" ] && render_caddyfile; then
    systemctl reload caddy || systemctl restart caddy
  fi
}

direct_domain() {
  sed -n 's/^DOMAIN=//p' "$DIRECT/duckdns" 2>/dev/null | head -n 1
}

# The address Caddy listens on: the one the default route leaves from (the VM's own, not tailscale0's).
own_address() {
  ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1
}

# /etc/caddy/Caddyfile from deploy/Caddyfile. Succeeds only when that changed the file. A file Caddy
# would not take is never put in place: the running Caddy keeps the old one (a restart with a broken
# file would stop every site).
render_caddyfile() {
  local name bind said target=/etc/caddy/Caddyfile
  name="$(direct_domain).duckdns.org"
  bind="$(own_address)"
  [ -n "$bind" ] || { echo "この VM のアドレスが分かりません" >&2; return 1; }
  sed -e "s/@NAME@/$name/g" -e "s/@BIND@/$bind/g" "$ROOT/Home Page/deploy/Caddyfile" > "$target.new"
  if cmp -s "$target.new" "$target"; then
    rm -f "$target.new"
    return 1
  fi
  if ! said="$(caddy validate --adapter caddyfile --config "$target.new" 2>&1)"; then
    echo "deploy/Caddyfile を Caddy が受け付けないので、今の設定のままにします: ${said: -300}" >&2
    rm -f "$target.new"
    return 1
  fi
  mv "$target.new" "$target"
}

# Oracle's Ubuntu images let in port 22 only (iptables, saved in /etc/iptables/rules.v4): 80 (the
# certificate's check, then a redirect) and 443 go next to it, now and after a reboot.
open_web_ports() {
  local port at rules=/etc/iptables/rules.v4
  for port in 80 443; do
    if ! iptables -C INPUT -p tcp -m state --state NEW -m tcp --dport "$port" -j ACCEPT 2>/dev/null; then
      at="$(iptables -L INPUT -n --line-numbers | awk '/dpt:22( |$)/ {print $1 + 1; exit}')"
      iptables -I INPUT "${at:-1}" -p tcp -m state --state NEW -m tcp --dport "$port" -j ACCEPT
    fi
    if [ -f "$rules" ] && ! grep -q -- "--dport $port -j ACCEPT" "$rules"; then
      sed -i "/--dport 22 -j ACCEPT/a -A INPUT -p tcp -m state --state NEW -m tcp --dport $port -j ACCEPT" "$rules"
    fi
  done
}

direct() {
  local name="${1%.duckdns.org}" token="${DUCKDNS_TOKEN:-}" domain address _
  name="${name,,}"
  [[ "$name" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ ]] || { echo "DuckDNS のサブドメイン名を指定してください（例: --direct haruxera）" >&2; exit 2; }
  domain="$name.duckdns.org"
  say "直接配信: https://$domain/"
  install -d -m 700 "$DIRECT"
  if [ -z "$token" ] && [ "$(direct_domain)" = "$name" ]; then
    token="$(sed -n 's/^TOKEN=//p' "$DIRECT/duckdns")"
  fi
  if [ -z "$token" ]; then
    read -rsp "DuckDNS の token（duckdns.org の画面上部。貼っても表示されません）: " token
    echo
  fi
  [[ "$token" =~ ^[A-Za-z0-9-]+$ ]] || { echo "token の形が違います" >&2; exit 2; }
  printf 'DOMAIN=%s\nTOKEN=%s\n' "$name" "$token" > "$DIRECT/duckdns.new"
  chmod 600 "$DIRECT/duckdns.new"
  mv "$DIRECT/duckdns.new" "$DIRECT/duckdns"
  bash "$ROOT/Home Page/deploy/duckdns.sh"
  address="$(curl -fsS -4 -m 10 https://ifconfig.me || true)"
  echo "DuckDNS: $domain -> ${address:-この VM}"

  export DEBIAN_FRONTEND=noninteractive
  command -v caddy >/dev/null || apt-get -o DPkg::Lock::Timeout=600 install -y -q caddy
  render_caddyfile || true
  open_web_ports
  systemctl enable caddy >/dev/null 2>&1
  systemctl restart caddy

  echo "証明書を取っています（Oracle のセキュリティ・リストで 80 と 443 が開いていること）…"
  for _ in $(seq 60); do
    # Any answer over verified TLS means Caddy has the certificate (Let's Encrypt reached this VM).
    if curl -s -o /dev/null -m 10 --resolve "$domain:443:$(own_address)" "https://$domain/robots.txt"; then
      break
    fi
    sleep 5
  done
  if ! curl -s -o /dev/null -m 10 --resolve "$domain:443:$(own_address)" "https://$domain/robots.txt"; then
    echo "証明書が取れませんでした。Oracle のセキュリティ・リストに 80 と 443（TCP、0.0.0.0/0）を足してから" \
      "もう一度どうぞ。今までの Funnel のアドレスはそのまま動いています。記録: journalctl -u caddy -n 30" >&2
    exit 1
  fi
  if [ "$(curl -s -o /dev/null -w '%{http_code}' -m 10 --resolve "$domain:443:$(own_address)" "https://$domain/news/")" = 200 ]; then
    echo "公開アドレス: https://$domain/"
  else
    echo "証明書は取れました。サーバーがこの名前に答えるのは、sites.toml の [server] public に $domain が入ってからです。"
  fi
}

# 持ち主のログイン: the password is read here (never an argument, so never in ps) and handed to the
# server's account, which keeps only its scrypt hash in $STATE/owner.json; the server sees a new one at once.
owner_password() {
  local password again
  if [ "${1:-}" = off ]; then
    runuser -u "$ACCOUNT" -- env -C "$ROOT/Home Page" "$VENV/bin/python" -m homepage.owner --off
    return
  fi
  read -rsp "持ち主のログインのパスワード（10文字以上。入力は表示されません）: " password
  echo
  read -rsp "もう一度: " again
  echo
  [ "$password" = "$again" ] || { echo "2回の入力が違います。もう一度どうぞ。" >&2; exit 2; }
  printf '%s\n' "$password" | runuser -u "$ACCOUNT" -- env -C "$ROOT/Home Page" "$VENV/bin/python" -m homepage.owner --stdin
  if [ -n "$(direct_domain)" ]; then
    echo "ログインするページ: https://$(direct_domain).duckdns.org/owner"
  fi
}

public_name() {
  tailscale status --json 2>/dev/null | "$VENV/bin/python" -c \
    'import json, sys; print((json.load(sys.stdin).get("Self") or {}).get("DNSName", "").rstrip("."))' 2>/dev/null || true
}

# Whether this machine is open to the internet through Funnel, not only to the tailnet.
funnel_on() {
  tailscale serve status --json 2>/dev/null | "$VENV/bin/python" -c \
    'import json, sys; sys.exit(0 if any((json.load(sys.stdin).get("AllowFunnel") or {}).values()) else 1)' 2>/dev/null
}

publish() {
  say "公開（Tailscale Funnel）"
  if ! tailscale status >/dev/null 2>&1; then
    echo "Tailscale にまだ参加していません。sudo tailscale up --ssh を実行してから --funnel でもう一度どうぞ。" >&2
    return 1
  fi
  tailscale funnel reset >/dev/null 2>&1 || true  # its settings name the machine: start over after a rename
  timeout 300 tailscale funnel --bg "$PORT" || true
  if funnel_on; then
    echo "公開アドレス: https://$(public_name)/"
  else
    echo "Funnel を有効にできませんでした（今は Tailscale の中からしか開けません）。表示された URL か、" \
      "Tailscale 管理画面の Access controls で Funnel を許可してから、" \
      "sudo bash \"$ROOT/Home Page/deploy/setup.sh\" --funnel でもう一度どうぞ。" >&2
    return 1
  fi
}

import_data() {
  local file="$1"
  [ -f "$file" ] || { echo "$file がありません" >&2; exit 1; }
  say "News Site のデータを取り込みます"
  local staged="$STATE/import.tar.gz"
  install -o "$ACCOUNT" -g "$ACCOUNT" -m 600 "$file" "$staged"
  rm -f "$file"
  systemctl stop news-collector.timer homepage.service homepage-news.service
  systemctl stop news-collector.service 2>/dev/null || true
  as_site "$VENV/bin/python" "$ROOT/Home Page/deploy/import_news_data.py" "$staged" "$ROOT/News Site/work/app" "$ROOT/backup"
  rm -f "$staged"
  systemctl start homepage.service homepage-news.service news-collector.timer
}

wait_until_answering() {
  local _
  for _ in $(seq 60); do
    if curl -fs -o /dev/null "http://127.0.0.1:$PORT/news/"; then
      echo "サーバーが答えています: http://127.0.0.1:$PORT/"
      return 0
    fi
    sleep 2
  done
  echo "サーバーが答えません。journalctl -u homepage -n 50 を見てください。" >&2
  return 1
}

main() {
  [ "$(id -u)" = 0 ] || { echo "sudo bash $0 で実行してください" >&2; exit 1; }
  case "${1:-}" in
    --units) install_units; return ;;
    --repos) make_keys; clone_repos; install_python_packages; reload_server; return ;;
    --funnel) publish; return ;;
    --direct) direct "${2:-}"; return ;;
    --owner) owner_password "${2:-}"; return ;;
    --sync) sync_changes; return ;;
    --import) import_data "${2:?取り込むファイルを指定してください}"; wait_until_answering; return ;;
    "") ;;
    *) echo "使い方: sudo bash setup.sh [--repos | --import FILE | --units | --funnel | --direct NAME | --owner [off] | --sync]" >&2; exit 2 ;;
  esac
  install_packages
  add_swap
  make_account
  make_keys
  clone_repos
  say "Python の環境"
  install_python_packages
  write_version
  reload_server  # a run again on a machine that serves already; the first time, install_units starts it
  install_units
  wait_until_answering
  publish
  say "完了"
  echo "push は1分以内にここへ反映されます（sites-update.timer）。記録: journalctl -u homepage -u sites-update -u news-collector"
}

main "$@"
