#!/bin/sh
echo "=== Nginx Entrypoint ==="
echo "ACTIVE_POOL: ${ACTIVE_POOL}"
echo "PORT: ${PORT:-3000}"

# Default to port 3000 if not set
PORT="${PORT:-3000}"

# Validate PORT is numeric
if [ -n "${PORT##*[!0-9]*}" ]; then
    echo "Port is valid: $PORT"
else
    echo "ERROR: PORT must be a numeric value, got: $PORT"
    exit 1
fi

# Determine BACKUP_POOL
if [ "$ACTIVE_POOL" = "blue" ]; then
    BACKUP_POOL="green"
elif [ "$ACTIVE_POOL" = "green" ]; then
    BACKUP_POOL="blue"
else
    echo "ERROR: ACTIVE_POOL must be 'blue' or 'green', got: ${ACTIVE_POOL}"
    exit 1
fi

echo "BACKUP_POOL: ${BACKUP_POOL}"

# Export variables for envsubst
export ACTIVE_POOL BACKUP_POOL PORT

# Generate nginx.conf from template. Use a whitelist so we only substitute the
# intended environment variables (ACTIVE_POOL, BACKUP_POOL, PORT). This prevents
# envsubst from replacing nginx runtime variables like $remote_addr, $request, etc.
envsubst '$ACTIVE_POOL $BACKUP_POOL $PORT' < /etc/nginx/nginx.conf.template > /etc/nginx/nginx.conf

echo "=== Generated Nginx Config ==="
cat /etc/nginx/nginx.conf

# Ensure log directory exists
mkdir -p /var/log/nginx
touch /var/log/nginx/access.log /var/log/nginx/error.log
# Try to set ownership to nginx user/group (may be a no-op on some host mounts)
chown -R nginx:nginx /var/log/nginx 2>/dev/null || true
# Make logs writable by nginx workers; on Windows-hosted mounts ownership may not apply,
# so set permissive mode so the process in-container can append.
chmod 666 /var/log/nginx/access.log /var/log/nginx/error.log

# If the image or other startup steps created symlinks (e.g. to /dev/stdout),
# replace them with real files so a sidecar can tail them.
if [ -L /var/log/nginx/access.log ]; then
    rm -f /var/log/nginx/access.log
    touch /var/log/nginx/access.log
    chmod 666 /var/log/nginx/access.log
fi
if [ -L /var/log/nginx/error.log ]; then
    rm -f /var/log/nginx/error.log
    touch /var/log/nginx/error.log
    chmod 666 /var/log/nginx/error.log
fi

# Test config and start nginx
nginx -t && exec nginx -g 'daemon off;'
