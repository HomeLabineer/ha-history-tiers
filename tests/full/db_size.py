"""read_size on MariaDB (a real server) and PostgreSQL (HA's helper stood in for, with the return it documents: no free space).

SQLite is covered by the contract; these branches only run on the other databases. Expected values come from information_schema,
worked out here the way HA documents it (data + indexes + free space; free summed with file-per-table), and from on_this_disk:
the disk is only measured when the database is on this computer (a local host name).
Run by tests/db_size.sh; prints BROKEN lines like the contract, then "db size ok".
"""
import os, shutil, sys, time, types

os.makedirs("/tmp/x/custom_components", exist_ok=True)
shutil.copytree(os.environ.get("CODE", "/code") + "/history_tiers", "/tmp/x/custom_components/history_tiers", dirs_exist_ok=True)
open("/tmp/x/custom_components/__init__.py", "a").close()
sys.path.insert(0, "/tmp/x")

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import custom_components.history_tiers.engine as E  # noqa: E402

bad = []


def ck(good, what):
    if not good:
        bad.append(what); print(f"BROKEN db_size: {what}", flush=True)


URL = "mysql://root@db/ht?charset=utf8mb4"
for _ in range(60):
    try:
        eng = create_engine(URL); eng.connect().close(); break
    except Exception:  # noqa: BLE001
        time.sleep(1)
with eng.begin() as c:
    c.execute(text("DROP TABLE IF EXISTS states")); c.execute(text("DROP TABLE IF EXISTS events"))
    c.execute(text("CREATE TABLE states (id INT AUTO_INCREMENT PRIMARY KEY, v VARCHAR(255), KEY v (v)) ENGINE=InnoDB"))
    c.execute(text("CREATE TABLE events (id INT AUTO_INCREMENT PRIMARY KEY, v TEXT) ENGINE=InnoDB"))


def expected():
    with eng.connect() as c:
        rows = c.execute(text("SELECT data_length + index_length, data_free FROM information_schema.tables WHERE table_schema = DATABASE()")).all()
        per_table = c.execute(text("SELECT @@innodb_file_per_table")).scalar_one()
    free = sum(int(f or 0) for _, f in rows) if per_table else max((int(f or 0) for _, f in rows), default=0)
    return sum(int(s or 0) for s, _ in rows) + free, free


def inst(url, dialect):
    return types.SimpleNamespace(db_url=url, dialect_name=dialect, get_session=lambda: Session(eng))


def size(url, dialect):
    try:
        got = E.read_size(inst(url, dialect), "/tmp")
        ck(isinstance(got, E.Size), f"{dialect} {url.split('@')[1]}: gave {got!r}, not a size")
        return got if isinstance(got, E.Size) else None
    except Exception as err:  # noqa: BLE001
        ck(False, f"{dialect} {url.split('@')[1]}: crashed: {type(err).__name__}: {str(err)[:80]}"); return None


def compare(state):
    disk = shutil.disk_usage("/tmp")
    for url, measured in (("mysql://root@db/ht", False), ("mysql://root@localhost/ht", True), ("mysql://root@127.0.0.1/ht", True), ("mysql://root@core-mariadb/ht", True)):
        for _ in range(120):  # MariaDB gives back the room of deleted rows in the background: only figures that stood still can be compared
            total, free = expected()
            got = size(url, "mysql")
            if got is None or expected() == (total, free):
                break
            time.sleep(.5)
        if got is None:
            continue
        what = f"MariaDB {state}, host {url.split('@')[1].split('/')[0]}"
        ck((got.file, got.reusable) == (total, free), f"{what}: file {got.file}, free {got.reusable}; information_schema says {total}, {free}")
        ck((got.disk_total is not None) == measured, f"{what}: disk {'not ' if measured else ''}measured: {got.disk_total}, {got.disk_free}")
        if measured and got.disk_total is not None:
            ck(got.disk_total == disk.total, f"{what}: disk total {got.disk_total}, should be {disk.total}")


# 1. A new database: InnoDB has no free room yet
with eng.connect() as c:
    c.execute(text("ANALYZE TABLE states, events"))
compare("new")
ck(expected()[1] == 0, f"the new database already has free room ({expected()[1]}), so 'free or 0' isn't tested at 0")
# 2. Rows written, then most deleted: the room they leave is free room inside the file
with eng.begin() as c:
    c.execute(text("INSERT INTO events (v) SELECT REPEAT('x', 4000) FROM seq_1_to_20000"))
with eng.begin() as c:
    c.execute(text("DELETE FROM events WHERE id > 1000"))
with eng.connect() as c:
    c.execute(text("ANALYZE TABLE states, events"))
for _ in range(120):  # the same background work has to have begun
    if expected()[1] > 0:
        break
    time.sleep(.5)
ck(expected()[1] > 0, "deleting 19000 rows left no free room, so free space isn't tested above 0")
compare("after deleting")

# 3. PostgreSQL: HA's helper gives no free space (None); it must count as 0, never crash
real = E.database_usage._postgresql_table_bytes  # noqa: SLF001
E.database_usage._postgresql_table_bytes = lambda session: ({"states": 600, "events": 300}, 1000, None)  # noqa: SLF001
for url, measured in (("postgresql://u@pg/ht", False), ("postgresql://u@localhost/ht", True)):
    got = size(url, "postgresql")
    if got is not None:
        what = f"PostgreSQL, host {url.split('@')[1].split('/')[0]}"
        ck((got.file, got.reusable) == (1000, 0), f"{what}: file {got.file}, free {got.reusable}; should be 1000, 0")
        ck((got.disk_total is not None) == measured, f"{what}: disk {'not ' if measured else ''}measured")
E.database_usage._postgresql_table_bytes = real  # noqa: SLF001

# 4. The last revision with more rows than one page: the second question to the database must not come while the first still has rows
# to give, which MariaDB refuses ("Commands out of sync")
import json  # noqa: E402
from homeassistant.components.recorder.db_schema import Base, EventData, Events, EventTypes, States, StatesMeta  # noqa: E402
with eng.begin() as c:
    c.execute(text("DROP TABLE states")); c.execute(text("DROP TABLE events"))
Base.metadata.create_all(eng)
with Session(eng) as s:
    s.add_all([StatesMeta(metadata_id=1, entity_id="sensor.rev"), EventTypes(event_type_id=1, event_type="rev"), EventData(data_id=1, hash=1, shared_data=json.dumps({"marker": 250}))]); s.flush()
    s.add_all([States(metadata_id=1, state=str(n), last_updated_ts=float(n)) for n in range(1, 251)]); s.add(Events(event_type_id=1, data_id=1, time_fired_ts=250.0, origin_idx=0)); s.commit()
for what, more in (("250 numbers", 0), ("250 rows without a number on top", 250)):
    with Session(eng) as s:
        s.add_all([States(metadata_id=1, state="unavailable", last_updated_ts=300.0) for _ in range(more)]); s.commit()
    try:
        got = E.read_last_number(inst("mysql://root@db/ht", "mysql"), "sensor.rev", "rev"); ck(got == 250, f"{what}: read {got}, not 250")
    except Exception as err:  # noqa: BLE001
        ck(False, f"{what}: the last revision can't be read: {type(err).__name__}: {str(err)[:90]}")

print("FAILED" if bad else "db size ok", flush=True)
sys.exit(1 if bad else 0)
