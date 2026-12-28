#!/bin/sh
# Fresh made-up history and no settings. Usage: tests/reset.sh sqlite|maria [scale, e.g. 0.05]
set -e; cd "$(dirname "$0")/.."; i=$1; port=18123; [ "$i" = maria ] && port=18124; C="docker compose -f tests/compose.yml"
$C stop ha-$i; sed -i "s/purge_keep_days: .*/purge_keep_days: 36500/" tests/run/$i/configuration.yaml 2>/dev/null || $C run --rm --no-deps --entrypoint sed ha-$i -i "s/purge_keep_days: .*/purge_keep_days: 36500/" /config/configuration.yaml
if [ "$i" = maria ]; then U='mysql://root@db/homeassistant?charset=utf8mb4'; docker exec ht-db mariadb -e 'drop database homeassistant; create database homeassistant character set utf8mb4 collate utf8mb4_unicode_ci'; else U='sqlite:////config/home-assistant_v2.db'; fi
$C run --rm --no-deps --entrypoint sh ha-$i -c 'rm -f /config/home-assistant_v2.db* /config/.storage/history_tiers* /config/.storage/core.entity_registry /config/.storage/core.device_registry'
$C run --rm --no-deps --entrypoint python3 ha-$i -c "import json; f='/config/.storage/core.config_entries'; d=json.load(open(f)); d['data']['entries']=[e for e in d['data']['entries'] if e['domain']!='history_tiers']; json.dump(d,open(f,'w'))"  # a new install: the entry would say there was a file
$C start ha-$i; python3 tests/setup.py $port fake_house history_tiers; sleep 15; $C stop ha-$i
$C run --rm --no-deps -v "$PWD/tests/tools:/tools:ro" --entrypoint python3 ha-$i /tools/seed.py "$U" 400 "${2:-1}"
$C start ha-$i; python3 tests/setup.py $port
