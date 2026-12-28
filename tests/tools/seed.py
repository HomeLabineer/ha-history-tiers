"""Fill a stopped test instance with made-up history. Usage: seed.py <db_url> <days> [scale]"""
import importlib.util, json, random, sys, time
from sqlalchemy import MetaData, create_engine, func, insert, select
spec = importlib.util.spec_from_file_location("c", "/config/custom_components/fake_house/const.py"); c = importlib.util.module_from_spec(spec); spec.loader.exec_module(c)
url, days = sys.argv[1], int(sys.argv[2]); scale = float(sys.argv[3]) if len(sys.argv) > 3 else 1; e = create_engine(url); md = MetaData(); md.reflect(e); T = md.tables
now = time.time() - 3600; random.seed(7)
VAL = {"temp": lambda: f"{random.uniform(60,75):.1f}", "hum": lambda: str(random.randint(30,60)), "power": lambda: str(random.choice([0,0,1,450])), "onoff": lambda: random.choice(["on","off"]), "lock": lambda: random.choice(["locked","unlocked"]), "cover": lambda: random.choice(["open","closed"]), "hvac": lambda: random.choice(["heat","off"]), "gps": lambda: random.choice(["home","not_home"]), "n": lambda: str(random.randint(1,9999))}
ents = [(f"{d}.{o}", n, k) for _a, _d, es in c.DEVICES for d, o, _n, n, k in es] + c.GONE
with e.begin() as db:
    S, M, A = T["states"], T["states_meta"], T["state_attributes"]
    aid = (db.execute(select(func.max(A.c.attributes_id))).scalar() or 0)
    total = 0
    for eid, per_day, kind in ents:
        mid = db.execute(select(M.c.metadata_id).where(M.c.entity_id == eid)).scalar() or db.execute(insert(M).values(entity_id=eid)).inserted_primary_key[0]
        ts = sorted(random.uniform(now - days*86400, now) for _ in range(max(days // 4, int(per_day*days*scale)))); rows, arows = [], []
        aid += 1; shared = aid; db.execute(insert(A).values(attributes_id=aid, hash=aid, shared_attrs=json.dumps({"friendly_name": eid})))
        for t in ts:
            a = shared
            if kind == "gps":
                aid += 1; a = aid; arows.append({"attributes_id": aid, "hash": aid, "shared_attrs": json.dumps({"source_type":"gps","latitude":round(random.uniform(-1,1),4),"longitude":round(random.uniform(-1,1),4),"gps_accuracy":random.randint(5,60)})})
            rows.append({"metadata_id": mid, "state": VAL[kind](), "last_updated_ts": t, "attributes_id": a, "origin_idx": 0})
        for i in range(0, len(arows), 5000): db.execute(insert(A), arows[i:i+5000])
        for i in range(0, len(rows), 5000): db.execute(insert(S), rows[i:i+5000])
        total += len(rows)
    ET, EV = T["event_types"], T["events"]
    et = db.execute(insert(ET).values(event_type="dev_event")).inserted_primary_key[0]
    ev = [{"event_type_id": et, "time_fired_ts": random.uniform(now-days*86400, now), "origin_idx": 0} for _ in range(50*days)]
    for i in range(0, len(ev), 5000): db.execute(insert(EV), ev[i:i+5000])
    SM, ST = T["statistics_meta"], T["statistics_short_term"]; n = 0
    for sid in ("sensor.kitchen_temperature", "sensor.washer_power"):
        mid = db.execute(select(SM.c.id).where(SM.c.statistic_id == sid)).scalar()
        if mid is None:
            v = {"statistic_id": sid, "source": "recorder", "has_mean": True, "has_sum": False, "mean_type": 1, "unit_of_measurement": "x"}
            mid = db.execute(insert(SM).values({k: x for k, x in v.items() if k in SM.c})).inserted_primary_key[0]
        base = int(now // 300) * 300; st = [{"metadata_id": mid, "start_ts": base - 300*i, "created_ts": base - 300*i + 310, "mean": random.uniform(0, 80)} for i in range(50, days*288)]
        for i in range(0, len(st), 5000): db.execute(insert(ST), st[i:i+5000])
        n += len(st)
print("states", total, "events", len(ev), "5-minute statistics", n)
