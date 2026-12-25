#!/usr/bin/env bash
# Run from the repository root on the Actions runner, once per deployment phase.
set -euo pipefail
umask 077
case "${1:-}" in
  init|release) phase=$1 ;;
  *) echo 'Usage: bash deploy/ci-ssh.sh init|release' >&2; exit 2 ;;
esac

target="${DEPLOY_USER:?}@${DEPLOY_HOST:?}"
work=$(mktemp -d "${RUNNER_TEMP:?}/jb.XXXXXXXX")
options=(
  -o "Port=${DEPLOY_PORT:?}" -o BatchMode=yes -o StrictHostKeyChecking=yes
  -o IdentitiesOnly=yes -o "ControlPath=$work/socket"
)
cleanup() {
  local status=$?
  ssh -O exit "${options[@]}" "$target" >/dev/null 2>&1 || true
  if [[ $status != 0 && -s "$work/connect.log" ]]; then
    cat "$work/connect.log" >&2
  fi
  rm -rf "$work"
}
trap cleanup EXIT

# Only the command-free handshake may be replayed. Even exit 255 from an
# established session can mean a migration has already started on the server.
connect() {
  local attempt status delay
  for attempt in 1 2 3; do
    if LC_ALL=C ssh -MNf "${options[@]}" -o ControlPersist=60s -o ConnectTimeout=15 \
         -o ServerAliveInterval=15 -o ServerAliveCountMax=4 "$target" 2>"$work/connect.log"; then
      return 0
    else
      status=$?
    fi
    if [[ $status != 255 || $attempt == 3 ]] ||
       ! grep -Eiq 'connection (closed|reset|refused|timed out)|operation timed out' "$work/connect.log"; then
      echo "::error::SSH connection failed during $phase before remote commands ran." >&2
      return "$status"
    fi
    cat "$work/connect.log" >&2
    delay=$((5 * attempt))
    echo "::warning::SSH connection interrupted during $phase (attempt $attempt/3). Retrying in ${delay}s." >&2
    sleep "$delay"
  done
}

connect
echo "SSH connected for $phase."
# If the master disappears, fail instead of silently opening another connection.
channel=("${options[@]}" -o ProxyCommand=false)
remote() {
  # The caller constructs one quoted command for the remote login shell.
  # shellcheck disable=SC2029
  ssh "${channel[@]}" "$target" "$1"
}

if [[ $phase == init ]]; then
  remote 'docker compose version </dev/null && command -v python3 && command -v flock && command -v curl && bash -s' \
    < deploy/init-production.sh
  exit 0
fi

release="/opt/jinbang/releases/$GITHUB_SHA-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
printf '%s\n' "JB_API_IMAGE=$IMAGE_PREFIX-api:$GITHUB_SHA" \
  "JB_WEB_IMAGE=$IMAGE_PREFIX-web:$GITHUB_SHA" \
  "JB_POSTGRES_IMAGE=$JB_POSTGRES_IMAGE" "JB_REDIS_IMAGE=$JB_REDIS_IMAGE" > "$work/release.env"
remote "mkdir -p '$release'"
echo 'Uploading release files.'
scp "${channel[@]}" deploy/compose.prod.yml deploy/deploy.sh "$work/release.env" "$target:$release/"

# Expand the positional parameters only on the server. Never put the password in argv.
# shellcheck disable=SC2016
printf -v remote_deploy '%q ' bash -c '
  set -Eeuo pipefail
  umask 077
  DOCKER_CONFIG=$(mktemp -d)
  export DOCKER_CONFIG
  cleanup() { rm -rf "$DOCKER_CONFIG"; }
  trap cleanup EXIT
  docker login "$1" -u "$2" --password-stdin
  bash "$3/deploy.sh" "$3"
' bash "$REGISTRY" "$REGISTRY_USERNAME" "$release"
echo 'Starting remote deployment. This command will not be retried.'
printf '%s' "$REGISTRY_PASSWORD" | remote "$remote_deploy"
