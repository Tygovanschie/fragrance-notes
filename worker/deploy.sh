#!/bin/sh
# Deploys the website's own files and the alerts Worker. Run on the server from a copy of the repo's site/ and worker/
# folders:  sh worker/deploy.sh [--dry-run]
# 1. site/ is copied to ~/fragrance-api/site, where the API server serves it (app.py static_get; mounted read-only).
#    Since 2026-12-06 fragrancenotes.app goes through the tunnel to that server, not through a Worker.
# 2. The Worker (worker.js: only the 5-minute health check and the emails) is deployed with Wrangler in a throwaway
#    Node container. ~/site-deploy.env holds CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID, ALERT_EMAIL and STATE_KV_ID;
#    the token is never printed, and the alert address only goes into a generated config that isn't committed.
set -eu
cd "$(dirname "$0")/.."
target="${SITE_TARGET:-$HOME/fragrance-api/site}"
if [ "${1:-}" != "--dry-run" ]; then
  mkdir -p "$target"
  rsync -a --delete --exclude index.html site/ "$target/"
  echo "site files copied to $target ($(find "$target" -type f | wc -l) files)"
fi
envfile="${SITE_DEPLOY_ENV:-$HOME/site-deploy.env}"
get() { sed -n "s/^$1=//p" "$envfile" | tr -d '\r'; }
alert=$(get ALERT_EMAIL)
kv=$(get STATE_KV_ID)
if [ -z "$alert" ] || [ -z "$kv" ]; then
  echo "ALERT_EMAIL and STATE_KV_ID must be set in $envfile" >&2
  exit 1
fi
# The key of the private review page (made by the API next to its database, see gate.py): the daily email links to
# the page with it. It only goes into the generated config, and is hidden in the output below like the address.
review=$(tr -cd 'A-Za-z0-9_-' < "${REVIEW_KEY_FILE:-$HOME/fragrance-api/data/review.key}" 2>/dev/null || true)
review=${review:-__REVIEW_KEY__}
sed -e "s|__ALERT_EMAIL__|$alert|g" -e "s|__STATE_KV_ID__|$kv|g" -e "s|__REVIEW_KEY__|$review|g" \
  worker/wrangler.jsonc > worker/wrangler.deploy.jsonc
log=$(mktemp)
status=0
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp --env-file "$envfile" -e WRANGLER_SEND_METRICS=false \
  -v "$PWD/worker:/w/worker" -w /w/worker \
  node:22-alpine npx --yes wrangler@4.42.0 deploy --config wrangler.deploy.jsonc ${1:+"$1"} > "$log" 2>&1 || status=$?
sed -E -e 's/cfut_[A-Za-z0-9_]+/[hidden]/g' -e "s|$alert|[alert address]|g" -e "s|$review|[review key]|g" "$log"
rm -f "$log" worker/wrangler.deploy.jsonc
exit $status
