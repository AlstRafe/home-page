#!/usr/bin/env bash
# Sets this Linux server up as the server of the sites: Home Page (the site list and the server
# itself), News Site under /news, Infra Game (CoreLab) under /infra, VAL Tracker under /val and Y2 Converter
# under /y2, each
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
#   /srv/sites/y2-converter   /srv/sites/ffmpeg (Y2 Converter's ffmpeg and ffprobe; current -> the newest release)
#   /srv/sites/venv (Python packages; a link to venv-<Python version>)   /srv/sites/python (Python itself)
#   /srv/sites/state   /srv/sites/backup
set -euo pipefail

OWNER="${OWNER:-AlstRafe}"
ROOT=/srv/sites
ACCOUNT=sites
VENV="$ROOT/venv"
STATE="$ROOT/state"
PORT=5000
DIRECT=/etc/sites  # --direct: the DuckDNS name and its token (root only)
NOTES="$ROOT/Home Page/instance/owner-notes"  # shown to the owner on the site list (homepage: Portal.owner_notes)
PACKAGES=("waitress>=3.0.2,<4" "keyrings.alt>=5.0.2,<6")
# Every part is the newest release (owner's rule, 2026-12-14; versions table in docs/CONVENTIONS.md).
# Python is not Ubuntu's (24.04 has 3.12) but Astral's standalone CPython, put in place by uv: a new
# PYTHON here moves the VM over by itself within minutes of the push (switch_python), with the old
# venv kept to fall back on. Caddy comes from Caddy's own apt repository (Ubuntu's is 2.6.2).
PYTHON=3.15.3
UV=0.13.15
declare -A UV_SHA256=(
  [x86_64]=0bfe1e1319fcf977189b2cae1e39de6525f9412714a580b5c6d209d03e7dceab
  [aarch64]=9c7ffc5ef480251577f6388ef1c09b5d717a61df5b23bdbd03ebf63ee9102767
)
PYTHONS="$ROOT/python"
CADDY=2.11.9
FFMPEG_BUILDS=https://github.com/yt-dlp/FFmpeg-Builds/releases/latest/download
FFMPEG_DAYS=7
# Y2 Converter reaches YouTube through Cloudflare WARP: YouTube refuses this VM's (Oracle's) address with "Sign in to
# confirm you're not a bot". wgcf makes a free WARP account and its WireGuard profile; wireproxy (userspace, no
# root, no network interface) serves it as an HTTP proxy on 127.0.0.1 that only Y2 Converter uses
# (state/y2.env → Y2CONV_PROXY). Pinned releases, checksums checked. `setup.sh --warp off` turns it off.
WGCF=2.3.1
declare -A WGCF_SHA256=(
  [x86_64]=4fb7a136aa470ece11d17949c7db07b040ec9c604742dc8680bcf1889f85d0c8
  [aarch64]=710ab2d8ac145d81a4cf0c11bdb0e05914f77ae2a45f67b87e718d84b4cb7301
)
WIREPROXY=1.1.3
declare -A WIREPROXY_SHA256=(
  [x86_64]=e88c1d090740373fc606c1bafd81d9a5eadc642cce5667616e20e9d7a444f51c
  [aarch64]=370e00bd2167960d1ecd1c3c1439715bbaa94a0a110a2040468670c9af6021b6
)
WARP="$ROOT/warp"
WARP_PROXY=127.0.0.1:40080
# Set when the running server has to start again to load what was put in place (reload_server).
LOAD_AGAIN=""
export PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring

# GitHub repository <TAB> folder under /srv/sites (the same list is in update.sh)
repos() {
  printf '%s\t%s\n' home-page "Home Page" news-site "News Site/work/app" infra-game "Infra Game" \
    valorant-project "VALORANT-Project" y2-converter "y2-converter"
}

# The site processes (homepage/split.py) and where each answers once it is up: "unit<TAB>port/mount/<TAB>folder".
# A site whose repository is not cloned yet has nothing to answer with, so it is not waited for.
SITE_UNITS=(homepage.service homepage-news.service homepage-val.service homepage-y2.service)
site_ports() {
  printf '%s\t%s\t%s\n' homepage.service 5000/ "Home Page" homepage-news.service 5001/news/ "News Site/work/app" \
    homepage-val.service 5002/val/ "VALORANT-Project" homepage-y2.service 5003/y2/ "y2-converter"
}

as_site() { runuser -u "$ACCOUNT" -- env HOME="$ROOT" PYTHON_KEYRING_BACKEND="$PYTHON_KEYRING_BACKEND" "$@" </dev/null; }
say() { printf '\n== %s\n' "$*"; }

# uv itself (a pinned release, its checksum checked): it only downloads and lays out Python.
install_uv() {
  local arch tmp sum
  arch="$(uname -m)"
  if [ "$("$PYTHONS/bin/uv" --version 2>/dev/null | cut -d' ' -f2)" = "$UV" ]; then
    return 0
  fi
  sum="${UV_SHA256[$arch]:-}"
  [ -n "$sum" ] || { echo "uv: $arch の版は用意していません" >&2; return 1; }
  tmp="$(mktemp -d)"
  if ! curl -fsSL --max-time 300 -o "$tmp/uv.tar.gz" \
      "https://github.com/astral-sh/uv/releases/download/$UV/uv-$arch-unknown-linux-gnu.tar.gz" ||
    ! echo "$sum  $tmp/uv.tar.gz" | sha256sum -c --quiet; then
    rm -rf "$tmp"
    echo "uv $UV を取得できませんでした（次の回にもう一度）" >&2
    return 1
  fi
  tar -xzf "$tmp/uv.tar.gz" -C "$tmp"
  install -d -m 755 "$PYTHONS/bin"
  install -m 755 "$tmp/uv-$arch-unknown-linux-gnu/uv" "$PYTHONS/bin/uv"
  rm -rf "$tmp"
}

# The Python the sites run on (PYTHON), under $PYTHONS; $PYTHONS/python3 points at it (the units that
# run outside the venv use that link). Prints the interpreter's path.
install_python() {
  local python
  python="$PYTHONS/cpython-$PYTHON-linux-$(uname -m)-gnu/bin/python3"
  if ! "$python" -c 'import ensurepip, sqlite3, ssl, venv' 2>/dev/null; then
    install_uv || return 1
    say "Python $PYTHON" >&2
    UV_PYTHON_INSTALL_DIR="$PYTHONS" UV_CACHE_DIR="$PYTHONS/.cache" UV_NO_CONFIG=1 \
      "$PYTHONS/bin/uv" python install --no-bin --force "$PYTHON" >&2 || return 1
    rm -rf "$PYTHONS/.cache"
    "$python" -c 'import ensurepip, sqlite3, ssl, venv' || return 1
  fi
  ln -sfn "$python" "$PYTHONS/python3.new" && mv -Tf "$PYTHONS/python3.new" "$PYTHONS/python3"
  printf '%s\n' "$python"
}

install_packages() {
  say "パッケージ"
  export DEBIAN_FRONTEND=noninteractive
  apt-get -o DPkg::Lock::Timeout=600 update -q
  apt-get -o DPkg::Lock::Timeout=600 install -y -q git curl ca-certificates gnupg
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

# Clones one repository: with its deploy key, or over HTTPS when the repository is public (all of them since
# 2026-11-16, so a new one needs no key). 1: GitHub gives it neither way (no key registered, not public, or no
# master yet); 2: the clone failed.
clone_repo() {
  local name="$1" dir="$2" url="git@github-$1:$OWNER/$1.git"
  if ! as_site timeout 30 git ls-remote -q --exit-code "$url" refs/heads/master >/dev/null 2>&1; then
    url="https://github.com/$OWNER/$name.git"
    as_site timeout 30 git ls-remote -q --exit-code "$url" refs/heads/master >/dev/null 2>&1 || return 1
  fi
  install -d -o "$ACCOUNT" -g "$ACCOUNT" "$(dirname "$ROOT/$dir")" || return 2
  as_site git clone -q -b master "$url" "$ROOT/$dir" || return 2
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
  { printf '%s\n' "$PYTHON" "${PACKAGES[@]}"; [ ${#files[@]} -eq 0 ] || cat "${files[@]}"; } | sha256sum | cut -d' ' -f1
}

# Every package of every site into a venv (pip as the sites account).
fill_venv() {
  local venv="$1" file files=() wanted=()
  mapfile -t files < <(requirement_files)
  for file in "${files[@]}"; do
    wanted+=(-r "$file")
  done
  as_site "$venv/bin/python" -m pip install -q --upgrade pip &&
    as_site "$venv/bin/python" -m pip install -q --upgrade "${PACKAGES[@]}" "${wanted[@]}"
}

# Each server process answers on its own port (homepage/split.py): the portal, News Site, VAL Tracker, Y2 Converter.
servers_answer() {
  local _ _unit path dir
  for _ in $(seq 100); do
    sleep 3
    while IFS=$'\t' read -r _unit path dir; do
      [ -d "$ROOT/$dir/.git" ] || continue
      curl -fs -o /dev/null -m 60 "http://127.0.0.1:$path" || continue 2
    done < <(site_ports)
    return 0
  done
  return 1
}

# A venv on PYTHON is built next to the one serving, filled, swapped in (venv is a link) and the servers
# restarted on it. If they do not all answer within ~5 minutes the old venv comes back, and this Python
# is not tried again until PYTHON changes ($STATE/python-failed says why; diag.py shows it). A run cut
# off while it waits ($STATE/python-switching names the old venv) is checked again by the next one.
switch_python() {
  local python new="$ROOT/venv-$PYTHON" old dir
  if [ -f "$STATE/python-switching" ]; then
    old="$(cat "$STATE/python-switching")"
  else
    [ "$(readlink -f "$VENV" 2>/dev/null)" != "$new" ] || return 0
    [ "$(head -n 1 "$STATE/python-failed" 2>/dev/null)" != "$PYTHON" ] || return 1
    python="$(install_python)" || return 1
    say "Python $PYTHON の venv"
    rm -rf "$new"
    if ! as_site "$python" -m venv "$new" || ! fill_venv "$new"; then
      rm -rf "$new"
      echo "venv を作れませんでした（次の回にもう一度）" >&2
      return 1
    fi
    old="$(readlink -f "$VENV" 2>/dev/null || true)"
    if [ -d "$VENV" ] && [ ! -L "$VENV" ]; then  # the first switch: the venv made with Ubuntu's Python
      mv -T "$VENV" "$ROOT/venv-system"
      old="$ROOT/venv-system"
    fi
    echo "$old" > "$STATE/python-switching"
    ln -sfn "venv-$PYTHON" "$ROOT/venv.new" && mv -Tf "$ROOT/venv.new" "$VENV"
    requirements_stamp > "$STATE/requirements"
    if ! systemctl is-active --quiet homepage.service; then  # the first setup: install_units starts it
      rm -f "$STATE/python-switching"
      return 0
    fi
    systemctl restart "${SITE_UNITS[@]}" sites-keepalive.service
  fi
  if servers_answer; then
    echo "Python $PYTHON に切り替えました（前の venv: ${old:-なし}）"
    for dir in "$ROOT"/venv-*; do  # the one before is kept to go back to by hand; older ones go
      [ "$dir" = "$new" ] || [ "$dir" = "$old" ] || rm -rf "$dir"
    done
    rm -f "$STATE/python-failed" "$STATE/python-switching"
    return 0
  fi
  {
    printf '%s\nPython %s で答えないサーバーがあるので %s に戻しました\n' "$PYTHON" "$PYTHON" "$old"
    journalctl -u homepage -u homepage-news -u homepage-val -u homepage-y2 -n 40 --no-pager -o cat 2>/dev/null
  } > "$STATE/python-failed"
  if [ -n "$old" ] && [ -d "$old" ]; then
    ln -sfn "$(basename "$old")" "$ROOT/venv.new" && mv -Tf "$ROOT/venv.new" "$VENV"
    rm -f "$STATE/requirements"
    systemctl restart "${SITE_UNITS[@]}" sites-keepalive.service
    rm -rf "$new"
  fi
  rm -f "$STATE/python-switching"
  return 1
}

# Every minute (update.sh): nothing but a checksum while the venv and the packages are in place.
install_python_packages() {
  if switch_python; then
    [ "$(cat "$STATE/requirements" 2>/dev/null)" != "$(requirements_stamp)" ] || return 0
  fi
  [ -x "$VENV/bin/python" ] || return 1
  if [ "$(cat "$STATE/requirements" 2>/dev/null)" != "$(requirements_stamp)" ]; then
    say "Python のパッケージ"
    fill_venv "$VENV" || return 1
    requirements_stamp > "$STATE/requirements"
    "$VENV/bin/python" --version
    LOAD_AGAIN=1
  fi
}

# The server loads the Python sites and their packages once, at its start (a site's new commit restarts it by
# itself, possibly before its new packages are in): after a new repository or new packages, start it again.
reload_server() {
  if [ -n "$LOAD_AGAIN" ] && systemctl is-active --quiet homepage.service; then
    systemctl restart "${SITE_UNITS[@]}"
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
  systemctl enable --now "${SITE_UNITS[@]}" sites-keepalive.service \
    sites-update.timer news-collector.timer sites-backup.timer sites-duckdns.timer sites-diag.timer sites-watchdog.timer sites-tune.service
  units_stamp > "$STATE/units"
}

# What update.sh runs every minute after pulling: each step only when what it depends on changed,
# so a step that failed (PyPI unreachable, say) is simply tried again a minute later. VERSION is
# written last: the server restarts into the new News Site only once its packages are in place.
sync_changes() {
  install_python >/dev/null || true  # before the units: sites-watchdog and sites-diag run on it
  if [ "$(cat "$STATE/units" 2>/dev/null)" != "$(units_stamp)" ]; then
    # Only the services whose own unit changed start again (a new timer must not take the sites down).
    local unit restart=()
    for unit in "${SITE_UNITS[@]}" sites-keepalive.service; do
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
  upgrade_caddy || true
  install_ffmpeg || true
  install_warp || true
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

# Caddy's own apt repository (signed with its key), read now.
caddy_repo() {
  local key=/usr/share/keyrings/caddy-stable-archive-keyring.gpg list=/etc/apt/sources.list.d/caddy-stable.list
  if [ ! -s "$key" ]; then
    curl -fsSL --max-time 60 https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --batch --yes --dearmor -o "$key.new" &&
      mv "$key.new" "$key" || { rm -f "$key.new"; return 1; }
    chmod 644 "$key"
  fi
  curl -fsSL --max-time 60 https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > "$list.new" &&
    mv "$list.new" "$list" || { rm -f "$list.new"; return 1; }
  apt-get -o DPkg::Lock::Timeout=600 update -q -o Dir::Etc::sourcelist="$list" -o Dir::Etc::sourceparts=- \
    -o APT::Get::List-Cleanup=0
}

# Caddy from Caddy's own apt repository, at least CADDY (apt keeps it up to date from then on). After the
# upgrade the public name must still answer over verified TLS; if it does not, the version before comes
# back and this CADDY is not tried again ($STATE/caddy-failed).
upgrade_caddy() {
  local before domain _
  command -v caddy >/dev/null && [ -f "$DIRECT/duckdns" ] || return 0  # not serving directly
  before="$(dpkg-query -W -f='${Version}' caddy 2>/dev/null || true)"
  ! dpkg --compare-versions "${before:-0}" ge "$CADDY" || return 0
  [ "$(head -n 1 "$STATE/caddy-failed" 2>/dev/null)" != "$CADDY" ] || return 0
  say "Caddy $CADDY"
  export DEBIAN_FRONTEND=noninteractive
  caddy_repo || return 1
  apt-get -o DPkg::Lock::Timeout=600 install -y -q -o Dpkg::Options::=--force-confold caddy || return 1
  render_caddyfile || true
  systemctl restart caddy
  domain="$(direct_domain).duckdns.org"
  for _ in $(seq 30); do
    sleep 2
    if curl -fs -o /dev/null -m 10 --resolve "$domain:443:$(own_address)" "https://$domain/robots.txt"; then
      echo "Caddy: $before -> $(dpkg-query -W -f='${Version}' caddy)"
      rm -f "$STATE/caddy-failed"
      return 0
    fi
  done
  {
    printf '%s\nCaddy %s で https://%s/ が答えないので %s に戻しました\n' "$CADDY" "$CADDY" "$domain" "$before"
    journalctl -u caddy -n 30 --no-pager -o cat 2>/dev/null
  } > "$STATE/caddy-failed"
  apt-get -o DPkg::Lock::Timeout=600 install -y -q --allow-downgrades -o Dpkg::Options::=--force-confold "caddy=$before"
  systemctl restart caddy
  return 1
}

# Y2 Converter's ffmpeg and ffprobe: the newest numbered release from yt-dlp's own builds (what yt-dlp is tested
# with; Ubuntu 24.04's apt has 6.1), checked against the release's sha256 list. Looked at once a week; a new
# version goes to $ROOT/ffmpeg/<version> and $ROOT/ffmpeg/current points at it (homepage-y2.service reads it there).
# If there is none yet and GitHub cannot be reached, Ubuntu's apt one is linked as current instead.
install_ffmpeg() {
  local dir="$ROOT/ffmpeg" arch file sum version tmp found old
  [ -d "$ROOT/y2-converter/.git" ] || return 0  # only Y2 Converter uses it
  # Ubuntu's (the fallback) is swapped for the build at the next update; the build is checked weekly
  if [ -x "$dir/current/ffmpeg" ] && [ "$(readlink "$dir/current")" != apt ] &&
    [ -n "$(find "$STATE/ffmpeg" -mtime -"$FFMPEG_DAYS" 2>/dev/null)" ]; then
    return 0
  fi
  case "$(uname -m)" in
    x86_64) arch=linux64 ;;
    aarch64) arch=linuxarm64 ;;
    *) arch="" ;;
  esac
  install -d -m 755 "$dir"
  tmp="$(mktemp -d)"
  if [ -n "$arch" ] && curl -fsSL -m 60 -o "$tmp/sums" "$FFMPEG_BUILDS/checksums.sha256"; then
    # "<sha256>  ffmpeg-master-latest-linux64-gpl.tar.xz": the latest release holds only the master
    # build (the one yt-dlp recommends), so the folder is named by its checksum.
    file="ffmpeg-master-latest-$arch-gpl.tar.xz"
    sum="$(awk -v f="$file" '$2 == f {print $1}' "$tmp/sums")"
    version="${sum:+master-${sum:0:12}}"
    if [ -n "$version" ] && [ ! -x "$dir/$version/ffmpeg" ]; then
      say "ffmpeg $version"
      if curl -fsSL -m 600 -o "$tmp/ffmpeg.tar.xz" "$FFMPEG_BUILDS/$file" &&
        [ "$(sha256sum "$tmp/ffmpeg.tar.xz" | cut -d' ' -f1)" = "$sum" ] &&
        mkdir "$tmp/x" && nice -n 19 tar -xJf "$tmp/ffmpeg.tar.xz" -C "$tmp/x"; then
        found="$(dirname "$(find "$tmp/x" -path '*/bin/ffmpeg' -type f | head -n 1)")"
        if [ -x "$found/ffmpeg" ] && [ -x "$found/ffprobe" ] && "$found/ffmpeg" -hide_banner -version >/dev/null; then
          install -d -m 755 "$dir/$version"
          install -m 755 "$found/ffmpeg" "$found/ffprobe" "$dir/$version/"
        fi
      else
        echo "ffmpeg $version を取れませんでした（次の週にもう一度）" >&2
      fi
    fi
    if [ -n "$version" ] && [ -x "$dir/$version/ffmpeg" ]; then
      old="$(readlink "$dir/current" 2>/dev/null || true)"
      ln -sfn "$version" "$dir/current.new" && mv -Tf "$dir/current.new" "$dir/current"
      for found in "$dir"/*/; do  # the one before is kept to go back to by hand; older ones go
        found="$(basename "$found")"
        [ "$found" = "$version" ] || [ "$found" = "$old" ] || [ "$found" = apt ] || rm -rf "${dir:?}/$found"
      done
    fi
  fi
  rm -rf "$tmp"
  if [ ! -x "$dir/current/ffmpeg" ]; then  # GitHub not reachable the first time: Ubuntu's, until next week
    command -v ffmpeg >/dev/null || apt-get -o DPkg::Lock::Timeout=600 install -y -q --no-install-recommends ffmpeg || return 1
    install -d -m 755 "$dir/apt"
    ln -sfn "$(command -v ffmpeg)" "$dir/apt/ffmpeg"
    ln -sfn "$(command -v ffprobe)" "$dir/apt/ffprobe"
    ln -sfn apt "$dir/current.new" && mv -Tf "$dir/current.new" "$dir/current"
  fi
  touch "$STATE/ffmpeg"
}

# Y2 Converter's way out to YouTube through Cloudflare WARP (see WGCF above). Each step only when needed: the
# binaries when the pinned version changes, the account once, the service when its config changes. The proxy is
# handed to Y2 Converter (state/y2.env) only while it really leaves through WARP (Cloudflare's trace says warp=on);
# otherwise Y2 Converter goes out directly as before.
install_warp() {
  local arch name tmp sum config want=""
  [ -d "$ROOT/y2-converter/.git" ] || return 0  # only Y2 Converter uses it
  if [ -f "$STATE/warp-off" ]; then
    systemctl disable --now sites-warp.service 2>/dev/null || true
    warp_env ""
    return 0
  fi
  arch="$(uname -m)"
  case "$arch" in
    x86_64) name=amd64 ;;
    aarch64) name=arm64 ;;
    *) echo "WARP: $arch の版は用意していません" >&2; return 1 ;;
  esac
  install -d -m 755 "$WARP" "$WARP/bin"
  if [ "$(cat "$WARP/bin/versions" 2>/dev/null)" != "wgcf $WGCF wireproxy $WIREPROXY" ]; then
    say "Cloudflare WARP（wgcf $WGCF、wireproxy $WIREPROXY）"
    tmp="$(mktemp -d)"
    sum="${WGCF_SHA256[$arch]}"
    if ! curl -fsSL -m 300 -o "$tmp/wgcf" "https://github.com/ViRb3/wgcf/releases/download/v$WGCF/wgcf_${WGCF}_linux_$name" ||
      ! echo "$sum  $tmp/wgcf" | sha256sum -c --quiet; then
      rm -rf "$tmp"; echo "wgcf $WGCF を取得できませんでした（次の回にもう一度）" >&2; return 1
    fi
    sum="${WIREPROXY_SHA256[$arch]}"
    if ! curl -fsSL -m 300 -o "$tmp/wireproxy.tar.gz" \
        "https://github.com/whyvl/wireproxy/releases/download/v$WIREPROXY/wireproxy_linux_$name.tar.gz" ||
      ! echo "$sum  $tmp/wireproxy.tar.gz" | sha256sum -c --quiet || ! tar -xzf "$tmp/wireproxy.tar.gz" -C "$tmp" wireproxy; then
      rm -rf "$tmp"; echo "wireproxy $WIREPROXY を取得できませんでした（次の回にもう一度）" >&2; return 1
    fi
    install -m 755 "$tmp/wgcf" "$tmp/wireproxy" "$WARP/bin/"
    rm -rf "$tmp"
    echo "wgcf $WGCF wireproxy $WIREPROXY" > "$WARP/bin/versions"
    systemctl try-restart sites-warp.service
  fi
  # The free account and its WireGuard key: made once, kept (root only; the service reads them as credentials).
  if [ ! -s "$WARP/wgcf-profile.conf" ]; then
    (cd "$WARP" && umask 077 && "$WARP/bin/wgcf" register --accept-tos >/dev/null && "$WARP/bin/wgcf" generate >/dev/null) ||
      { echo "WARP のアカウントを作れませんでした（次の回にもう一度）" >&2; return 1; }
  fi
  config="WGConfig = /run/credentials/sites-warp.service/profile
[http]
BindAddress = $WARP_PROXY"
  if [ "$(cat "$WARP/wireproxy.conf" 2>/dev/null)" != "$config" ]; then
    (umask 077 && printf '%s\n' "$config" > "$WARP/wireproxy.conf")
    systemctl enable sites-warp.service >/dev/null 2>&1
    systemctl restart sites-warp.service
  else
    systemctl enable --now sites-warp.service >/dev/null 2>&1
  fi
  for _ in 1 2 3 4 5 6; do
    if curl -fsS -m 10 -x "http://$WARP_PROXY" https://www.cloudflare.com/cdn-cgi/trace 2>/dev/null | grep -q '^warp=on'; then
      want="Y2CONV_PROXY=http://$WARP_PROXY"
      break
    fi
    sleep 2
  done
  [ -n "$want" ] || echo "WARP を通れません: Y2 Converter は直接つなぎます（journalctl -u sites-warp）" >&2
  warp_env "$want"
}

# state/y2.env (homepage-y2.service's EnvironmentFile): Y2 Converter starts again only when it changes.
warp_env() {
  local env="$STATE/y2.env"
  if [ "$(cat "$env" 2>/dev/null)" = "$1" ]; then
    return 0
  fi
  if [ -n "$1" ]; then printf '%s\n' "$1" > "$env"; else rm -f "$env"; fi
  systemctl try-restart homepage-y2.service
}

# setup.sh --warp off|on
warp_switch() {
  case "$1" in
    off) touch "$STATE/warp-off" ;;
    on) rm -f "$STATE/warp-off" ;;
    *) echo "使い方: sudo bash setup.sh --warp [on|off]" >&2; return 2 ;;
  esac
  install_warp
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
  command -v caddy >/dev/null || { caddy_repo && apt-get -o DPkg::Lock::Timeout=600 install -y -q caddy; }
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
    --repos) make_keys; clone_repos; install_python_packages; install_ffmpeg || true; install_warp || true; reload_server; return ;;
    --warp) warp_switch "${2:-on}"; return ;;
    --funnel) publish; return ;;
    --direct) direct "${2:-}"; return ;;
    --owner) owner_password "${2:-}"; return ;;
    --sync) sync_changes; return ;;
    --import) import_data "${2:?取り込むファイルを指定してください}"; wait_until_answering; return ;;
    "") ;;
    *) echo "使い方: sudo bash setup.sh [--repos | --import FILE | --units | --funnel | --direct NAME | --owner [off] | --warp [off] | --sync]" >&2; exit 2 ;;
  esac
  install_packages
  add_swap
  make_account
  make_keys
  clone_repos
  say "Python の環境"
  install_python_packages
  install_ffmpeg || true
  install_warp || true
  write_version
  reload_server  # a run again on a machine that serves already; the first time, install_units starts it
  install_units
  wait_until_answering
  publish
  say "完了"
  echo "push は1分以内にここへ反映されます（sites-update.timer）。記録: journalctl -u homepage -u sites-update -u news-collector"
}

main "$@"
