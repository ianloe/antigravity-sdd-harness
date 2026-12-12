#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${1:-.env}"

gen_secret() {
  python3 -c "import secrets; print(secrets.token_urlsafe(36))"
}

STUDIO_PASSWORD="$(gen_secret)"
RUNNER_TOKEN="$(gen_secret)"
CHECKER_TOKEN="$(gen_secret)"

umask 077
cat > "$ENV_FILE" <<EOF
STUDIO_PASSWORD=${STUDIO_PASSWORD}
RUNNER_TOKEN=${RUNNER_TOKEN}
CHECKER_TOKEN=${CHECKER_TOKEN}
AGENT_BACKEND=live
EOF
chmod 600 "$ENV_FILE"
echo "Wrote random secrets to $ENV_FILE (mode 0600)."
