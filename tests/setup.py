"""Onboard both test instances (local test account only) and add the integrations. Test login is kept in tests/.env."""
import json, os, secrets, sys, time, urllib.error, urllib.parse, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); ENV = f"{HERE}/.env"
def env():
    if not os.path.exists(ENV):
        with open(os.open(ENV, os.O_CREAT | os.O_WRONLY, 0o600), "w") as f: f.write(f"HT_USER=dev\nHT_PASS={secrets.token_urlsafe(12)}\n")
    return dict(l.strip().split("=", 1) for l in open(ENV) if "=" in l)
def call(base, path, body=None, tok=None, form=False, method=None):
    h = {}; data = None
    if body is not None:
        data = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
    if tok: h["Authorization"] = f"Bearer {tok}"
    with urllib.request.urlopen(urllib.request.Request(base + path, data=data, headers=h, method=method), timeout=30) as r:
        t = r.read(); return json.loads(t) if t else None
def token(base):
    e = env(); cid = base + "/"
    f = call(base, "/auth/login_flow", {"client_id": cid, "handler": ["homeassistant", None], "redirect_uri": cid})
    c = call(base, f"/auth/login_flow/{f['flow_id']}", {"client_id": cid, "username": e["HT_USER"], "password": e["HT_PASS"]})["result"]
    return call(base, "/auth/token", {"client_id": cid, "grant_type": "authorization_code", "code": c}, form=True)["access_token"]
def wait(base):
    for _ in range(90):
        try: return call(base, "/api/onboarding")
        except urllib.error.HTTPError: return [{"step": "user", "done": True}]  # gone once onboarding is finished
        except Exception: time.sleep(2)
    sys.exit(f"{base} did not start")
if __name__ == "__main__":
    only = [int(a) for a in sys.argv[1:] if a.isdigit()]; wanted = [a for a in sys.argv[1:] if not a.isdigit()]
    for port in only or (18123, 18124):
        base = f"http://127.0.0.1:{port}"; e = env(); steps = {s["step"]: s["done"] for s in wait(base)}
        if not steps.get("user"):
            c = call(base, "/api/onboarding/users", {"client_id": base + "/", "name": "Dev", "username": e["HT_USER"], "password": e["HT_PASS"], "language": "en"})["auth_code"]
            t = call(base, "/auth/token", {"client_id": base + "/", "grant_type": "authorization_code", "code": c}, form=True)["access_token"]
            for s, b in (("core_config", {}), ("analytics", {}), ("integration", {"client_id": base + "/", "redirect_uri": base + "/"})):
                try: call(base, f"/api/onboarding/{s}", b, t)
                except Exception as x: print(port, s, x)
        t = token(base); have = {x["domain"] for x in call(base, "/api/config/config_entries/entry", tok=t)}
        for d in wanted:
            if d not in have:
                f = call(base, "/api/config/config_entries/flow", {"handler": d}, t)
                if f.get("type") == "form": f = call(base, f"/api/config/config_entries/flow/{f['flow_id']}", {}, t)
                print(port, d, f.get("type"))
        print(port, "entities", len(call(base, "/api/states", tok=t)))
