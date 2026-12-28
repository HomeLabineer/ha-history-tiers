#!/bin/sh
# A Home Assistant with a made-up house to click around in, on this computer only. Usage: tests/house.sh [sqlite|maria] [scale]; tests/house.sh stop
set -e; cd "$(dirname "$0")/.."; C="docker compose -f tests/compose.yml"; i=${1:-sqlite}; port=18123; url=sqlite:////config/home-assistant_v2.db
if [ "$i" = stop ]; then $C down -v; exit; fi
if [ "$i" = maria ]; then port=18124; url='mysql://root@db/homeassistant?charset=utf8mb4'; fi
mkdir -p "tests/run/$i"; [ -e "tests/run/$i/configuration.yaml" ] || printf 'homeassistant:\n  name: Demo house\ndefault_config:\nrecorder:\n  db_url: "%s"\n  purge_keep_days: 36500\n' "$url" > "tests/run/$i/configuration.yaml"
$C up -d "ha-$i"; python3 tests/setup.py $port fake_house history_tiers; sh tests/reset.sh "$i" "${2:-0.1}"
echo "Open http://127.0.0.1:$port/history-tiers. The login is in tests/.env."
