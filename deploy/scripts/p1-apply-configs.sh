#!/usr/bin/env bash
# P1 #6/#7/#8/#9/#11 helper: deploy configs from a staged directory (default: /tmp/twilight-deploy)
# Does NOT touch /etc/twilight/env, /etc/cloudflared/token, or P0 service User=/permissions.
# Usage:
#   sudo bash p1-apply-configs.sh /tmp/twilight-deploy           # dry-run
#   sudo bash p1-apply-configs.sh /tmp/twilight-deploy --apply   # back up + apply + reload
set -euo pipefail

STAGE_DIR="${1:-/tmp/twilight-deploy}"
APPLY=false
if [[ "${2:-}" == "--apply" ]]; then
  APPLY=true
fi

echo "Stage directory: ${STAGE_DIR}"
for req in \
  "${STAGE_DIR}/api/twilight_api.py" \
  "${STAGE_DIR}/scripts/backup-twilight.py" \
  "${STAGE_DIR}/nginx/security-headers.conf" \
  "${STAGE_DIR}/nginx/music-security-headers.conf" \
  "${STAGE_DIR}/nginx/twilight.nginx" \
  "${STAGE_DIR}/navidrome/navidrome.toml" \
  "${STAGE_DIR}/systemd/twilight-backup.service" \
  "${STAGE_DIR}/systemd/twilight-backup.timer"; do
  [[ -f "$req" ]] || { echo "Missing required file: $req" >&2; exit 1; }
done

echo "=== Check stale _astro assets in /var/www/twilight ==="
if [[ -d /var/www/twilight/_astro_old_bak ]]; then
  echo "Found /var/www/twilight/_astro_old_bak (will remove on --apply)"
fi

if [[ -d /var/www/twilight/_astro && -f /var/www/twilight/index.html ]]; then
  # Collect files referenced by any built HTML/CSS/JS in /var/www/twilight (excluding old backup dir)
  REFERENCED="$(grep -rhoE --exclude-dir=_astro_old_bak '/_astro/[A-Za-z0-9._-]+' /var/www/twilight --include='*.html' --include='*.css' --include='*.js' | sort -u || true)"
  for f in /var/www/twilight/_astro/*; do
    [[ -f "$f" ]] || continue
    rel="/_astro/$(basename "$f")"
    if ! grep -Fxq "$rel" <<<"$REFERENCED"; then
      echo "Unreferenced _astro file: $rel"
    fi
  done
fi

if [[ "$APPLY" != true ]]; then
  echo ""
  echo "Dry-run complete. Re-run with --apply to back up current state and apply changes."
  exit 0
fi

# Strip any accidental CRLF in staged text files
find "$STAGE_DIR" -type f \( -name '*.py' -o -name '*.sh' -o -name '*.conf' -o -name '*.nginx' -o -name '*.toml' -o -name '*.service' -o -name '*.timer' -o -name '*.css' \) -exec sed -i 's/\r$//' {} +

echo "=== 1. Snapshot current DBs and configs ==="
install -m 0755 "${STAGE_DIR}/scripts/backup-twilight.py" /opt/twilight/backup-twilight.py
/usr/bin/python3 /opt/twilight/backup-twilight.py

echo "=== 2. Install Nginx snippets & site config (with rollback on nginx -t failure) ==="
mkdir -p /etc/nginx/snippets
ROLLBACK_DIR="$(mktemp -d)"
cleanup_rollback() { rm -rf "$ROLLBACK_DIR"; }
trap cleanup_rollback EXIT

save_prev() {
  local target="$1" name="$2"
  if [[ -f "$target" ]]; then
    cp -p "$target" "${ROLLBACK_DIR}/${name}"
  else
    touch "${ROLLBACK_DIR}/${name}.absent"
  fi
}
restore_prev() {
  local target="$1" name="$2"
  if [[ -f "${ROLLBACK_DIR}/${name}" ]]; then
    cp -p "${ROLLBACK_DIR}/${name}" "$target"
  elif [[ -f "${ROLLBACK_DIR}/${name}.absent" ]]; then
    rm -f "$target"
  fi
}

save_prev /etc/nginx/snippets/security-headers.conf security-headers.conf
save_prev /etc/nginx/snippets/music-security-headers.conf music-security-headers.conf
save_prev /etc/nginx/sites-available/twilight twilight.nginx

install -m 0644 "${STAGE_DIR}/nginx/security-headers.conf" /etc/nginx/snippets/security-headers.conf
install -m 0644 "${STAGE_DIR}/nginx/music-security-headers.conf" /etc/nginx/snippets/music-security-headers.conf
install -m 0644 "${STAGE_DIR}/nginx/twilight.nginx" /etc/nginx/sites-available/twilight
if ! nginx -t; then
  echo "nginx -t failed; restoring previous Nginx files." >&2
  restore_prev /etc/nginx/snippets/security-headers.conf security-headers.conf
  restore_prev /etc/nginx/snippets/music-security-headers.conf music-security-headers.conf
  restore_prev /etc/nginx/sites-available/twilight twilight.nginx
  exit 1
fi

echo "=== 3. Install hardened twilight_api.py ==="
install -m 0755 "${STAGE_DIR}/api/twilight_api.py" /opt/twilight/twilight_api.py

echo "=== 4. Install navidrome.toml (and music.css if staged) ==="
install -m 0644 "${STAGE_DIR}/navidrome/navidrome.toml" /etc/navidrome/navidrome.toml
if [[ -f "${STAGE_DIR}/music/music.css" ]]; then
  install -m 0644 "${STAGE_DIR}/music/music.css" /var/www/twilight-music/music.css
fi

echo "=== 5. Install weekly backup systemd timer ==="
install -m 0644 "${STAGE_DIR}/systemd/twilight-backup.service" /etc/systemd/system/twilight-backup.service
install -m 0644 "${STAGE_DIR}/systemd/twilight-backup.timer" /etc/systemd/system/twilight-backup.timer
systemctl daemon-reload
systemctl enable --now twilight-backup.timer

echo "=== 6. Remove exposed _astro_old_bak & unreferenced _astro/* ==="
rm -rf /var/www/twilight/_astro_old_bak
if [[ -d /var/www/twilight/_astro && -f /var/www/twilight/index.html ]]; then
  REFERENCED="$(grep -rhoE --exclude-dir=_astro_old_bak '/_astro/[A-Za-z0-9._-]+' /var/www/twilight --include='*.html' --include='*.css' --include='*.js' | sort -u || true)"
  if [[ -n "$REFERENCED" ]]; then
    for f in /var/www/twilight/_astro/*; do
      [[ -f "$f" ]] || continue
      rel="/_astro/$(basename "$f")"
      if ! grep -Fxq "$rel" <<<"$REFERENCED"; then
        rm -f "$f"
        echo "Removed stale: $rel"
      fi
    done
  else
    echo "Skipped _astro pruning: no /_astro/ references found."
  fi
fi

echo "=== 7. Reload / restart services ==="
systemctl reload nginx
systemctl restart twilight-api.service
systemctl restart navidrome.service

echo "=== 8. Verify ==="
systemctl is-active nginx twilight-api navidrome cloudflared
systemctl is-active twilight-backup.timer
HEALTH_OK=0
for _ in $(seq 1 10); do
  if curl -fsS http://127.0.0.1:8787/api/health; then
    echo ""
    HEALTH_OK=1
    break
  fi
  sleep 0.5
done
if [[ "$HEALTH_OK" -ne 1 ]]; then
  echo "ERROR: twilight-api did not respond on 127.0.0.1:8787 within 5s" >&2
  exit 1
fi
HEAD_OUT="$(curl -fsSI http://127.0.0.1:8787/api/health)"
printf '%s\n' "$HEAD_OUT"
echo "Done."
