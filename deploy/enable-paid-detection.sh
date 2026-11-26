#!/usr/bin/env bash
set -euo pipefail

env_file="${GEO_ENV_FILE:-/opt/geo-check/.env}"
backup_root="/opt/geo-check-backups"

if [[ ! -f "$env_file" ]]; then
  echo "environment file not found" >&2
  exit 1
fi

current="$(grep -E '^GEO_REGISTRATION_CREDITS=' "$env_file" | tail -1 | cut -d= -f2- || true)"
if [[ ! "$current" =~ ^[0-9]+$ ]]; then
  echo "registration credits setting is missing or invalid" >&2
  exit 1
fi

if [[ "${DRY_RUN:-0}" == "1" ]]; then
  echo "PRECHECK=ok current=$current target=0"
  exit 0
fi

stamp="$(date +%Y%m%d_%H%M%S)"
mkdir -p "$backup_root"
backup="$backup_root/${stamp}-before-registration-credit-disable.env"
install -m 0600 "$env_file" "$backup"

rollback() {
  install -m 0600 "$backup" "$env_file"
  systemctl restart geo-check
  logger -t geo-paid-switch "registration credit update failed; configuration rolled back"
}
trap rollback ERR

sed -i 's/^GEO_REGISTRATION_CREDITS=.*/GEO_REGISTRATION_CREDITS=0/' "$env_file"
systemctl restart geo-check

for _ in $(seq 1 20); do
  if systemctl is-active --quiet geo-check && curl -fsS https://geo.example.com/api/public/config >/tmp/geo-paid-config.json; then
    if /opt/geo-check/venv/bin/python - <<'PY'
import json

with open('/tmp/geo-paid-config.json', encoding='utf-8') as handle:
    config = json.load(handle)
assert config['paid_detection_enabled'] is True
assert config['registration_credits'] == 0
assert float(config['detect_price']) == 29.9
PY
    then
      trap - ERR
      logger -t geo-paid-switch "registration free credit disabled and verified"
      echo "REGISTRATION_CREDITS=disabled"
      exit 0
    fi
  fi
  sleep 1
done

echo "paid detection verification timed out" >&2
exit 1
