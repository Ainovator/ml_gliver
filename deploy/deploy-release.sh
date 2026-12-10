#!/bin/bash
# Installed once as /usr/local/sbin/gliver-deploy, forced command for the CI key.
set -euo pipefail
umask 077
read -r action revision extra <<< "${SSH_ORIGINAL_COMMAND:-}"
[[ "$action" == deploy && "$revision" =~ ^[0-9a-f]{40}$ && -z "${extra:-}" ]] || { echo 'Invalid deployment request'; exit 2; }
exec 9>/run/lock/gliver-deploy.lock
flock -w 120 9
root=/opt/gliver
image="ghcr.io/ainovator/gliver-dashboard:$revision"
work=$(mktemp -d /run/gliver-deploy.XXXXXX)
trap 'rm -rf -- "$work"' EXIT
cat > "$work/auth.json"
user=$(jq -er .user "$work/auth.json")
jq -er .token "$work/auth.json" | docker --config "$work/docker" login ghcr.io -u "$user" --password-stdin
docker --config "$work/docker" pull "$image"
[[ $(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image") == "$revision" ]]
docker --config "$work/docker" logout ghcr.io >/dev/null
release="$root/releases/$revision"
mkdir -p "$release"
curl --fail --silent --show-error --location "https://codeload.github.com/Ainovator/ml_gliver/tar.gz/$revision" -o "$work/source.tar.gz"
tar -xzf "$work/source.tar.gz" --strip-components=1 -C "$release"
cp "$root/.env" "$work/previous.env"
cp "$root/compose.yaml" "$work/previous.compose.yaml"
previous=$(sed -n 's/^GLIVER_IMAGE=//p' "$root/.env")
cp "$release/deploy/compose.yaml" "$root/compose.yaml"
sed "s|^GLIVER_IMAGE=.*|GLIVER_IMAGE=$image|" "$work/previous.env" > "$root/.env"
cd "$root"
rollback() {
  echo 'Deployment failed; restoring previous application image'
  cp "$work/previous.env" "$root/.env"
  cp "$work/previous.compose.yaml" "$root/compose.yaml"
  docker compose up -d --wait --wait-timeout 180 app worker proxy || true
}
if ! docker compose run --rm --no-deps app python deploy/migrate.py; then rollback; exit 1; fi
if ! docker compose up -d --wait --wait-timeout 180 app worker proxy; then rollback; exit 1; fi
if ! curl --fail --silent http://127.0.0.1:8080/health; then rollback; exit 1; fi
printf '%s\n' "$previous" > "$root/previous-image"
printf '%s\n' "$image" > "$root/current-image"
ln -sfn "$release" "$root/current"
echo "Deployed $revision"
