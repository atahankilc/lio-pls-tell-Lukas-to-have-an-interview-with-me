#!/usr/bin/env bash
# Download the current state of the Acme portal into data/ (gitignored).
# Usage: scripts/sync-portal.sh
set -euo pipefail

cd "$(dirname "$0")/.."
[ -f .env ] || { echo "No .env. Copy .env.example to .env and fill it in." >&2; exit 1; }
set -a; . ./.env; set +a

: "${ACME_PORTAL_URL:?ACME_PORTAL_URL missing in .env}"
: "${ACME_PORTAL_TOKEN:?ACME_PORTAL_TOKEN missing in .env}"

mkdir -p data
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

auth="Authorization: Bearer ${ACME_PORTAL_TOKEN}"

echo "Fetching file list..."
curl -fsS -H "$auth" "${ACME_PORTAL_URL}/api/v1/files" -o "$tmp/files.json"

if [ -f data/files.json ]; then
  cp data/files.json data/files.prev.json
fi

echo "Fetching archive..."
curl -fsS -H "$auth" "${ACME_PORTAL_URL}/api/v1/archive.zip" -o "$tmp/archive.zip"

rm -rf "$tmp/x" && mkdir "$tmp/x"
unzip -q "$tmp/archive.zip" -d "$tmp/x"
[ -d "$tmp/x/acme-data" ] || { echo "Archive has no acme-data/ folder; layout changed?" >&2; exit 1; }

rm -rf data/acme-data
mv "$tmp/x/acme-data" data/acme-data
mv "$tmp/files.json" data/files.json
date -u +"%Y-%m-%dT%H:%M:%SZ" > data/last-sync.txt

python3 -I - <<'PY'
import json, os
new = {f["path"]: f["sha256"] for f in json.load(open("data/files.json"))["files"]}
print(f"{len(new)} files in portal.")
if os.path.exists("data/files.prev.json"):
    old = {f["path"]: f["sha256"] for f in json.load(open("data/files.prev.json"))["files"]}
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = sorted(p for p in new if p in old and new[p] != old[p])
    print(f"Since last sync: {len(added)} added, {len(changed)} changed, {len(removed)} removed.")
    for label, items in (("+", added), ("~", changed), ("-", removed)):
        for p in items[:40]:
            print(f"  {label} {p}")
PY
echo "Done. Data is in data/acme-data/"
