"""A new box asks to join from its panel, staff approve it in the portal, the box connects by itself.
Run like run_test.py (python:3.13-alpine with aiohttp + openssl)."""
import asyncio, hashlib, json, os, shutil, subprocess, sys
from pathlib import Path
from aiohttp import ClientSession

ROOT = Path(__file__).resolve().parent.parent
T = Path("/tmp/hj-test")
shutil.rmtree(T, ignore_errors=True)
(T / "portal").mkdir(parents=True); (T / "agent").mkdir()
FAILS = []
def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond: FAILS.append(what)

def spawn(args, env, log):
    return subprocess.Popen(args, env={**os.environ, **env}, stdout=open(T / log, "w"), stderr=subprocess.STDOUT)

async def wait_http(s, url):
    for _ in range(600):
        try:
            async with s.get(url) as r: return r.status
        except Exception: await asyncio.sleep(0.2)
    raise SystemExit(f"no answer from {url}")

PORTAL, PANEL = "http://127.0.0.1:8080", "http://127.0.0.1:8099"

async def main():
    bindir = T / "bin"; bindir.mkdir()
    (bindir / "netbird").symlink_to(ROOT / "tests/netbird-stub")
    (T / "agent/options.json").write_text(json.dumps({"enrollment_code": "", "support_portal": PORTAL, "household": False,
        "phone_access": False, "installable_addons": [], "blocked_integrations": []}))
    agent_env = {"RS_DATA": str(T / "agent"), "RS_IFACE": "lo", "RS_SUPERVISOR": "http://127.0.0.1:9001", "SUPERVISOR_TOKEN": "suptoken",
                 "PATH": f"{bindir}:{os.environ['PATH']}", "HOSTNAME": "91864324-remote-support", "RS_HOME_PORT": "9100", "RS_HOME_TLS_PORT": "9444"}
    procs = [spawn([sys.executable, str(ROOT / "tests/fakes.py")], {}, "fakes.log"),
             spawn([sys.executable, str(ROOT / "portal/app/portal.py")], {
                 "PORTAL_DATA": str(T / "portal"), "NB_API_URL": "http://127.0.0.1:9002/api", "NB_API_TOKEN": "testtoken",
                 "NB_MANAGEMENT_URL": "https://nb.example.com", "PROVIDER_NAME": "Example Support", "PORT": "8080",
                 "PORTAL_URL": PORTAL}, "portal.log")]
    H = {"X-Requested-With": "portal"}
    try:
        async with ClientSession() as s:
            await wait_http(s, "http://127.0.0.1:9001/_calls"); await wait_http(s, PORTAL + "/api/me")
            procs.append(spawn([sys.executable, str(ROOT / "addon/remote_support/agent/agent.py")], agent_env, "agent.log"))
            await wait_http(s, PANEL + "/api/state")

            async def portal(m, path, body=None, cookie=None):
                h = dict(H)
                if cookie: h["Cookie"] = f"hs_session={cookie}"
                async with s.request(m, PORTAL + "/api" + path, json=body, headers=h) as r:
                    return r.status, await r.json(content_type=None), r.cookies.get("hs_session")
            async def panel(m, path, body=None):
                async with s.request(m, PANEL + path, json=body, headers={"X-Remote-User-Display-Name": "Pat Owner"}) as r:
                    return r.status, await r.json(content_type=None)

            pw = (T / "portal/initial_admin_password").read_text().strip()
            _, _, ck = await portal("POST", "/login", {"username": "admin", "password": pw}); c = ck.value
            await portal("POST", "/me/password", {"current": pw, "new": "a-very-long-password-1"}, cookie=c)

            st, d = await panel("GET", "/api/state")
            check(st == 200 and not d["enrolled"] and d["join"] is None and d["owner"] == "Pat Owner", "new box: not set up, nothing asked")
            st, d = await panel("POST", "/api/join", {"name": "Pat Owner"}); check(st == 409, f"cannot ask before accepting the agreement ({st})")
            st, d = await panel("GET", "/api/state")
            await panel("POST", "/api/accept", {"version": d["agreement"]["version"]})
            st, d = await panel("POST", "/api/join", {"name": ""}); check(st == 400, "a name is required")
            st, d = await panel("POST", "/api/join", {"name": "Pat Owner", "contact": "555-0100"})
            check(st == 200 and len(d.get("check_code", "")) == 7, f"box asked to join, got a check code ({st} {d})")
            code = d["check_code"]
            st, d = await panel("GET", "/api/state")
            check(d["join"]["status"] == "pending" and d["join"]["check_code"] == code and "secret" not in json.dumps(d["join"]),
                  "panel shows the check code, never the secret")
            saved = json.loads((T / "agent/state.json").read_text())
            check(saved["join"]["secret"] and saved["agreement"], "the box keeps its secret and the agreement")

            st, d, _ = await portal("GET", "/join-requests"); check(st == 401, "request list needs sign-in")
            st, d, _ = await portal("GET", "/join-requests", cookie=c)
            reqs = d["requests"]
            check(st == 200 and len(reqs) == 1 and reqs[0]["check_code"] == code and reqs[0]["name"] == "Pat Owner"
                  and reqs[0]["peer_name"] == "ha-pat-owner" and reqs[0]["contact"] == "555-0100", f"staff see the request ({reqs})")
            rid = reqs[0]["id"]
            async with s.post(f"{PORTAL}/api/box/join/{rid}", json={"secret": "guess"}) as r:
                check(r.status == 404, "someone else cannot collect the code")
            st, d, _ = await portal("POST", f"/join-requests/{rid}/approve", {"check_code": "AAA-AAA"}, cookie=c)
            check(st == 400, "approval refused when the check code does not match")
            st, d, _ = await portal("POST", f"/join-requests/{rid}/approve", {"check_code": code, "name": "Pat Owner", "peer_name": "ha-pat"}, cookie=c)
            check(st == 200 and d["id"], f"staff approve ({st} {d})")
            st, d, _ = await portal("POST", f"/join-requests/{rid}/approve", {"check_code": code}, cookie=c)
            check(st == 404, "approving twice does nothing")
            st, d, _ = await portal("GET", "/customers", cookie=c)
            check(any(x["peer_name"] == "ha-pat" and x["name"] == "Pat Owner" for x in d["customers"]), "approval made the customer")

            for _ in range(60):
                st, d = await panel("GET", "/api/state")
                if d["enrolled"]: break
                await asyncio.sleep(0.5)
            check(d["enrolled"] and d["join"] is None and d["provider"] == "Example Support", f"box collected its code by itself ({d['enrolled']}, {d['join']})")
            for _ in range(40):
                if (T / "agent/stub_mgmt").exists(): break
                await asyncio.sleep(0.5)
            check((T / "agent/stub_mgmt").exists() and (T / "agent/stub_mgmt").read_text().strip() == "https://nb.example.com",
                  "box brought NetBird up on the provider's server")
            saved = json.loads((T / "agent/state.json").read_text())
            check(saved.get("enrollment_code", "").startswith("HARS1.") and "join" not in saved and saved.get("portal_url") == PORTAL,
                  "code kept in the box's state, request gone, portal known")
            audit = (T / "agent/audit.log").read_text() if (T / "agent/audit.log").exists() else ""
            check("asked for support" in audit and "approved this box" in audit, "owner's activity log shows the request and the approval")
            st, d, _ = await portal("GET", "/join-requests", cookie=c); check(d["requests"] == [], "request left the waiting list")

            # the code survives an add-on restart
            procs[-1].terminate(); procs[-1].wait()
            procs.append(spawn([sys.executable, str(ROOT / "addon/remote_support/agent/agent.py")], agent_env, "agent2.log"))
            await wait_http(s, PANEL + "/api/state")
            st, d = await panel("GET", "/api/state"); check(d["enrolled"] and d["agreement"]["accepted"], "still set up after a restart")
            st, d = await panel("POST", "/api/join", {"name": "Pat"}); check(st == 409, "a set-up box cannot ask again")

            # declined, cancelled, rate limit (straight to the portal, as another box would)
            async def ask(secret, name="Sam"):
                async with s.post(f"{PORTAL}/api/box/join", json={"name": name, "secret_hash": hashlib.sha256(secret.encode()).hexdigest()}) as r:
                    return r.status, await r.json(content_type=None)
            async def poll(rid, secret, **kw):
                async with s.post(f"{PORTAL}/api/box/join/{rid}", json={"secret": secret, **kw}) as r:
                    return r.status, await r.json(content_type=None)
            st, d = await ask("s1"); r1 = d["id"]
            st, d, _ = await portal("POST", f"/join-requests/{r1}/decline", cookie=c); check(st == 200, "staff decline")
            st, d = await poll(r1, "s1"); check(d["status"] == "declined", "box learns it was declined")
            st, d = await ask("s2"); r2 = d["id"]
            st, d = await poll(r2, "s2", cancel=True); check(d["status"] == "cancelled", "box can cancel its request")
            st, d, _ = await portal("GET", "/join-requests", cookie=c); check(d["requests"] == [], "declined and cancelled requests are not listed")
            st, d = await ask("s3"); st, d = await ask("s4")
            st, d = await ask("s5"); check(st == 429, f"6th request in an hour from one address refused ({st})")
            async with s.post(f"{PORTAL}/api/box/join", json={"name": "x", "secret_hash": "nothex"}) as r:
                check(r.status in (400, 429), "bad secret hash refused")
            st, d, _ = await portal("GET", "/audit", cookie=c)
            text = json.dumps(d)
            check("approved a box asking to join" in text and "declined a box asking to join" in text, "portal audit has approve and decline")
    finally:
        for p in procs: p.terminate()
    print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
    sys.exit(1 if FAILS else 0)

asyncio.run(main())
