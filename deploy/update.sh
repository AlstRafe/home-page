#!/usr/bin/env bash
# Brings the repositories up to their master on GitHub and puts what changed into effect. Run
# every minute by sites-update.timer (as root; git runs as the sites account). The server copies are
# never edited by hand: a push to master (even a force push) is what they become. master, not the
# repository's default branch: a clone follows the default branch, which need not be master (Infra
# Game's was an old work branch, so the site stayed on it).
#
# The VM has an eighth of a CPU, so each minute does as little as it can: one HTTPS connection asks
# GitHub where every master is (the repositories are public: no key), and only a repository whose
# master moved is fetched (git over SSH, its deploy key). Four SSH fetches, eight runuser sessions and
# setup.sh --sync every minute cost about 3 s of CPU a minute, 40 % of the VM's share (2026-12-01).
# setup.sh --sync runs after a change, after a --sync that failed, while a repository is not cloned
# yet (its deploy key may have just been registered) and otherwise every SYNC_MINUTES.
#
# - Home Page: the server notices new homepage/*.py or sites.toml settings itself and restarts
#   (homepage/server.py); changed systemd units under deploy/ are installed (setup.sh --sync).
# - News Site: VERSION is rewritten, which restarts the server into the new code; a changed
#   requirements.txt installs the packages first (setup.sh --sync). The collector runs the new code
#   at its next hour.
# - Infra Game: static files, served as they are at once.
# - VAL Tracker, Y2 Converter: the server sees the new commit in its .git and restarts; a changed requirements.txt
#   installs the packages (setup.sh --sync), then the server is started again with them.
set -euo pipefail

ROOT=/srv/sites
ACCOUNT=sites
OWNER="${OWNER:-AlstRafe}"
HOME_PAGE="$ROOT/Home Page"
HEADS="$ROOT/state/heads"
SYNCED="$ROOT/state/synced"
SYNC_MINUTES=30

as_site() { runuser -u "$ACCOUNT" -- env HOME="$ROOT" "$@" </dev/null; }

# The same list as setup.sh's (a repository not cloned yet is skipped: setup.sh --repos clones it).
repos() {
  printf '%s\t%s\n' home-page "Home Page" news-site "News Site/work/app" infra-game "Infra Game" \
    valorant-project "VALORANT-Project" y2-converter "y2-converter"
}

# "name<TAB>commit" for each repository's master on GitHub, over one connection (empty when GitHub
# cannot be asked: then every repository is fetched, as before).
remote_heads() {
  local name dir urls=()
  while IFS=$'\t' read -r name dir; do
    urls+=("https://github.com/$OWNER/$name.git/info/refs?service=git-upload-pack")
  done < <(repos)
  # Each answer is git's list of refs ("<4 hex><commit> refs/heads/master"), then the line @@<url>.
  curl -fsS --max-time 30 --compressed -w '\n@@%{url}\n' "${urls[@]}" 2>/dev/null |
    awk '
      / refs\/heads\/master$/ { head = substr($1, length($1) - 39) }
      /^@@/ { n = split($0, part, "/"); name = part[5]; sub(/\.git$/, "", name)
              if (head ~ /^[0-9a-f]{40}$/) print name "\t" head; head = "" }'
}

mkdir -p "$HEADS"
heads="$(remote_heads || true)"
changed=""
missing=""
while IFS=$'\t' read -r name dir; do
  repo="$ROOT/$dir"
  if [ ! -d "$repo/.git" ]; then
    missing=1
    continue
  fi
  wanted="$(awk -F '\t' -v name="$name" '$1 == name { print $2 }' <<< "$heads")"
  if [ -n "$wanted" ] && [ "$wanted" = "$(cat "$HEADS/$name" 2>/dev/null)" ]; then
    continue  # GitHub's master is the one fetched last time
  fi
  if ! as_site git -C "$repo" fetch -q origin master 2>"$ROOT/state/fetch.err"; then
    echo "$name: GitHub から取得できませんでした: $(head -c 300 "$ROOT/state/fetch.err")"
    continue
  fi
  { read -r old; read -r new; } < <(as_site git -C "$repo" rev-parse HEAD origin/master)
  if [ "$old" != "$new" ]; then
    as_site git -C "$repo" reset -q --hard "$new"
    echo "$name: ${old:0:7} -> ${new:0:7} $(as_site git -C "$repo" log -1 --format=%s | head -c 120)"
    changed=1
  fi
  echo "$new" > "$HEADS/$name"
done < <(repos)

# --sync after a change, after one that failed (no stamp), while a repository waits for its deploy key,
# and every SYNC_MINUTES (a new address for Caddy, say).
if [ -n "$changed" ] || [ -n "$missing" ] || [ -z "$(find "$SYNCED" -mmin -"$SYNC_MINUTES" 2>/dev/null)" ]; then
  rm -f "$SYNCED"
  bash "$HOME_PAGE/deploy/setup.sh" --sync
  touch "$SYNCED"
fi
