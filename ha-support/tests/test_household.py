"""Household access end to end: the agent (no support enrollment) against the fake Core. Run like run_test.py."""
import asyncio, json, os, stat, subprocess, sys
from pathlib import Path
from aiohttp import ClientSession, ClientTimeout

ROOT = Path(__file__).resolve().parent.parent
T = Path("/tmp/hh-test"); (T / "agent").mkdir(parents=True, exist_ok=True)
FAILS = []
def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond: FAILS.append(what)

PANEL, APP, FAKE = "http://127.0.0.1:8099", "http://127.0.0.1:9100", "http://127.0.0.1:9001"
H = {"X-Requested-With": "domova"}

async def main():
    for f in ("household.json", "household.log", "state.json"):
        (T / "agent" / f).unlink(missing_ok=True)
    (T / "agent/options.json").write_text(json.dumps({"enrollment_code": "", "household": True, "phone_access": False,
        "allow_updates": True, "allow_integration_setup": True, "allow_logs": True, "allow_restart": True, "allow_marketplace": True,
        "installable_addons": [], "blocked_integrations": []}))
    bindir = T / "bin"; bindir.mkdir(exist_ok=True)
    if not (bindir / "netbird").exists(): (bindir / "netbird").symlink_to(ROOT / "tests/netbird-stub")
    log = lambda n: open(T / n, "w")
    procs = [subprocess.Popen([sys.executable, str(ROOT / "tests/fakes.py")], stdout=log("fakes.log"), stderr=subprocess.STDOUT)]
    await asyncio.sleep(0.8)
    procs.append(subprocess.Popen([sys.executable, str(ROOT / "addon/remote_support/agent/agent.py")], stdout=log("agent.log"), stderr=subprocess.STDOUT,
        env={**os.environ, "RS_DATA": str(T / "agent"), "RS_IFACE": "lo", "RS_SUPERVISOR": FAKE, "SUPERVISOR_TOKEN": "suptoken",
             "PATH": f"{bindir}:{os.environ['PATH']}", "HOSTNAME": "91864324-remote-support", "RS_HOME_PORT": "9100", "RS_HOME_TLS_PORT": "9444"}))
    try:
        async with ClientSession() as s:
            async def req(m, url, body=None, cookie=None, headers=H):
                h = dict(headers or {})
                if cookie: h["Cookie"] = f"domova_home={cookie}"
                async with s.request(m, url, json=body, headers=h) as r:
                    d = await r.json() if "json" in r.headers.get("Content-Type", "") else await r.text()
                    c = r.cookies.get("domova_home")
                    return r.status, d, c.value if c else None
            adm = lambda m, p, b=None: req(m, PANEL + "/api/household" + p, b, headers={})
            for _ in range(100):
                try:
                    st, d, _ = await adm("GET", "")
                    if st == 200 and d["connected"] and d["areas"]: break
                except Exception: pass
                await asyncio.sleep(0.2)
            check(st == 200 and d["connected"], "management page sees Home Assistant (websocket)")
            check({a["id"] for a in d["areas"]} == {"emma_room", "kitchen", "entrance"}, "rooms come from Home Assistant's areas")
            check(d["urls"]["lan"] == "http://192.0.2.10:8100" and d["urls"]["remote"] is None, f"app address on the LAN ({d['urls']})")
            check(not any(e["domain"] in ("update", "camera") for e in d["entities"]), "device list holds only household kinds (no updates, no cameras)")
            st, page, _ = await req("GET", PANEL + "/household", headers={}); check(st == 200 and "Household" in page and "renderBuild" in page, "management page (with the dashboard builder) served in the panel")

            st, d, _ = await adm("POST", "/people", {"name": "Emma", "role": "kid", "pin": "1234", "areas": ["emma_room"]}); check(st == 400, "easy PIN refused")
            st, d, _ = await adm("POST", "/people", {"name": "Emma", "role": "kid", "pin": "2580", "areas": ["emma_room"], "domains": ["light", "lock"]}); check(st == 400, "kid can't get locks")
            st, d, _ = await adm("POST", "/people", {"name": "Emma", "role": "kid", "pin": "2580", "areas": ["emma_room"], "allow": ["lock.front_door"]}); check(st == 400, "kid can't get a lock by exception either")
            st, emma, _ = await adm("POST", "/people", {"name": "Emma", "role": "kid", "pin": "2580", "areas": ["emma_room"],
                                                       "allow": ["light.hall"], "deny": ["switch.emma_pc_plug"]})
            check(st == 200 and emma["kind"] == "pin" and "secret" not in emma, "kid added with a PIN")
            st, dad, _ = await adm("POST", "/people", {"name": "Dad", "role": "adult", "password": "correct-horse-1"})
            check(st == 200 and dad["areas"] == ["*"], "adult added: every room by default")
            st, d, _ = await adm("POST", "/people", {"name": "emma", "role": "adult", "password": "whatever-123"}); check(st == 400, "same name twice refused")
            st, leo, _ = await adm("POST", "/people", {"name": "Leo", "role": "kid", "pin": "4826", "areas": ["kitchen"]})
            raw = (T / "agent/household.json").read_text()
            check("2580" not in raw and "correct-horse-1" not in raw, "PINs and passwords stored only as hashes")
            check(stat.S_IMODE((T / "agent/household.json").stat().st_mode) == 0o600, "household file readable by the add-on only")

            st, page, _ = await req("GET", APP + "/"); check(st == 200 and "Who's this?" in page, "household app page on the LAN port")
            st, people, _ = await req("GET", APP + "/api/people")
            check(st == 200 and [p["name"] for p in people] == ["Dad", "Emma", "Leo"] and all(set(p) == {"id", "name", "kind"} for p in people), "sign-in screen lists names only")
            st, d, _ = await req("POST", APP + "/api/login", {"id": emma["id"], "secret": "2580"}, headers={}); check(st == 403, "POST without the app header refused")
            st, d, _ = await req("POST", APP + "/api/login", {"id": emma["id"], "secret": "1111"}); check(st == 401, "wrong PIN refused")
            st, d, ke = await req("POST", APP + "/api/login", {"id": emma["id"], "secret": "2580"}); check(st == 200 and ke, "kid signs in with the PIN")
            st, d, _ = await req("GET", APP + "/api/me"); check(st == 401, "no cookie, no access")

            st, dash, _ = await req("GET", APP + "/api/dashboard", cookie=ke)
            seen = {c["entity_id"] for v in dash["views"] for s_ in v["sections"] for c in s_["cards"]}
            check(seen == {"light.emma_lamp", "media_player.emma_speaker", "light.hall"}, f"kid sees her room (+ allowed hall light), not the blocked plug, locks or kitchen ({sorted(seen)})")
            check([s_["title"] for s_ in dash["views"][0]["sections"]] == ["Emma's room", "Other"], "automatic dashboard: a section per room")

            calls0 = len(await (await s.get(FAKE + "/_calls")).json())
            st, d, _ = await req("POST", APP + "/api/call", {"entity_id": "light.emma_lamp", "service": "toggle"}, cookie=ke)
            calls = await (await s.get(FAKE + "/_calls")).json()
            check(st == 200 and "CORE POST /services/light/toggle" in calls[calls0:], "kid toggles her lamp")
            for body, want, what in [
                ({"entity_id": "lock.front_door", "service": "unlock"}, 403, "kid can't unlock the front door"),
                ({"entity_id": "lock.emma_window", "service": "unlock"}, 403, "kid can't unlock a lock in her own room"),
                ({"entity_id": "light.kitchen", "service": "toggle"}, 403, "kid can't touch another room"),
                ({"entity_id": "switch.emma_pc_plug", "service": "turn_off"}, 403, "blocked device refused"),
                ({"entity_id": "light.emma_lamp", "service": "turn_on", "data": {"brightness_pct": 500}}, 400, "out-of-range value refused"),
                ({"entity_id": "light.emma_lamp", "service": "turn_on", "data": {"entity_id": "lock.front_door"}}, 400, "no smuggled entity_id in data"),
                ({"entity_id": "light.emma_lamp", "service": "reload"}, 403, "service not on the list refused"),
            ]:
                st, d, _ = await req("POST", APP + "/api/call", body, cookie=ke); check(st == want, f"{what} ({st})")
            calls = await (await s.get(FAKE + "/_calls")).json()
            check(not any("/services/lock/" in c for c in calls), "no lock call ever reached Home Assistant")

            # live updates: only what she may see
            async with s.get(APP + "/api/events", headers={"Cookie": f"domova_home={ke}"}, timeout=ClientTimeout(total=10)) as ev:
                await asyncio.sleep(0.3)
                await s.post(FAKE + "/_state", json={"entity_id": "light.kitchen", "state": "off"})
                await s.post(FAKE + "/_state", json={"entity_id": "light.emma_lamp", "state": "on", "attributes": {"brightness": 128}})
                got = None
                while True:
                    line = (await asyncio.wait_for(ev.content.readline(), 5)).decode().strip()
                    if line.startswith("data:"): got = json.loads(line[5:]); break
                check(got and got["entity_id"] == "light.emma_lamp" and got["card"]["state"] == "on", f"live update for her lamp, none for the kitchen ({got and got['entity_id']})")

            st, dd, kd = await req("POST", APP + "/api/login", {"id": dad["id"], "secret": "correct-horse-1"})
            st, dash, _ = await req("GET", APP + "/api/dashboard", cookie=kd)
            seen = {c["entity_id"] for v in dash["views"] for s_ in v["sections"] for c in s_["cards"]}
            check({"lock.front_door", "light.kitchen", "switch.emma_pc_plug"} <= seen and "switch.kitchen_config" not in seen and not any(e.startswith(("update.", "camera.")) for e in seen),
                  "adult sees every room, not config entities, updates or cameras")
            st, d, _ = await req("POST", APP + "/api/call", {"entity_id": "lock.front_door", "service": "unlock"}, cookie=kd); check(st == 200, "adult unlocks the front door")

            st, pv, _ = await adm("GET", f"/people/{emma['id']}/preview")
            check({c["entity_id"] for v in pv["views"] for s_ in v["sections"] for c in s_["cards"]} == {"light.emma_lamp", "media_player.emma_speaker", "light.hall"}, "parent preview = what she sees")

            for _ in range(5): await req("POST", APP + "/api/login", {"id": leo["id"], "secret": "0000"})
            st, d, _ = await req("POST", APP + "/api/login", {"id": leo["id"], "secret": "4826"}); check(st == 429, "locked after 5 wrong PINs, even with the right one")
            st, d, _ = await adm("POST", f"/people/{leo['id']}/signout"); st, d, kl = await req("POST", APP + "/api/login", {"id": leo["id"], "secret": "4826"})
            check(st == 200, "parent's sign-out clears the lock")
            st, d, _ = await adm("POST", f"/people/{leo['id']}", {"expires": "2000-01-01"})
            st, people, _ = await req("GET", APP + "/api/people")
            st2, _, _ = await req("GET", APP + "/api/me", cookie=kl)
            check("Leo" not in [p["name"] for p in people] and st2 == 401, "expired access: off the list and signed out")

            st, d, _ = await adm("POST", "/dashboards", {"name": "Emma", "views": [{"title": "Mine", "sections": [{"title": "Room", "cards": [
                {"type": "area", "area_id": "emma_room"}, {"type": "entity", "entity_id": "light.kitchen"}]}]}]})
            check(st == 200 and d["id"], "dashboard saved"); did = d["id"]
            st, d, _ = await adm("POST", f"/people/{emma['id']}", {"dashboard": did})
            st, dash, _ = await req("GET", APP + "/api/dashboard", cookie=ke)
            seen = [c["entity_id"] for v in dash["views"] for s_ in v["sections"] for c in s_["cards"]]
            check(dash["custom"] and dash["views"][0]["title"] == "Mine" and "light.kitchen" not in seen and "light.emma_lamp" in seen,
                  f"custom dashboard: cards she may not use are dropped ({seen})")
            st, d, _ = await adm("POST", "/dashboards", {"name": "Bad", "views": [{"sections": [{"cards": [{"type": "iframe", "url": "x"}]}]}]}); check(st == 400, "unknown card type refused")
            draft = {"name": "", "views": [{"title": "Fav", "sections": [{"title": "Top", "cards": [
                {"type": "entity", "entity_id": "light.emma_lamp", "name": "My lamp"}, {"type": "entity", "entity_id": "lock.front_door"}]}]}]}
            st, d, _ = await adm("POST", "/dashboards/preview", {"uid": emma["id"], "dashboard": draft})
            pv = [(c["entity_id"], c["name"]) for v in d.get("views", []) for s_ in v["sections"] for c in s_["cards"]]
            check(st == 200 and pv == [("light.emma_lamp", "My lamp")], f"draft preview: card label used, lock left out for a kid ({pv})")
            st, dash, _ = await req("GET", APP + "/api/dashboard", cookie=ke)
            check(dash["views"][0]["title"] == "Mine", "a preview changes nothing she sees")
            st, d, _ = await adm("POST", "/dashboards/preview", {"uid": "nobody", "dashboard": draft}); check(st == 404, "preview for an unknown person refused")
            st, d, _ = await adm("POST", f"/dashboards/{did}", {**draft, "name": "Emma v2"})
            st, dash, _ = await req("GET", APP + "/api/dashboard", cookie=ke)
            names = [c["name"] for v in dash["views"] for s_ in v["sections"] for c in s_["cards"]]
            check(st == 200 and dash["name"] == "Emma v2" and names == ["My lamp"], f"edited dashboard and its labels reach her screen ({names})")
            st, d, _ = await adm("POST", "/dashboards", {"name": "Long", "views": [{"sections": [{"cards": [{"type": "entity", "entity_id": "light.hall", "name": "x" * 99}]}]}]})
            check(st == 200 and len(d["views"][0]["sections"][0]["cards"][0]["name"]) == 40, "card labels cut at 40 characters")

            st, d, _ = await adm("POST", f"/people/{emma['id']}/secret", {"pin": "3691"})
            st, d, _ = await req("GET", APP + "/api/me", cookie=ke); check(st == 401, "new PIN signs her out everywhere")
            st, d, _ = await adm("DELETE", f"/people/{dad['id']}")
            st, d, _ = await req("GET", APP + "/api/me", cookie=kd); check(st == 401, "removed person is signed out")
            st, d, _ = await adm("GET", "")
            acts = [e["action"] for e in d["log"]]
            check("added kid Emma" in acts and "light.toggle" in acts and any(e["result"] == "refused" for e in d["log"]), "activity log: changes, actions and refusals")
            st, ps, _ = await req("GET", PANEL + "/api/state", headers={}); check(ps.get("household") is True, "support panel links to Household")
    finally:
        for p in procs: p.terminate()
    print("\n%d failed" % len(FAILS) if FAILS else "\nALL PASSED")
    if FAILS:
        for f in ("agent.log", "fakes.log"):
            print(f"--- {f}"); print((T / f).read_text()[-3000:])
    sys.exit(1 if FAILS else 0)

asyncio.run(main())
