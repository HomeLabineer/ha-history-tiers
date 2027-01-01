"""Is this Home Assistant version on the newest release line's list of checked versions, and is that list good for another month?
Trimming stops for everybody on it when it isn't. Older lines keep the list they have: those on it are told to update.
Usage: check_list.py <version>"""
import datetime, json, pathlib, sys
month = ".".join(sys.argv[1].split(".")[:2]); soon = (datetime.date.today() + datetime.timedelta(days=30)).isoformat(); bad = 0
path = max((pathlib.Path(__file__).resolve().parent.parent / "tested").glob("*.json"), key=lambda p: tuple(map(int, p.stem.split("."))))
d = json.loads(path.read_text())
if month not in d["versions"]: bad = 1; print(f"{path.name}: Home Assistant {month} isn't on it")
if d["valid_until"] < soon: bad = 1; print(f"{path.name}: runs out on {d['valid_until']}")
print("Update the list if every check passed." if bad else f"{path.name} is up to date."); sys.exit(bad)
