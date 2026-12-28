"""Made-up lives of a history database against the real ledger: saves, moves, renames, swaps, accepts and trims in any order.

The referee is written from the README, not from the code. It follows rows, not names: every row carries the longest promise that covers
it and only a person's decision about that entity may lower it. Usage: fuzz_ledger.py <lives> [first seed]
"""
import importlib.util, os, random, sys
spec = importlib.util.spec_from_file_location("ledger", os.environ.get("LEDGER", os.path.join(os.path.dirname(os.path.abspath(__file__)), "../custom_components/history_tiers/ledger.py"))); L = importlib.util.module_from_spec(spec); sys.modules["ledger"] = L; spec.loader.exec_module(L)
Keep, INF = L.Keep, L.FOREVER
CHOICES = [30, 60, 90, 90, 100, 365, 365, 1825, None, None]; REST = [30, 60, 90, 100, 365, 1825]  # days; None = forever (alerts only: nothing else)
class Broken(Exception): pass
def life(seed):
    R = random.Random(seed); rooms = [0, 1, 2]; log = []
    # settings: a time per room, a time for single names, and the rest (room 0 has no rule)
    settings = {"room": {1: R.choice(CHOICES), 2: R.choice(CHOICES)}, "own": {}, "rest": R.choice(REST)}
    things = {i: {"name": f"n{i}", "room": R.choice(rooms)} for i in range(4)}; tables = {i: {"name": f"n{i}", "oldest": 5000} for i in things}  # thing = entity, table = its rows in the database
    led = L.Ledger(); word = {}  # referee: table -> [days] promised
    def rule(s, t): return ("own", s["own"][t["name"]]) if t["name"] in s["own"] else ("room", s["room"][t["room"]]) if t["room"] in s["room"] else ("rest", s["rest"])
    def now(s):
        out = {t["name"]: Keep.of(rule(s, t)[1]) for t in things.values()}
        for tab in tables.values(): out.setdefault(tab["name"], Keep.of(s["own"][tab["name"]] if tab["name"] in s["own"] else s["rest"]))  # rows without an entity
        return out
    def num(k): return [k.days]
    for d in CHOICES:  # worked out here, not taken from the code
        if num(Keep.of(d)) != [INF if d is None else d]: raise Broken(f"{d} is read as {Keep.of(d)}")
    def longer(): # promises grow with whatever applies at a trim
        cur = now(settings)
        for i, tab in tables.items(): word[i] = [max(a, b) for a, b in zip(word.get(i, [0]), num(cur[tab["name"]]))]
    def look(): led.seen({tab["name"]: i for i, tab in tables.items()}, exact=True)  # every count reads which history is under which name
    def delete():
        look(); cur = now(settings); led.lengthen(cur); longer()
        for i, tab in tables.items():
            keep = led.gate(tab["name"], cur[tab["name"]])
            if word[i][0] == INF and keep is not None: raise Broken(f"seed {seed}: {tab['name']} is promised forever but may lose what is older than {keep} days\n  " + "\n  ".join(log))
            after = min(tab["oldest"], keep if keep is not None else 10**12); least = word[i][0]
            if after > max(word[i][0], 0) and word[i][0] < INF: raise Broken(f"seed {seed}: {tab['name']} should have been trimmed to {word[i][0]} but {after} is left\n  " + "\n  ".join(log))
            if after < min(tab["oldest"], least): raise Broken(f"seed {seed}: {tab['name']} cut to {after}, promised {word[i]}\n  " + "\n  ".join(log))
            tab["oldest"] = after
    def tidy():  # names without rows and without an entity are forgotten, everything else is not
        exist = {*(t["name"] for t in things.values()), *(t["name"] for t in tables.values())}; old = Keep.of(90)
        led.promises |= {"!events": old, "!stats": old, "long.gone": Keep.of(None)}; led.forget(exist); extra = {*led.promises} - exist
        if extra != {"!events", "!stats"}: raise Broken(f"seed {seed}: remembers {extra}")
        led.promises = {k: v for k, v in led.promises.items() if k in exist}
    look(); led.save({}, now(settings)); longer()  # turning it on takes a count
    for step in range(R.randint(5, 25)):
        a = R.choice(["new", "save", "save", "own", "room", "rename", "swap", "steal", "accept", "trim", "trim", "untrusted", "gone", "unseen", "unseen"]); cur = now(settings)
        if a in ("save", "own", "accept"): look()  # nobody decides without a count
        if a in ("save", "own", "untrusted"):
            s = {"room": dict(settings["room"]), "own": dict(settings["own"]), "rest": settings["rest"]}; what = R.choice(["room", "rest", "nothing"]) if a != "own" else "own"; info = what
            if what == "room": s["room"][R.choice([1, 2])] = R.choice(CHOICES)
            elif what == "rest": s["rest"] = R.choice(REST)
            elif what == "own":
                n = R.choice([t["name"] for t in things.values()])
                if n in s["own"] and R.random() < .4: del s["own"][n]
                else: s["own"][n] = R.choice(CHOICES)
                info = f"{n} {s['own'].get(n)}"
            new = now(s)
            if a == "untrusted": settings = s; led.lengthen(now(settings)); longer()  # saved over settings that can't be trusted: only longer counts
            else:
                picked = [t for t in new if t in s["own"] and s["own"].get(t) != settings["own"].get(t)]
                for i, tab in tables.items():
                    n = tab["name"]; w, o, k = word[i], num(cur[n]), num(new[n]); held = any(x < y for x, y in zip(o, w))
                    word[i] = k if n in picked else [kk if kk >= ww or (not held and kk < oo) else ww for kk, oo, ww in zip(k, o, w)]
                led.save(cur, new, picked); settings = s
            log.append(f"{a} {info} {s}")
        elif a == "room": t = R.choice(list(things.values())); t["room"] = R.choice(rooms); log.append(f"{t['name']} to room {t['room']}")
        elif a in ("rename", "swap", "steal"):
            ids = list(things); x = R.choice(ids); old = things[x]["name"]; ren = {}
            if a == "rename": ren[old] = f"m{seed % 97}_{step}"
            elif a == "swap" and len(ids) > 1: y = R.choice([i for i in ids if i != x]); ren = {old: things[y]["name"], things[y]["name"]: old}
            elif a == "steal" and len(ids) > 2: y = R.choice([i for i in ids if i != x]); ren = {old: things[y]["name"]}; del things[y]
            if not ren: continue
            names_now = {tab["name"]: i for i, tab in tables.items()}; moved = {}
            for o, n in ren.items():
                if o in names_now and (n not in names_now or n in ren): moved[names_now[o]] = n  # the database refuses to merge: those rows stay under the old name
                elif o in names_now and n in names_now: word[names_now[n]] = [max(p, q) for p, q in zip(word[names_now[n]], word[names_now[o]])]
            # names that are passed on: both get the longer promise, because the database may refuse part of a swap
            was = {i: list(w) for i, w in word.items()}
            for i, n in moved.items():
                if n in names_now: word[i] = [max(p, q) for p, q in zip(was[i], was[names_now[n]])]
            for i, n in moved.items(): tables[i]["name"] = n
            for t in things.values(): t["name"] = ren.get(t["name"], t["name"])
            led.rename(ren); settings["own"] = {ren.get(n, n): v for n, v in settings["own"].items()}; log.append(f"{a} {ren}")
        elif a == "unseen" and len(things) > 2 and (free := [i for i in things if any(x["name"] == things[i]["name"] for x in tables.values())]):
            # renamed, once or a few times, and then removed while nobody looked: only the database knows
            i = R.choice(free); tab = next(x for x in tables.values() if x["name"] == things[i]["name"]); log.append(f"{tab['name']} became away{step} and was removed, unseen"); tab["name"] = f"away{step}"; del things[i]
        elif a == "new" and len(things) < 7:  # appears without any promise; the list of held things has to cope
            i = max([*things, *tables]) + 1; things[i] = {"name": f"new{step}", "room": R.choice(rooms)}; tables[i] = {"name": f"new{step}", "oldest": 5000}; look(); led.held(now(settings)); led.gate(f"new{step}", now(settings)[f"new{step}"]); led.lengthen(now(settings)); longer(); log.append(f"new{step} in room {things[i]['room']}")
        elif a == "gone" and len(things) > 2: i = R.choice(list(things)); log.append(f"{things[i]['name']} removed"); del things[i]
        elif a == "accept":
            held = led.held(cur); shown = [n for n in held if R.random() < .6]
            for i, tab in tables.items():
                w, k = word[i], num(cur[tab["name"]]); really = any(x < y for x, y in zip(k, w))
                if really and tab["name"] not in held: raise Broken(f"seed {seed}: {tab['name']} is kept shorter than promised but isn't shown\n  " + "\n  ".join(log))
                if tab["name"] in shown: word[i] = k
            led.accept(shown, cur); log.append(f"accept {shown}")
        elif a == "trim": log.append("trim"); delete(); tidy()
        if R.random() < .2:  # a restart
            back = L.Ledger.load(led.dump(), led.dump_history(), led.dump_names()); shown = {n: k.dump() for n, k in led.promises.items()}
            if back.promises != led.promises or back.history != led.history or back.names != led.names or any(k.days >= 1e9 and isinstance(shown[n][0], int) for n, k in led.promises.items()): raise Broken(f"seed {seed}: a restart changes the promises {shown}")
            led = back.copy()
        need = led.needed(); most = max((w[0] for w in word.values()), default=0)
        if need < min(most, 36500): raise Broken(f"seed {seed}: recorder limit {need} is too short for {most}\n  " + "\n  ".join(log))
    return sum(t["oldest"] < 5000 for t in tables.values())
def file_forms():
    """Only promises as dump() writes them load: [days] or [None]. Older forms ([days, fewest], "space") count as damaged (slim-down)."""
    led = L.Ledger.load({"a": [None], "b": [90]}, {"7": [None]}, {"a": [7]})
    if {n: k.days for n, k in led.promises.items()} != {"a": INF, "b": 90} or led.dump() != {"a": [None], "b": [90]}: raise Broken(f"reads as {led.dump()}")
    for bad in (["x"], [90, 30], ["space"], [None, None], [1, 2, 3], [], 5):
        try: L.Ledger.load({"z": bad}); raise Broken(f"{bad!r} loads as a promise")
        except ValueError: pass

if __name__ == "__main__":
    try: file_forms()
    except Broken as b: print("BROKEN", b); sys.exit(1)
    n, first, trimmed = int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 0, 0
    try:
        for s in range(first, first + n): trimmed += life(s) > 0
    except Broken as b: print("BROKEN", b); sys.exit(1)
    print(f"{n} lives, nothing promised was lost ({trimmed} of them had something trimmed)")
