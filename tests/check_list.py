"""Is this Home Assistant version on every list of checked versions, and are the lists good for another month? Trimming stops for
everybody when they aren't. Usage: check_list.py <version>"""
import datetime, glob, json, os, sys
month = ".".join(sys.argv[1].split(".")[:2]); soon = (datetime.date.today() + datetime.timedelta(days=30)).isoformat(); bad = 0
for path in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tested", "*.json"))):
    d = json.load(open(path)); name = os.path.basename(path)
    if month not in d["versions"]: bad = 1; print(f"{name}: Home Assistant {month} isn't on it")
    if d["valid_until"] < soon: bad = 1; print(f"{name}: runs out on {d['valid_until']}")
print("Update the list if every check passed." if bad else "The lists are up to date."); sys.exit(bad)
