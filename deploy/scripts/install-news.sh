#!/usr/bin/env bash
# Install private /news/ daily de-noised briefing system on RK3566.
# Dry-run by default; pass `--apply` with sudo to install.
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
  echo "  - /opt/twilight/fetch-news.py (RSS + Endfield/HSR/ZZZ/PUBG + DeepSeek + QQ SMTP)"
  echo "  - /opt/twilight/twilight_api.py (adds /api/news & /api/news/refresh)"
  echo "  - /opt/twilight/collect-stats.py (monitors twilight-news.timer)"
  echo "  - /opt/twilight/backup-twilight.py (includes /var/lib/twilight/news.db)"
  echo "  - /etc/systemd/system/twilight-news.{service,timer} (daily 12:30 CST)"
  echo "  - /var/www/twilight/ (updated dist/ with private /news/)"
  echo "Re-run with --apply as sudo to install."
  exit 0
fi

if [[ "$(id -u)" -ne 0 ]]; then
  echo "ERROR: Please run with sudo." >&2
  exit 1
fi

for req in \
  "${STAGE_DIR}/api/twilight_api.py" \
  "${STAGE_DIR}/scripts/fetch-news.py" \
  "${STAGE_DIR}/scripts/collect-stats.py" \
  "${STAGE_DIR}/scripts/backup-twilight.py" \
  "${STAGE_DIR}/systemd/twilight-news.service" \
  "${STAGE_DIR}/systemd/twilight-news.timer"; do
  [[ -f "$req" ]] || { echo "ERROR: Missing $req" >&2; exit 1; }
done

find "$STAGE_DIR" -type f \( -name '*.py' -o -name '*.sh' -o -name '*.service' -o -name '*.timer' \) -exec sed -i 's/\r$//' {} +

echo "=== 1. Install backend scripts & systemd daily 12:30 timer ==="
install -o root -g root -m 0644 "${STAGE_DIR}/api/twilight_api.py" /opt/twilight/twilight_api.py
install -o root -g root -m 0755 "${STAGE_DIR}/scripts/fetch-news.py" /opt/twilight/fetch-news.py
install -o root -g root -m 0755 "${STAGE_DIR}/scripts/collect-stats.py" /opt/twilight/collect-stats.py
install -o root -g root -m 0755 "${STAGE_DIR}/scripts/backup-twilight.py" /opt/twilight/backup-twilight.py
install -o root -g root -m 0644 "${STAGE_DIR}/systemd/twilight-news.service" /etc/systemd/system/twilight-news.service
install -o root -g root -m 0644 "${STAGE_DIR}/systemd/twilight-news.timer" /etc/systemd/system/twilight-news.timer

echo "=== 2. Deploy dist/ (if staged) and prune stale _astro files ==="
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

echo "=== 3. Enable timer, restart API, refresh collector ==="
systemctl daemon-reload
systemctl enable --now twilight-news.timer
systemctl restart twilight-api.service
/usr/bin/python3 /opt/twilight/collect-stats.py

echo "=== 4. Verify API & dry-run feed probe as twilight ==="
API_OK=0
for _ in $(seq 1 12); do
  if curl -fsS http://127.0.0.1:8787/api/health >/dev/null 2>&1; then
    API_OK=1
    break
  fi
  sleep 0.5
done
if [[ "$API_OK" -ne 1 ]]; then
  echo "ERROR: twilight-api did not respond within 6s" >&2
  exit 1
fi
systemctl is-active nginx twilight-api navidrome cloudflared twilight-stats.timer twilight-news.timer
if [[ -f /etc/twilight/env ]]; then
  set -a
  # shellcheck disable=SC1091
  source /etc/twilight/env
  set +a
fi
su -m -s /bin/bash twilight -c "TWILIGHT_NEWS_DB=/tmp/twilight_news_dryrun.db /usr/bin/python3 /opt/twilight/fetch-news.py --dry-run"
rm -f /tmp/twilight_news_dryrun.db*
echo ""
echo "Reminder: add DEEPSEEK_API_KEY, QQ_MAIL_USER, QQ_MAIL_AUTH_CODE to /etc/twilight/env (chmod 600), then:"
echo "  sudo systemctl restart twilight-api.service"
echo "  sudo systemctl start twilight-news.service"
echo "Done."
