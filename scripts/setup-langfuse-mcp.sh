#!/usr/bin/env bash
# Register the Langfuse project MCP server for Claude Code in this project.
# The key is stored in your local Claude config (scope "local"), not in the repo.
# Usage: scripts/setup-langfuse-mcp.sh            (Bearer secret key, per Langfuse docs)
#        scripts/setup-langfuse-mcp.sh --basic    (Basic public:secret, if Bearer is rejected)
set -euo pipefail

cd "$(dirname "$0")/.."
[ -f .env ] || { echo "No .env. Copy .env.example to .env and fill it in." >&2; exit 1; }
set -a; . ./.env; set +a

: "${LANGFUSE_SECRET_KEY:?LANGFUSE_SECRET_KEY missing in .env}"
: "${LANGFUSE_PUBLIC_KEY:?LANGFUSE_PUBLIC_KEY missing in .env}"
base="${LANGFUSE_BASE_URL:-https://cloud.langfuse.com}"

if [ "${1:-}" = "--basic" ]; then
  header="Authorization: Basic $(printf '%s:%s' "$LANGFUSE_PUBLIC_KEY" "$LANGFUSE_SECRET_KEY" | base64 | tr -d '\n')"
else
  header="Authorization: Bearer ${LANGFUSE_SECRET_KEY}"
fi

claude mcp remove langfuse --scope local >/dev/null 2>&1 || true
claude mcp add --transport http --scope local langfuse "${base%/}/api/public/mcp" --header "$header"

echo "Registered. Restart Claude Code (or run /mcp) and ask: list all prompts in the project."
