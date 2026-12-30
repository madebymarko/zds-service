#!/bin/bash
# Put the committed code (HEAD) on the live server:  infra/deploy/deploy.sh
# ZDS_HOST and ZDS_KEY override the server and the SSH key.
set -euo pipefail
host="${ZDS_HOST:-ubuntu@zds.codepoint.space}"
key="${ZDS_KEY:-$HOME/.ssh/zds_lightsail}"
# The server is known by its name, even when ZDS_HOST is its IP address.
remote() { ssh -i "$key" -o HostKeyAlias=zds.codepoint.space -o ConnectTimeout=15 "$host" "$@"; }
cd "$(git rev-parse --show-toplevel)"
[ -z "$(git status --porcelain)" ] || echo "Note: uncommitted changes are not deployed."
echo "Deploying $(git log -1 --format='%h %s') to $host"

git archive HEAD | remote '
  set -e
  rm -rf /opt/zds/next && mkdir /opt/zds/next && tar -x -C /opt/zds/next'
remote '
  set -e
  cd /opt/zds
  rm -rf app && mv next app
  mkdir -p sites  # other sites on this server: see the Caddyfile
  docker network inspect edge >/dev/null 2>&1 || docker network create edge >/dev/null
  install -m 755 app/infra/deploy/backup.sh /opt/zds/backup.sh
  c="docker compose --env-file /opt/zds/.env -f app/infra/deploy/docker-compose.yml"
  # Built one at a time: the server is small, and the web build needs the API image.
  # The old version keeps running until both have built.
  $c build api
  $c build web
  [ -z "$($c ps -q db)" ] || ./backup.sh
  $c up -d --remove-orphans
  docker image prune -f >/dev/null
  $c ps'
