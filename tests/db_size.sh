#!/bin/sh
# read_size on a real MariaDB (and PostgreSQL's helper stood in for). CODE=<folder with history_tiers> to check another copy.
# Each run gets its own network and database, so runs can go side by side. Offline: the network has no way out.
cd "$(dirname "$0")/.."; code=${CODE:-$PWD/custom_components}; n=htdb-$$-$(date +%s%N | tail -c 7)
docker network create --internal "$n" >/dev/null
# HT_SCRATCH=<folder>: the container's /tmp goes there (on its own disk), as this user so it can be removed afterwards
S=""; if [ -n "$HT_SCRATCH" ]; then t=$(mktemp -d "$HT_SCRATCH/d.XXXXXX"); S="-v $t:/tmp --user $(id -u):$(id -g) -e HOME=/tmp"; fi
trap 'docker rm -fv "$n-db" >/dev/null 2>&1; docker network rm "$n" >/dev/null 2>&1; [ -n "$t" ] && rm -rf "$t"' EXIT
docker run -d --name "$n-db" --network "$n" --network-alias db --tmpfs /var/lib/mysql:size=1g ${CPUSET:+--cpuset-cpus "$CPUSET"} -e MARIADB_ALLOW_EMPTY_ROOT_PASSWORD=1 -e MARIADB_DATABASE=ht \
  mariadb:11.8 >/dev/null
docker run --rm --init $S --network "$n" ${CPUSET:+--cpuset-cpus "$CPUSET"} -v "$PWD/tests/full:/h:ro" -v "$code:/code:ro" -e CODE=/code -w /tmp \
  --entrypoint timeout ${HA_IMAGE:-ghcr.io/home-assistant/home-assistant:2026.12.2} -k 2 ${DB_TIMEOUT:-150} python3 -u /h/db_size.py
