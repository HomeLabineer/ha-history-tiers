"""Random lives of the whole integration in a real Home Assistant, with things happening at the same time.

The referee follows database rows and works out by itself what applies (rule for one entity, then its room, then the rest), from the
README. Run through tests/fuzz.sh. A = "<seed> <steps>".
"""
import random
from harness import *
CH = [(45, None), (90, None), (120, None), (200, None), (365, None), (730, None), (None, None)]; INF = float("inf"); DAYS = 500  # alerts only: no floors, no "as disk space allows"
def part(c): d, f = c; return [INF, INF] if d is None else [d, min(d, f) if f else d]
async def at_once(_self, *_a): return True  # the count doesn't wait for the held recorder
async def main():
    seed_no, steps = map(int, os.environ["A"].split()); R = random.Random(seed_no); log = []; counts = {}
    h = await boot(); mod = sys.modules["custom_components.history_tiers.manager"]; space = mod.space
    reg, devs, areas = er.async_get(h), dr.async_get(h), ar.async_get(h); rooms = [None, areas.async_get_or_create("One").id, areas.async_get_or_create("Two").id]; m = lambda: h.data["history_tiers"]
    names = [f"sensor.s{i}" for i in range(5)]; room = {}; dev = {}
    for i, n in enumerate(names):
        d = devs.async_get_or_create(config_entry_id="e1", identifiers={("x", n)}, name=n); r = R.choice(rooms); devs.async_update_device(d.id, area_id=r); reg.async_get_or_create("sensor", "mqtt", n, suggested_object_id=n[7:], device_id=d.id); room[n] = r; dev[n] = d.id
    KIND = {"temperature": "climate", "signal_strength": "noise", "door": None, None: None}; only = {"sensor.st0": None, "sensor.st1": None}  # these exist only as a state; what they measure can change, and they can be offline
    def show(n, dc): only[n] = KIND.get(dc); h.states.async_set(n, "1", {"device_class": dc} if dc else {})
    await seed(h, [*names, *only], DAYS)
    for n in only: show(n, R.choice(["temperature", "signal_strength", None]))
    await drain(h); await m().async_refresh()
    ui = None; word = {}; before, meta = await picture(h); MINE = {i for i, n in meta.items() if n in {*names, *only}} | {"events", "stats"}
    async def look():  # Home Assistant has entities of its own; only the made-up ones count
        rows, nm = await picture(h); return {i: r for i, r in rows.items() if i in MINE}, {i: n for i, n in nm.items() if i in MINE}
    before, meta = await look()
    def rnd(old=None):
        s = {"kinds": dict(old["kinds"]), "rooms": dict(old["rooms"]), "own": dict(old["own"]), "rest": old["rest"], "events": old["events"], "stats": old["stats"], "on": True} if old else {"kinds": {"climate": R.choice(CH), "noise": R.choice(CH)}, "rooms": {1: R.choice(CH), 2: R.choice(CH)}, "own": {}, "rest": R.choice(CH[:6]), "events": R.choice([90, 365]), "stats": R.choice([60, 365]), "on": True}
        if old:
            w = R.choice(["kind", "room", "own", "own", "rest", "events", "stats", "nothing", "off"])
            if w == "room": s["rooms"][R.choice([1, 2])] = R.choice(CH)
            elif w == "kind": s["kinds"][R.choice(["climate", "noise"])] = R.choice(CH)
            elif w == "own":
                n = R.choice([*room, *only] or names)
                if n in s["own"] and R.random() < .4: del s["own"][n]
                else: s["own"][n] = R.choice(CH)
            elif w == "rest": s["rest"] = R.choice(CH[:6])
            elif w == "events": s["events"] = R.choice([60, 90, 365])
            elif w == "stats": s["stats"] = R.choice([45, 60, 365])
            elif w == "off": s["on"] = False
        return s
    def groups(s): return [{"id": f"r{i}", "name": f"r{i}", "days": c[0], "members": [{"type": "area", "value": rooms[i]}]} for i, c in s["rooms"].items()] + [{"id": "k" + k, "name": "k" + k, "days": c[0], "members": [{"type": "kind", "value": k}]} for k, c in s["kinds"].items()] + [{"id": "o" + n[7:], "name": "o" + n[7:], "days": c[0], "members": [{"type": "entity", "value": n}]} for n, c in s["own"].items()]
    def raw(s): return {"enabled": s["on"], "default_days": s["rest"][0], "events_days": s["events"], "stats_days": s["stats"], "groups": groups(s), "space": {"percent": 99, "alert_to": ""}}
    def applies(s, n): return part(s["own"][n] if n in s["own"] else s["kinds"][only[n]] if only.get(n) else s["rooms"][rooms.index(room[n])] if room.get(n) else s["rest"])
    def nm(i): return {"events": "!events", "stats": "!stats"}.get(i) or meta.get(i)
    def now(): s = ui; return {**{i: applies(s, n) for i, n in meta.items() if i in before}, "events": [s["events"]] * 2, "stats": [s["stats"]] * 2}
    def longer():
        for i, k in now().items(): word[i] = [max(a, b) for a, b in zip(word.get(i, [0, 0]), k)]
    def decide(new):
        nonlocal ui
        old, ow = now(), dict(ui["own"]); ui = new; nw = now()
        for i, k in nw.items():
            w, o = word.get(i, [0, 0]), old.get(i, [0, 0]); own = meta.get(i) in new["own"] and ow.get(meta.get(i)) != new["own"][meta.get(i)]; held = any(x < y for x, y in zip(o, w))
            word[i] = k if own else [kk if kk >= ww or not held else ww for kk, ww in zip(k, w)]
    def check(what, least, short=False):
        nonlocal before
        t = time.time()
        for i, old in before.items():
            w = min(least.get(i, [INF, INF])) if short else least.get(i, [INF, INF])[0]
            lost = sum(n - new.get(i, {}).get(d, 0) for d, n in old.items() if n > new.get(i, {}).get(d, 0) and (w >= 1e9 or d < w))
            if lost: print(f"LOST seed {seed_no}: {lost} rows of {meta.get(i, i)} after {what}; promised {least.get(i)}; the integration says {[(k, v.dump()) for k, v in m().ledger.promises.items() if k == meta.get(i)]}, applies {m()._keeps(m().policy).get(meta.get(i))}, broken {m().broken}\n  " + "\n  ".join(log[-int(os.environ.get("LOGN", "25")):])); return True
        LAST[0] = before; before = new
    async def save(new):
        ASKED[0] = 0 if not new["on"] else max(36500 if part(c)[0] >= 1e9 else c[0] for c in [*new["kinds"].values(), *new["rooms"].values(), *new["own"].values(), new["rest"], (new["events"], None), (new["stats"], None)])
        try: await m().async_preview(raw(new)); await m().async_set_policy(raw(new), m().rev)
        except mod.PolicyError as e: log.append(f"  refused: {str(e)[:60]}"); return
        if new["on"]: decide(new)
        else:
            nonlocal ui
            ui = new; longer()
    async def restart(between=None, note=True, busy=False):
        if note: longer()
        await h.config_entries.async_unload("e1")
        if between: between(); await asyncio.sleep(.02); await drain(h)
        await h.config_entries.async_setup("e1"); await (asyncio.sleep(0) if busy else drain(h)); longer()
    def rename(ren):
        taken = {n: i for i, n in meta.items() if i in before}; stay = {}
        for o, n in ren.items(): reg.async_update_entity(o, new_entity_id=n)
        for o, n in ren.items():
            if o in taken and n in taken: word[taken[n]] = [max(a, b) for a, b in zip(word.get(taken[n], [0, 0]), word.get(taken[o], [0, 0]))]  # two histories, the database keeps both names
            elif o in taken: meta[taken[o]] = n; taken[n] = taken.pop(o)
            room[n] = room.pop(o); dev[n] = dev.pop(o)
            if ui and o in ui["own"]: ui["own"][n] = max([ui["own"].pop(o)] + ([ui["own"][n]] if n in ui["own"] else []), key=lambda c: part(c)[0])
    async def act(a):
        nonlocal ui
        counts[a] = counts.get(a, 0) + 1
        if a == "save": new = rnd(ui); log.append(f"save {new}"); await save(new)
        elif a == "move" and room: n = R.choice(list(room)); r = R.choice(rooms); log.append(f"{n} to room {rooms.index(r)}"); room[n] = r; devs.async_update_device(dev[n], area_id=r)
        elif a == "class":
            n = R.choice(list(only)); dc = R.choice(["temperature", "signal_strength", None, "offline", "gone"]); log.append(f"{n} is now {dc}")
            if dc == "offline": h.states.async_set(n, "unavailable")
            elif dc == "gone": h.states.async_remove(n)
            else: show(n, dc)
        elif a == "rename" and room: n = R.choice(list(room)); to = f"sensor.n{len(log)}x{R.randint(0, 999)}"; log.append(f"{n} -> {to}"); rename({n: to})
        elif a == "steal" and len(room) > 2: x, y = R.sample(list(room), 2); log.append(f"{y} removed, {x} takes its name"); reg.async_remove(y); room.pop(y); dev.pop(y); rename({x: y})
        elif a == "gone" and len(room) > 2: n = R.choice(list(room)); log.append(f"{n} removed"); reg.async_remove(n); room.pop(n); dev.pop(n)
        elif a == "offline" and len(room) > 2:
            x, y = R.sample(list(room), 2); t = f"sensor.off{len(log)}"; log.append(f"while off: {y} -> {t}, {x} -> {y}"); await restart(lambda: (rename({y: t}), rename({x: y})))
        elif a == "reload, then move": log.append("reload"); await restart(busy=True); await act("move"); await act("move")
        elif a == "reload": log.append("reload"); await restart()
        elif a == "accept":
            shown = [x for x in m().held_view() if R.random() < .6]; log.append(f"accept {[x['id'] for x in shown]}")
            try: await m().async_accept_held([{k: x[k] for k in ("id", "promised", "now")} for x in shown])
            except mod.PolicyError as e: log.append(f"  refused: {str(e)[:60]}"); return
            k = now()
            for i in word:
                if nm(i) in [x["id"] for x in shown]: word[i] = k.get(i, word[i])
        elif a == "run":
            log.append("run")
            try: await m().async_run()
            except mod.PolicyError as e: log.append(f"  refused: {str(e)[:60]}")
        elif a == "space":
            free = R.randint(10**8, 2 * 10**9); log.append(f"disk check, {free} bytes free of 100 GB"); x = m(); real = mod.engine.read_size, mod.engine.read_disk
            mod.engine.read_size, mod.engine.read_disk = (lambda *_a: space.Size(int(1e9), 0, 10**11, free)), (lambda *_a: (10**11, free))  # past the warning, or almost full
            try: await x.async_check_space()  # alerts only: a warning, and not one row may go for it
            finally: mod.engine.read_size, mod.engine.read_disk = real
        elif a == "limit":
            low = LIMIT[0] = R.choice([60, 380, 36500, 36500]); log.append(f"recorder limit {low}"); i = get_instance(h); await h.config_entries.async_unload("e1"); h.data.pop(mod.GUARD, None); i.keep_days, i.auto_purge = low, True; await h.config_entries.async_setup("e1"); await drain(h); longer(); await nightly(h)
    def works(a, log):
        """The other half: what should happen does happen."""
        x, s, t, i = m(), ui, time.time(), get_instance(h); refused = "refused" in log[-1]; low = LIMIT[0] < 36500
        if x.armed and low and (i.auto_purge or i.keep_days < 36500): return f"the recorder isn't paused: limit {LIMIT[0]}, keeps {i.keep_days}"
        if not x.armed or (LIMIT[0] == 36500 and not i.auto_purge): return "armed is lost, or the recorder is paused for nothing"
        def rules(gs): return {(z["type"], z["value"]): tuple(part((g["days"], None))) for g in gs for z in g["members"]}
        if rules(x.policy["groups"]) != rules(groups(s)) or x.policy["enabled"] != s["on"] or part((x.policy["default_days"], None)) != part(s["rest"]): return f"the settings aren't what was saved: {rules(x.policy['groups'])} {rules(groups(s))}"
        if a == "run" and not refused and low: return "trimmed although the recorder limit is too short"
        if a == "run" and refused and s["on"] and not low: return "a run was refused for no reason"
        if a == "save" and refused and not (ASKED[0] and low): return "a save was refused for no reason"
        listed = {z["id"] for z in x.held_view()}  # kept longer than needed is fine, as long as the person sees it
        if a == "run" and not refused:
            for j, rows in before.items():
                if j in word and word[j][0] < 1e9 and (meta.get(j) in x.usage or j in ("events", "stats")) and nm(j) not in listed and (old := sum(n for d, n in rows.items() if d >= word[j][0])): return f"{old} rows of {meta.get(j, j)} should have gone; promised {word[j]}; gate {x._gates(x.policy, x.ledger).get(meta.get(j))}, ledger {x.ledger.promises.get(meta.get(j))}, applies {x._keeps(x.policy).get(meta.get(j))}, usage {x.usage.get(meta.get(j))}, permit {x._permit.valid, x._permit.open, x._permit.days.get(meta.get(j))}, paused {x.clock_wait}"
            if x.last_run is None or x.last_run["states"] != (went := sum(max(0, n - before.get(j, {}).get(d, 0)) for j, z in LAST[0].items() if j not in ("events", "stats") for d, n in z.items())): return f"the preview said {x.last_run}, but {went} went"
    LIMIT, ASKED, LAST, GROUPNAME = [36500], [0], [before], {}
    ui = rnd(); word.clear(); await save(ui); longer(); await drain(h); new, meta = await look()
    if check("start", word): return 1
    acts = ["class"] * 3 + ["save"] * 5 + ["move"] * 4 + ["rename", "rename", "steal", "gone", "offline", "reload", "accept", "accept", "limit"] + ["run"] * 5 + ["space"] * 4; quick = ["class", "save", "move", "move", "rename", "accept", "reload"]
    for _ in range(steps):
        a = R.choice(acts + ["limit"] * 6 * (LIMIT[0] < 36500)); was = {i: list(w) for i, w in word.items()}; short = False  # nothing is ever cut below a promise: alerts only
        late = None
        if a in ("run", "space"): await later(h, m()); longer(); was = {i: list(w) for i, w in word.items()}  # the few seconds before someone presses run
        if a in ("run", "space") and R.random() < .35:  # queued, but the database is still busy when something changes: not one row of what is now kept longer may go
            late = R.choice(["class", "move", "move", "move", "rename", "save", "save", "accept", "reload, then move", "reload, then move"]); log.append(f"DATABASE BUSY: {a}, then {late}"); go_on = stuck(h)
            # a count waits for what the recorder has queued, and that would let the held database go before the change comes in
            M = type(m()); real = M._synced; M._synced = at_once; await act(a)
            if R.random() < .5: second = R.choice(["run", "space"]); log.append(f"and {second} behind it"); longer(); await act(second)
            await act(late); await later(h, m()); longer(); go_on.set(); M._synced = real; a = f"{a} then {late}"
        elif a in ("run", "space") and R.random() < .6:  # something else happens while it counts
            b = R.choice(quick); log.append(f"AT THE SAME TIME: {a} and {b}"); t = h.async_create_task(act(a)); await asyncio.sleep(R.choice([0, 0, .001, .003, .006, .01, .02, .04])); await act(b); await t; a = f"{a} + {b}"
        else: await act(a)
        await drain(h); new, meta = await look()
        if (tr := os.environ.get("TRACE")):
            ii = next((i for i, n in meta.items() if n == tr), None); x = m(); e = x.entities(x.policy).get(tr)
            log.append(f"    TRACE {tr}: referee {word.get(ii)}, ledger {x.ledger.promises[tr].dump() if tr in x.ledger.promises else None}, applies {x._keeps(x.policy).get(tr)}, room {e and e.area_id}, referee room {room.get(tr)}, usage {tr in x.usage}, ids {tr in x.ids}")
        if check(a, {i: (word.get(i) or was[i]) if late else [min(x) for x in zip(was.get(i, [INF, INF]), word.get(i, [INF, INF]))] for i in {*was, *word}}, short): return 1
        if problem := works(a if not late else "", log): print(f"NOT WORKING seed {seed_no}: {problem}\n  " + "\n  ".join(log[-int(os.environ.get("LOGN", "25")):])); return 1
        hold = {x["id"] for x in m().held_view()}; k = now(); armed = m().armed
        for i, w in word.items():  # whatever is kept shorter than promised has to be in the list
            if armed and not m().broken and i in before and any(x < y for x, y in zip(k.get(i, w), w)) and nm(i) not in hold and nm(i) in {*m().usage, "!events", "!stats"}: print(f"NOT SHOWN seed {seed_no}: {meta.get(i, i)} promised {w}, now {k[i]}; the integration says {[(n, v.dump()) for n, v in m().ledger.promises.items() if n == meta.get(i)]}, applies {m()._keeps(m().policy).get(meta.get(i))}\n  " + "\n  ".join(log[-int(os.environ.get("LOGN", "25")):])); return 1
    left = sum(sum(x.values()) for x in before.values()); print(f"seed {seed_no}: {steps} steps ok, {8 * DAYS} -> {left} rows, {counts}"); return 0
go(main)
