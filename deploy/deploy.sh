#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR=/opt/geo-check
DOMAIN=geo.example.com
ADMIN_DOMAIN=admin.example.com
SERVICE_USER="${GEO_SERVICE_USER:-www-data}"
DB_PATH="${GEO_DB_PATH:-/var/lib/geo-check/geo.db}"

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this script as root." >&2
  exit 1
fi

if [ ! -d "$APP_DIR" ]; then
  echo "$APP_DIR does not exist. Upload the geo-check project first." >&2
  exit 1
fi

cd "$APP_DIR"

for required in app.py requirements.lock .env deploy/geo-check.service deploy/nginx-geo.conf deploy/nginx-admin.conf; do
  if [ ! -f "$required" ]; then
    echo "Missing required file: $APP_DIR/$required" >&2
    exit 1
  fi
done

if ! command -v python3 >/dev/null 2>&1; then
  apt-get update
  apt-get install -y python3 python3-venv python3-pip
fi

if ! command -v nginx >/dev/null 2>&1; then
  apt-get update
  apt-get install -y nginx
fi

python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.lock

chown -R "$SERVICE_USER:$SERVICE_USER" "$APP_DIR"
chmod 600 "$APP_DIR/.env"
if [ -f "$APP_DIR/.env.wechat" ]; then
  chmod 600 "$APP_DIR/.env.wechat"
fi
find "$APP_DIR/secrets" -type f -exec chmod 600 {} \; 2>/dev/null || true

# Keep production data outside the application release directory.  If an
# earlier deployment used /opt/geo-check/geo.db, move a copy into the managed
# data directory without deleting or overwriting the original database.
install -d -m 0750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$(dirname "$DB_PATH")"
if [ -f "$APP_DIR/geo.db" ] && [ ! -f "$DB_PATH" ]; then
  install -m 0640 -o "$SERVICE_USER" -g "$SERVICE_USER" "$APP_DIR/geo.db" "$DB_PATH"
fi
if ! grep -q '^GEO_DB_PATH=' "$APP_DIR/.env"; then
  printf '\nGEO_DB_PATH=%s\n' "$DB_PATH" >> "$APP_DIR/.env"
fi
chown "$SERVICE_USER:$SERVICE_USER" "$APP_DIR/.env"
runuser -u "$SERVICE_USER" -- env GEO_DB_PATH="$DB_PATH" "$APP_DIR/venv/bin/python" "$APP_DIR/manage_db.py" init
runuser -u "$SERVICE_USER" -- env GEO_DB_PATH="$DB_PATH" "$APP_DIR/venv/bin/python" "$APP_DIR/manage_db.py" check

install -m 0644 deploy/geo-check.service /etc/systemd/system/geo-check.service
install -m 0644 deploy/nginx-geo.conf /etc/nginx/conf.d/$DOMAIN.conf
install -m 0644 deploy/nginx-admin.conf /etc/nginx/conf.d/$ADMIN_DOMAIN.conf

systemctl daemon-reload
systemctl enable --now geo-check
nginx -t
systemctl reload nginx

echo "GEO service deployed for http://$DOMAIN"
echo "Database initialized at $DB_PATH"
echo "Next: certbot --nginx -d $DOMAIN"
echo "Admin TLS: certbot --nginx -d $ADMIN_DOMAIN"
echo "WeChat notify URL: https://$DOMAIN/api/payments/wechat/notify"
