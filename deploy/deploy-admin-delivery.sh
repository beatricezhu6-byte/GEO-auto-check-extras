#!/usr/bin/env bash
set -euo pipefail

app_dir="/opt/geo-check"
stamp="$(date +%Y%m%d-%H%M%S)"
backup_dir="$app_dir/backups/$stamp"
db_path="$(sed -n 's/^GEO_DB_PATH=//p' "$app_dir/.env" | tail -n 1)"
db_path="${db_path:-$app_dir/geo.db}"

mkdir -p "$backup_dir"
cp "$app_dir/app.py" "$backup_dir/app.py"
cp "$app_dir/admin.html" "$backup_dir/admin.html"
GEO_DB_PATH="$db_path" "$app_dir/venv/bin/python" "$app_dir/manage_db.py" \
  --database "$db_path" backup --output "$backup_dir/geo.db"

"$app_dir/venv/bin/python" -m py_compile /tmp/geo-check-app.py
install -m 0644 /tmp/geo-check-app.py "$app_dir/app.py"
install -m 0644 /tmp/geo-check-admin.html "$app_dir/admin.html"

systemctl restart geo-check.service
systemctl is-active --quiet geo-check.service

echo "BACKUP=$backup_dir"
echo "SERVICE=active"
