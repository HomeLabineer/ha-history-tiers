#!/bin/sh
# The contract check in a real, offline Home Assistant. CODE=<folder with history_tiers> checks another copy.
# HA_IMAGE=<image> NEW_VERSION=1 tries a Home Assistant version that isn't on the list of checked ones yet.
cd "$(dirname "$0")/.."; mkdir -p tests/run; code=${CODE:-$PWD/custom_components}
# HT_SCRATCH=<folder>: the container's /tmp goes there (on its own disk), as this user so it can be removed afterwards
S=""; if [ -n "$HT_SCRATCH" ]; then t=$(mktemp -d "$HT_SCRATCH/c.XXXXXX"); S="-v $t:/tmp --user $(id -u):$(id -g) -e HOME=/tmp"; fi
trap '[ -n "$t" ] && rm -rf "$t"' EXIT
docker run --rm --init $S --cpu-shares 128 ${CPUSET:+--cpuset-cpus "$CPUSET"} --network none -v "$PWD/tests/full:/h:ro" -v "$code:/code:ro" -e CODE=/code -e CONTRACT_ONLY -e NEW_VERSION -e PYTHONHASHSEED=${PYTHONHASHSEED:-0} -e PYTHONPATH=/h -w /tmp --entrypoint timeout ${HA_IMAGE:-ghcr.io/home-assistant/home-assistant:2026.12.2} -k 2 ${CONTRACT_TIMEOUT:-150} python3 -u /h/contract.py 2>"${ERR:-$PWD/tests/run/contract.err}"
