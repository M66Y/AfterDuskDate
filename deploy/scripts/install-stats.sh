#!/usr/bin/env bash
# Install Plan A Observatory stats backend, 5-minute RK3566 collector timer,
# separate Nginx music_access.log, and freshly built dist/ (including /stats/).
# Dry-run by default; pass `--apply` as root/sudo to install.
set -euo pipefail

STAGE_DIR="${1:-/tmp/twilight-deploy}"
DIST_DIR="${2:-/tmp/twilight-dist}"
APPLY=0
for arg in "$@"; do
  [[ "$arg" == "--apply" ]] && APPLY=1
done
[[ "$STAGE_DIR" == "--apply" ]] && STAGE_DIR="/tmp/twilight-deploy"
[[ "$DIST_DIR" == "--apply" ]] && DIST_DIR="/tmp/twilight-dist"

if [[ "$APPLY" -eq 0 ]]; then
  echo "[DRY-RUN] Stage: ${STAGE_DIR}"
  echo "[DRY-RUN] Dist:  ${DIST_DIR} (exists: $(test -d "$DIST_DIR" && echo yes || echo no))"
  echo "Will install:"
  echo "  - /opt/twilight/twilight_api.py (adds /api/hit, /api/stats, /api/owner/overview, DELETE comment)"
  echo "  - /opt/twilight/collect-stats.py + twilight-stats.{service,timer} (5 min + IP GeoIP cache)"
  echo "  - /etc/nginx/sites-available/twilight (forwards CF GeoIP headers + twilight_cf music log, with rollback)"
  echo "  - TWILIGHT_ADMIN_TOKEN in /etc/twilight/env (only if not set yet)"
  echo "  - /var/www/twilight/ (updated dist/ with /stats/ and private /owner/)"
  echo "Re-run with --apply as sudo to install."
  exit 0
fi

if [[ "$(id -u)" -ne 0 ]]; then
  echo "ERROR: Please run with sudo." >&2
  exit 1
fi

for req in \
  "${STAGE_DIR}/api/twilight_api.py" \
  "${STAGE_DIR}/scripts/collect-stats.py" \
  "${STAGE_DIR}/systemd/twilight-stats.service" \
  "${STAGE_DIR}/systemd/twilight-stats.timer" \
  "${STAGE_DIR}/nginx/twilight.nginx"; do
  [[ -f "$req" ]] || { echo "ERROR: Missing $req" >&2; exit 1; }
done

find "$STAGE_DIR" -type f \( -name '*.py' -o -name '*.sh' -o -name '*.nginx' -o -name '*.service' -o -name '*.timer' \) -exec sed -i 's/\r$//' {} +

echo "=== 1. Ensure TWILIGHT_ADMIN_TOKEN exists in /etc/twilight/env ==="
GENERATED_TOKEN=""
if ! grep -q '^TWILIGHT_ADMIN_TOKEN=' /etc/twilight/env 2>/dev/null; then
  GENERATED_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')"
  printf '\nTWILIGHT_ADMIN_TOKEN=%s\n' "$GENERATED_TOKEN" >> /etc/twilight/env
  chown root:root /etc/twilight/env
  chmod 0600 /etc/twilight/env
  echo "Generated new TWILIGHT_ADMIN_TOKEN (save it privately; shown once below)."
else
  echo "TWILIGHT_ADMIN_TOKEN already configured in /etc/twilight/env."
fi

echo "=== 2. Install API, collector script, and 5-min systemd timer ==="
install -o root -g root -m 0644 "${STAGE_DIR}/api/twilight_api.py" /opt/twilight/twilight_api.py
install -o root -g root -m 0755 "${STAGE_DIR}/scripts/collect-stats.py" /opt/twilight/collect-stats.py
install -o root -g root -m 0644 "${STAGE_DIR}/systemd/twilight-stats.service" /etc/systemd/system/twilight-stats.service
install -o root -g root -m 0644 "${STAGE_DIR}/systemd/twilight-stats.timer" /etc/systemd/system/twilight-stats.timer

echo "=== 3. Update Nginx config (with rollback on nginx -t failure) ==="
BAK_NGINX="$(mktemp)"
cp -a /etc/nginx/sites-available/twilight "$BAK_NGINX"
install -o root -g root -m 0644 "${STAGE_DIR}/nginx/twilight.nginx" /etc/nginx/sites-available/twilight
if ! nginx -t; then
  echo "ERROR: nginx -t failed; restoring previous config." >&2
  cp -a "$BAK_NGINX" /etc/nginx/sites-available/twilight
  rm -f "$BAK_NGINX"
  exit 1
fi
rm -f "$BAK_NGINX"

echo "=== 4. Deploy dist/ (if staged) and prune stale _astro files ==="
if [[ -d "$DIST_DIR" && -f "${DIST_DIR}/index.html" ]]; then
  cp -a "${DIST_DIR}/." /var/www/twilight/
  chown -R kickpi:www-data /var/www/twilight
  find /var/www/twilight -type d -exec chmod 0755 {} +
  find /var/www/twilight -type f -exec chmod 0644 {} +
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

echo "=== 5. Reload Nginx, run initial stats collection, restart twilight-api ==="
systemctl daemon-reload
systemctl reload nginx
systemctl enable --now twilight-stats.timer
/usr/bin/python3 /opt/twilight/collect-stats.py
systemctl restart twilight-api.service

echo "=== 6. Verify ==="
API_OK=0
for _ in $(seq 1 12); do
  if curl -fsS http://127.0.0.1:8787/api/stats >/dev/null 2>&1; then
    API_OK=1
    break
  fi
  sleep 0.5
done
if [[ "$API_OK" -ne 1 ]]; then
  echo "ERROR: twilight-api /api/stats did not respond within 6s" >&2
  exit 1
fi
systemctl is-active nginx twilight-api navidrome cloudflared twilight-stats.timer
curl -fsS http://127.0.0.1:8787/api/stats | head -c 300
echo ""
if [[ -n "$GENERATED_TOKEN" ]]; then
  echo "============================================================"
  echo "NEW OWNER STATS TOKEN (store privately, do NOT share):"
  echo "$GENERATED_TOKEN"
  echo "============================================================"
fi
echo "Done."
