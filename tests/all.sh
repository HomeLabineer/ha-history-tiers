#!/bin/sh
# Every check, several at once. Needs Docker and Node. Usage: tests/all.sh [how many at once]
# HA_IMAGE=ghcr.io/home-assistant/home-assistant:beta NEW_VERSION=1 tests/all.sh tries a Home Assistant version that isn't on the list yet.
cd "$(dirname "$0")/.." || exit 1; mkdir -p tests/run; n=${1:-4}; out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
docker pull -q "${HA_IMAGE:-ghcr.io/home-assistant/home-assistant:2026.12.2}" >/dev/null || exit 1
areas=$(cd tests/full && ls contract_*.py | sed 's/contract_\(.*\)\.py/\1/')
{ [ -n "$SKIP_PANEL" ] || echo panel; echo database; echo ledger; echo fuzz; for a in core $areas; do echo "$a"; done; } | OUT="$out" xargs -P "$n" -I{} sh -c '
  case {} in
    panel) node tests/panel.mjs ;;
    database) DB_TIMEOUT=400 sh tests/db_size.sh ;;
    ledger) python3 tests/fuzz_ledger.py 20000 ;;
    fuzz) sh tests/fuzz.sh ${FUZZ_SEED:-1} ${FUZZ_LIVES:-4} 40 2 ;;
    *) CONTRACT_ONLY={} CONTRACT_TIMEOUT=600 ERR="$PWD/tests/run/{}.err" sh tests/contract.sh ;;
  esac >"$OUT/{}" 2>&1 && echo "ok      {}" || { echo "FAILED  {}"; tail -25 "$OUT/{}"; touch "$OUT/failed"; }'
if [ -e "$out/failed" ]; then echo "Some checks failed."; exit 1; fi; echo "All checks passed."
