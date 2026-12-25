#!/usr/bin/env bash
# P0 hardening script for RK3566 (afterdusk.date / music.afterdusk.date):
# - P0 #1: Tighten 777/666/707 permissions and run twilight-api & navidrome as dedicated non-root users.
# - P0 #2: Install updated twilight.nginx with `absolute_redirect off;` (+ copy freshly built dist if staged).
# - P0 #4: Remove unused `www.afterdusk.date` from Nginx server_name.
#
# Dry-run by default. Pass `--apply` to make changes.
set -euo pipefail

STAGE_DIR="${1:-/tmp/twilight-deploy}"
DIST_DIR="${2:-/tmp/twilight-dist}"
APPLY=0
for arg in "$@"; do
  if [[ "$arg" == "--apply" ]]; then
    APPLY=1
  fi
done

if [[ "$STAGE_DIR" == "--apply" ]]; then
  STAGE_DIR="/tmp/twilight-deploy"
fi
if [[ "$DIST_DIR" == "--apply" ]]; then
  DIST_DIR="/tmp/twilight-dist"
fi

if [[ "$APPLY" -eq 0 ]]; then
  echo "[DRY-RUN] Stage dir: ${STAGE_DIR}"
  echo "[DRY-RUN] Dist dir:  ${DIST_DIR} (exists: $(test -d "$DIST_DIR" && echo yes || echo no))"
  echo "--- Current risky permissions ---"
  ls -ld /opt/twilight /opt/twilight/twilight_api.py /etc/twilight /etc/twilight/env \
    /var/lib/twilight /opt/navidrome /opt/navidrome/navidrome /etc/navidrome \
    /etc/navidrome/navidrome.toml /var/lib/navidrome /srv/music \
    /var/www /var/www/twilight /var/www/twilight/_astro /var/www/twilight-music \
    /var/www/twilight-music/music.css /etc/nginx/sites-available/twilight \
    /etc/systemd/system/cloudflared.service /etc/systemd/system/navidrome.service \
    /etc/systemd/system/twilight-api.service 2>/dev/null || true
  echo "--- Current service users ---"
  ps -eo user,pid,comm | grep -E 'twilight|navidrome|python3|cloudflared' | grep -v grep || true
  echo ""
  echo "Re-run with --apply as root/sudo to enforce P0 #1/#2/#4."
  exit 0
fi

if [[ "$(id -u)" -ne 0 ]]; then
  echo "ERROR: Please run with sudo." >&2
  exit 1
fi

for req in \
  "${STAGE_DIR}/nginx/twilight.nginx" \
  "${STAGE_DIR}/systemd/twilight-api.service" \
  "${STAGE_DIR}/systemd/navidrome.service"; do
  if [[ ! -f "$req" ]]; then
    echo "ERROR: Missing required file: $req" >&2
    exit 1
  fi
done

echo "=== 1. Backup current configs & units ==="
BAK_DIR="/var/backups/twilight/p0-$(date +%Y%m%d-%H%M%S)"
mkdir -p -m 0700 "$BAK_DIR"
cp -a /etc/nginx/sites-available/twilight "${BAK_DIR}/twilight.nginx.bak"
cp -a /etc/systemd/system/twilight-api.service "${BAK_DIR}/twilight-api.service.bak"
cp -a /etc/systemd/system/navidrome.service "${BAK_DIR}/navidrome.service.bak"
cp -a /etc/systemd/system/cloudflared.service "${BAK_DIR}/cloudflared.service.bak"
echo "Backed up to: $BAK_DIR"

echo "=== 2. Create dedicated non-root system accounts ==="
id -u twilight >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin twilight
id -u navidrome >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin navidrome

echo "=== 3. Deploy updated dist/ (if staged) and prune stale _astro CSS ==="
if [[ -d "$DIST_DIR" && -f "${DIST_DIR}/index.html" ]]; then
  cp -a "${DIST_DIR}/." /var/www/twilight/
  echo "Copied updated dist from $DIST_DIR"
fi
if [[ -d /var/www/twilight/_astro && -f /var/www/twilight/index.html ]]; then
  REFERENCED="$(grep -rhoE '/_astro/[A-Za-z0-9._-]+' /var/www/twilight --include='*.html' --include='*.css' --include='*.js' | sort -u || true)"
  if [[ -n "$REFERENCED" ]]; then
    for f in /var/www/twilight/_astro/*; do
      [[ -f "$f" ]] || continue
      rel="/_astro/$(basename "$f")"
      if ! grep -Fxq "$rel" <<<"$REFERENCED"; then
        rm -f "$f"
        echo "Removed stale asset: $rel"
      fi
    done
  fi
fi

echo "=== 4. Tighten filesystem ownership & permissions ==="
# Stop services briefly before changing DB ownership/mode cleanly
systemctl stop twilight-api.service navidrome.service

# systemd units & nginx site config
chown root:root /etc/systemd/system/cloudflared.service /etc/systemd/system/navidrome.service \
  /etc/systemd/system/twilight-api.service /etc/systemd/system/twilight-backup.service \
  /etc/systemd/system/twilight-backup.timer 2>/dev/null || true
chmod 0644 /etc/systemd/system/cloudflared.service /etc/systemd/system/navidrome.service \
  /etc/systemd/system/twilight-api.service /etc/systemd/system/twilight-backup.service \
  /etc/systemd/system/twilight-backup.timer 2>/dev/null || true

# twilight-api paths (/etc/twilight/env stays root:root 600; systemd reads EnvironmentFile as root)
chown root:root /opt/twilight /etc/twilight
chmod 0755 /opt/twilight
chmod 0700 /etc/twilight
chown root:root /opt/twilight/twilight_api.py
chmod 0644 /opt/twilight/twilight_api.py
if [[ -f /opt/twilight/backup-twilight.py ]]; then
  chown root:root /opt/twilight/backup-twilight.py
  chmod 0755 /opt/twilight/backup-twilight.py
fi
if [[ -f /etc/twilight/env ]]; then
  chown root:root /etc/twilight/env
  chmod 0600 /etc/twilight/env
fi
chown -R twilight:twilight /var/lib/twilight
chmod 0750 /var/lib/twilight
find /var/lib/twilight -type f -exec chmod 0600 {} +

# navidrome paths
chown -R root:root /opt/navidrome
chmod 0755 /opt/navidrome /opt/navidrome/navidrome
chown root:navidrome /etc/navidrome
chmod 0750 /etc/navidrome
if [[ -f /etc/navidrome/navidrome.toml ]]; then
  chown root:navidrome /etc/navidrome/navidrome.toml
  chmod 0640 /etc/navidrome/navidrome.toml
fi
chown -R navidrome:navidrome /var/lib/navidrome
find /var/lib/navidrome -type d -exec chmod 0750 {} +
find /var/lib/navidrome -type f -exec chmod 0600 {} +

# music library: kickpi can upload wirelessly, navidrome reads cleanly, world read-only
chown -R kickpi:navidrome /srv/music
find /srv/music -type d -exec chmod 0755 {} +
find /srv/music -type f -exec chmod 0644 {} +

# web roots: kickpi owns /var/www/twilight for wireless deploy without 777
chown root:root /var/www /var/www/twilight-music
chmod 0755 /var/www /var/www/twilight-music
if [[ -f /var/www/twilight-music/music.css ]]; then
  chown root:root /var/www/twilight-music/music.css
  chmod 0644 /var/www/twilight-music/music.css
fi
chown -R kickpi:www-data /var/www/twilight
find /var/www/twilight -type d -exec chmod 0755 {} +
find /var/www/twilight -type f -exec chmod 0644 {} +

# cloudflared token safety
if [[ -f /etc/cloudflared/token ]]; then
  chown root:root /etc/cloudflared/token
  chmod 0600 /etc/cloudflared/token
fi

echo "=== 5. Install hardened systemd units & Nginx config (with rollback) ==="
install -o root -g root -m 0644 "${STAGE_DIR}/systemd/twilight-api.service" /etc/systemd/system/twilight-api.service
install -o root -g root -m 0644 "${STAGE_DIR}/systemd/navidrome.service" /etc/systemd/system/navidrome.service
install -o root -g root -m 0644 "${STAGE_DIR}/nginx/twilight.nginx" /etc/nginx/sites-available/twilight

if ! nginx -t; then
  echo "ERROR: nginx -t failed; rolling back Nginx & systemd units." >&2
  cp -a "${BAK_DIR}/twilight.nginx.bak" /etc/nginx/sites-available/twilight
  cp -a "${BAK_DIR}/twilight-api.service.bak" /etc/systemd/system/twilight-api.service
  cp -a "${BAK_DIR}/navidrome.service.bak" /etc/systemd/system/navidrome.service
  systemctl daemon-reload
  systemctl start twilight-api.service navidrome.service
  exit 1
fi

echo "=== 6. Reload Nginx & start non-root services ==="
systemctl daemon-reload
systemctl reload nginx
systemctl start twilight-api.service navidrome.service

echo "=== 7. Verify ==="
API_OK=0
for _ in $(seq 1 12); do
  if curl -fsS http://127.0.0.1:8787/api/health >/dev/null 2>&1; then
    API_OK=1
    break
  fi
  sleep 0.5
done
ND_OK=0
for _ in $(seq 1 16); do
  if curl -fsS http://127.0.0.1:4533/ping >/dev/null 2>&1; then
    ND_OK=1
    break
  fi
  sleep 0.5
done

echo "Services:"
systemctl is-active nginx twilight-api navidrome cloudflared
echo "twilight-api health ready: $API_OK"
echo "navidrome ping ready:      $ND_OK"
echo "Processes (confirm non-root twilight & navidrome):"
ps -eo user,pid,args | grep -E 'twilight_api\.py|/opt/navidrome/navidrome' | grep -v grep || true
echo "Redirect check (should be relative 'location: /archive/'):"
REDIR_HDR="$(curl -sI http://127.0.0.1/archive | grep -iE 'HTTP/|location:' || true)"
printf '%s\n' "$REDIR_HDR"
echo "Done."
