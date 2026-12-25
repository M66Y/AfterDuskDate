#!/usr/bin/env bash
# P1 #5 helper: inspect vsftpd, listening port 40410, and firewall status.
# Usage:
#   sudo bash p1-disable-vsftpd-and-check.sh           # read-only inspection
#   sudo bash p1-disable-vsftpd-and-check.sh --apply   # disable & stop vsftpd
set -euo pipefail

APPLY=false
if [[ "${1:-}" == "--apply" ]]; then
  APPLY=true
fi

echo "=== 1. vsftpd status ==="
systemctl is-enabled vsftpd 2>/dev/null || echo "vsftpd not enabled"
systemctl is-active vsftpd 2>/dev/null || echo "vsftpd not active"

echo "=== 2. Listening TCP ports (highlight 21 & 40410) ==="
ss -tlnp | grep -E 'State|:21\b|:40410\b' || ss -tlnp

echo "=== 3. Firewall status (read-only; review rules before enabling ufw) ==="
if command -v ufw >/dev/null 2>&1; then
  ufw status verbose || true
else
  echo "ufw is not installed."
  echo "Before enabling ufw, always allow SSH & Tailscale first:"
  echo "  sudo apt-get install -y ufw"
  echo "  sudo ufw allow in on tailscale0 to any port 22 proto tcp"
  echo "  sudo ufw allow 22/tcp"
  echo "  sudo ufw default deny incoming"
  echo "  sudo ufw default allow outgoing"
  echo "  sudo ufw enable"
fi

if [[ "$APPLY" == true ]]; then
  echo "=== Disabling vsftpd ==="
  systemctl disable --now vsftpd
  systemctl is-active vsftpd 2>/dev/null || echo "vsftpd stopped & disabled"
else
  echo ""
  echo "Read-only check finished. Re-run with --apply to disable & stop vsftpd."
fi
