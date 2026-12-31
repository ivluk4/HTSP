#!/usr/bin/env bash
# Install / manage the PR dashboard as a systemd *user* service, so it keeps running
# (http://127.0.0.1:8765) regardless of any terminal or editor session.
#
# Run it in your own terminal:
#   bash <this-folder>/pr-dashboard-service.sh install     # create + start + enable at login
#   bash <this-folder>/pr-dashboard-service.sh status
#   bash <this-folder>/pr-dashboard-service.sh logs        # follow the log (Ctrl+C to stop)
#   bash <this-folder>/pr-dashboard-service.sh restart     # after editing pr_dashboard.py
#   bash <this-folder>/pr-dashboard-service.sh uninstall   # stop + disable + delete the unit
#   add --dry-run to `install` to only print the unit file
set -euo pipefail

NAME="pr-dashboard"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT="$UNIT_DIR/$NAME.service"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="$SCRIPT_DIR/pr_dashboard.py"
REPOS="${PR_DASHBOARD_REPOS:-}"
REPO="${PR_DASHBOARD_REPO:-$(pwd)}"   # fallback single repository
PORT="${PR_DASHBOARD_PORT:-8765}"
AUTHOR="${PR_DASHBOARD_AUTHOR:-}"

die() { echo "ERROR: $*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "'$1' not found in PATH"; }

is_github_slug_or_url() {
  [[ "$1" =~ ^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(\.git)?/?$ ]] \
    || [[ "$1" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]
}

first_local_repo() {
  if [ -n "$REPOS" ]; then
    IFS=',' read -ra _items <<< "$REPOS"
    for item in "${_items[@]}"; do
      item="$(echo "$item" | xargs)"
      if [ -n "$item" ] && [ -d "$item" ]; then
        echo "$item"
        return 0
      fi
    done
    echo "$SCRIPT_DIR"
    return 0
  fi
  echo "$REPO"
}

unit_text() {
  local workdir repo_env
  workdir="$(first_local_repo)"
  if [ -n "$REPOS" ]; then
    repo_env="Environment=PR_DASHBOARD_REPOS=$REPOS"
  else
    repo_env="Environment=PR_DASHBOARD_REPO=$REPO"
  fi
  cat <<EOF
[Unit]
Description=Local GitHub-style PR viewer (read-only)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$workdir
# gh keeps its token in the desktop keyring, which is reached over the session D-Bus.
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus
Environment=PATH=/usr/local/bin:/usr/bin:/bin
$repo_env
Environment=PR_DASHBOARD_PORT=$PORT
${AUTHOR:+Environment=PR_DASHBOARD_AUTHOR=$AUTHOR}
ExecStart=$(command -v python3) -u $APP
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
}

cmd_install() {
  need python3; need gh; need systemctl
  [ -f "$APP" ] || die "not found: $APP"
  if [ -n "$REPOS" ]; then
    IFS=',' read -ra _items <<< "$REPOS"
    local count=0
    for item in "${_items[@]}"; do
      item="$(echo "$item" | xargs)"
      [ -z "$item" ] && continue
      if [ -d "$item" ]; then
        git -C "$item" rev-parse --show-toplevel >/dev/null 2>&1 || die "not a git repository: $item"
      elif ! is_github_slug_or_url "$item"; then
        die "invalid repo entry: $item (expected local git dir, owner/repo, or https://github.com/owner/repo)"
      fi
      count=$((count + 1))
    done
    [ "$count" -gt 0 ] || die "PR_DASHBOARD_REPOS is empty"
  else
    git -C "$REPO" rev-parse --show-toplevel >/dev/null 2>&1 || die "not a git repository: $REPO (set PR_DASHBOARD_REPO or PR_DASHBOARD_REPOS)"
  fi
  python3 -c "import ast,sys; ast.parse(open(sys.argv[1], encoding='utf-8').read())" "$APP" || die "syntax error in $APP"
  gh auth status >/dev/null 2>&1 || die "gh is not logged in (run: gh auth login)"

  if [ "${1:-}" = "--dry-run" ]; then
    echo "# would write $UNIT:"; unit_text; return 0
  fi

  # A copy started by hand (e.g. from a terminal) would hold the port.
  if pgrep -f "python3 -u .*pr_dashboard.py" >/dev/null 2>&1 && ! systemctl --user is-active --quiet "$NAME"; then
    echo "Stopping a pr_dashboard.py that was started by hand ..."
    pkill -f "python3 -u .*pr_dashboard.py" || true
    sleep 1
  fi

  mkdir -p "$UNIT_DIR"
  unit_text > "$UNIT"
  # Lets the "Open on GitHub" buttons start Edge on your desktop from the service.
  systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XAUTHORITY XDG_CURRENT_DESKTOP 2>/dev/null || true
  systemctl --user daemon-reload
  systemctl --user enable "$NAME.service"
  systemctl --user restart "$NAME.service"   # also picks up a moved script or changed unit

  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS "http://127.0.0.1:$PORT/api/meta" >/dev/null 2>&1; then
      echo "OK: http://127.0.0.1:$PORT is up${AUTHOR:+ (author: $AUTHOR)}"
      echo "Unit: $UNIT"
      return 0
    fi
    sleep 1
  done
  systemctl --user status "$NAME.service" --no-pager || true
  die "the service did not answer on port $PORT (see: bash $0 logs)"
}

cmd_uninstall() {
  systemctl --user disable --now "$NAME.service" 2>/dev/null || true
  rm -f "$UNIT"
  systemctl --user daemon-reload
  echo "Removed $UNIT"
}

case "${1:-}" in
  install)   shift; cmd_install "$@" ;;
  uninstall) cmd_uninstall ;;
  status)    systemctl --user status "$NAME.service" --no-pager ;;
  restart)   systemctl --user restart "$NAME.service" && echo "restarted" ;;
  logs)      journalctl --user -u "$NAME.service" -f -n 50 ;;
  *)         sed -n '2,12p' "$0"; exit 1 ;;
esac
