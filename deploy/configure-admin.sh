#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  echo "usage: configure-admin.sh <username> <password-hash> [admin-host]" >&2
  exit 2
fi

env_file="/opt/geo-check/.env"
username="$1"
password_hash="$2"
admin_host="${3:-admin.example.com}"

set_env() {
  local key="$1"
  local value="$2"
  if grep -q "^${key}=" "$env_file"; then
    sed -i "s|^${key}=.*|${key}=${value}|" "$env_file"
  else
    printf '\n%s=%s\n' "$key" "$value" >> "$env_file"
  fi
}

set_env GEO_ADMIN_USERNAME "$username"
set_env GEO_ADMIN_PASSWORD_HASH "$password_hash"
set_env GEO_ADMIN_HOST "$admin_host"
chmod 600 "$env_file"
