#!/bin/bash
# Installed once as /usr/local/sbin/gliver-deploy, forced command for the CI key.
set -euo pipefail
umask 077
read -r action revision extra <<< "${SSH_ORIGINAL_COMMAND:-}"
[[ "$action" == deploy && "$revision" =~ ^[0-9a-f]{40}$ && -z "${extra:-}" ]] || { echo 'Invalid deployment request'; exit 2; }
exec 9>/run/lock/gliver-deploy.lock
flock -w 120 9
root=/opt/gliver
image="gliver:$revision"
work=$(mktemp -d /run/gliver-deploy.XXXXXX)
trap 'rm -rf -- "$work"' EXIT
gzip -d | docker load
[[ $(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image") == "$revision" ]]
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
# Keep the active release, its rollback image and the initial bootstrap only.
while IFS= read -r candidate; do
  [[ "$candidate" == "$image" || "$candidate" == "$previous" || "$candidate" == 'gliver:bootstrap' ]] && continue
  [[ "${candidate#gliver:}" =~ ^[0-9a-f]{40}$ ]] || continue
  docker image rm "$candidate" || true
done < <(docker image ls gliver --format '{{.Repository}}:{{.Tag}}')
echo "Deployed $revision"
