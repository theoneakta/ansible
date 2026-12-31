"""End-to-end: portal + agent against the fakes. Run inside python:3.13-alpine with aiohttp."""
import asyncio, json, os, subprocess, sys, time
from pathlib import Path
from aiohttp import ClientSession

ROOT = Path(__file__).resolve().parent.parent
T = Path("/tmp/hs-test"); (T / "portal").mkdir(parents=True, exist_ok=True); (T / "agent").mkdir(exist_ok=True)
FAILS = []
def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond: FAILS.append(what)

def spawn(args, env):
    return subprocess.Popen(args, env={**os.environ, **env}, stdout=open(T / (Path(args[-1]).stem + ".log"), "w"), stderr=subprocess.STDOUT)

async def wait_http(s, url):
    for _ in range(600):  # a busy test host can take a while
        try:
            async with s.get(url) as r: return r.status
        except Exception: await asyncio.sleep(0.2)
    raise SystemExit(f"no answer from {url}")

async def main():
    ca = T / "ca"; ca.mkdir(exist_ok=True)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", str(ca / "ca.key"),
                    "-out", str(ca / "ca.pem"), "-days", "2", "-subj", "/CN=Test CA"], check=True, capture_output=True)
    procs = [spawn([sys.executable, str(ROOT / "tests/fakes.py")], {})]
    procs.append(spawn([sys.executable, str(ROOT / "portal/app/portal.py")], {
        "PORTAL_DATA": str(T / "portal"), "NB_API_URL": "http://127.0.0.1:9002/api", "NB_API_TOKEN": "testtoken",
        "NB_MANAGEMENT_URL": "https://nb.example.com", "PROVIDER_NAME": "Example Support", "PORT": "8080",
        "PHONE_DOMAIN": "home.example.com", "CF_API_URL": "http://127.0.0.1:9002/cf", "CF_API_TOKEN": "cftoken", "CERT_ISSUER": f"testca:{ca}", "PHONE_LOOP_SECONDS": "2",
        "PORTAL_URL": "http://127.0.0.1:8080"}))
    H = {"X-Requested-With": "portal"}
    async with ClientSession() as s:
        await wait_http(s, "http://127.0.0.1:9001/_calls")
        await wait_http(s, "http://127.0.0.1:8080/api/me")
        P = "http://127.0.0.1:8080/api"
        async def call(m, path, body=None, cookie=None, headers=H):
            h = dict(headers); 
            if cookie: h["Cookie"] = f"hs_session={cookie}"
            async with s.request(m, P + path, json=body, headers=h) as r:
                ct = r.headers.get("Content-Type", "")
                data = await r.json() if "json" in ct else await r.text()
                return r.status, data, r.cookies.get("hs_session")
        st, _, _ = await call("GET", "/me"); check(st == 401, "portal needs sign-in")
        pw = (T / "portal/initial_admin_password").read_text().strip()
        st, d, _ = await call("POST", "/login", {"username": "admin", "password": "wrong"}); check(st == 401, "wrong password refused")
        st, d, _ = await call("POST", "/login", {"username": "admin", "password": pw}, headers={}); check(st == 403, "POST without X-Requested-With refused")
        st, d, ck = await call("POST", "/login", {"username": "admin", "password": pw}); check(st == 200 and d["must_change"], "first admin signs in, must change password")
        c = ck.value
        st, d, _ = await call("GET", "/customers", cookie=c); check(st == 403 and d.get("must_change"), "blocked until password changed")
        st, d, _ = await call("POST", "/me/password", {"current": pw, "new": "short"}, cookie=c); check(st == 400, "short password refused")
        st, d, _ = await call("POST", "/me/password", {"current": pw, "new": "a-very-long-password-1"}, cookie=c); check(st == 200, "password changed")
        check(not (T / "portal/initial_admin_password").exists(), "initial password file removed")
        st, d, _ = await call("POST", "/users", {"username": "tech1", "role": "support2"}, cookie=c); check(st == 200 and d["temporary_password"], "admin adds Support L2 user")
        tech_pw = d["temporary_password"]
        st, d, _ = await call("GET", "/users", cookie=c); check(st == 200 and len(d) == 2, "user list")
        st, d, _ = await call("GET", "/netbird", cookie=c)
        check(st == 200 and d["groups"]["ha-boxes"]["exists"] and any(p["name"] == "ha-support-access" for p in d["policies"]), "portal created NetBird groups + policy")
        pol = next(p for p in d["policies"] if p["name"] == "ha-support-access")
        check(pol["rules"][0]["from"] and pol["rules"][0]["ports"] == ["8765"] and not pol["rules"][0]["bidirectional"], "policy is support -> boxes tcp 8765 one way")
        st, d, _ = await call("POST", "/netbird/apply", cookie=c); check(st == 200 and d["changes"] == [], "NetBird apply is idempotent")
        st, d, _ = await call("POST", "/customers", {"name": "Test Family", "contact": "555-0100"}, cookie=c)
        check(st == 200 and d["enrollment_code"].startswith("HARS1."), "customer added, enrollment code issued")
        code = d["enrollment_code"]; cid = d["id"]

        # ---- the box: agent with that code
        (T / "agent/options.json").write_text(json.dumps({"enrollment_code": code, "allow_updates": True, "allow_integration_setup": True,
            "allow_logs": True, "allow_restart": False, "allow_marketplace": False, "allow_self_update": True, "phone_access": True, "installable_addons": ["core_mosquitto"], "blocked_integrations": ["frigate", "onvif", "generic"]}))
        bindir = T / "bin"; bindir.mkdir(exist_ok=True)
        nb = bindir / "netbird"
        if not nb.exists(): nb.symlink_to(ROOT / "tests/netbird-stub")
        procs.append(spawn([sys.executable, str(ROOT / "addon/remote_support/agent/agent.py")], {
            "RS_DATA": str(T / "agent"), "RS_IFACE": "lo", "RS_SUPERVISOR": "http://127.0.0.1:9001", "SUPERVISOR_TOKEN": "suptoken",
            "PATH": f"{bindir}:{os.environ['PATH']}", "RS_MOVED_SERVERS": '{"nb.example.com": "nb2.example.com"}', "HOSTNAME": "91864324-remote-support", "RS_HA_HOST": "127.0.0.1", "RS_HA_PORT": "9001", "RS_PHONE_PORT": "9123", "RS_PHONE_TLS_PORT": "9443", "RS_HOME_PORT": "9100", "RS_HOME_TLS_PORT": "9444"}))
        agent_env = {"RS_DATA": str(T / "agent"), "RS_IFACE": "lo", "RS_SUPERVISOR": "http://127.0.0.1:9001", "SUPERVISOR_TOKEN": "suptoken",
            "PATH": f"{bindir}:{os.environ['PATH']}", "RS_MOVED_SERVERS": '{"nb.example.com": "nb2.example.com"}', "HOSTNAME": "91864324-remote-support", "RS_HA_HOST": "127.0.0.1", "RS_HA_PORT": "9001", "RS_PHONE_PORT": "9123", "RS_PHONE_TLS_PORT": "9443", "RS_HOME_PORT": "9100", "RS_HOME_TLS_PORT": "9444"}
        agent_proc = procs[-1]
        await wait_http(s, "http://127.0.0.1:8099/")
        async with s.get("http://127.0.0.1:8099/") as r: page = await r.text(); cc = r.headers.get("Cache-Control", "")
        check('id="back"' in page and "no-store" in cc, f"panel has the Back button and is never cached ({cc})")
        async with s.get("http://127.0.0.1:8099/api/state") as r: ps = await r.json()
        check(ps["enrolled"] and ps["agreement"]["accepted"] is None and ps["provider"] == "Example Support", "panel: enrolled, agreement not yet accepted")
        async with s.get("http://127.0.0.1:9001/_calls") as r: scalls = await r.json()
        check("POST /addons/self/options" in scalls, "Remote Support put in the sidebar while the agreement waits")
        check("CORE POST /services/persistent_notification/create" in scalls, "owner gets an 'agreement waiting' notification after install")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/status", cookie=c); check(st in (403, 502), f"support blocked before agreement ({st})")
        async with s.post("http://127.0.0.1:8099/api/accept", json={"version": ps["agreement"]["version"]}, headers={"X-Remote-User-Display-Name": "Pat Owner"}) as r: check(r.status == 200, "owner accepts agreement")
        await asyncio.sleep(0.5)
        async with s.get("http://127.0.0.1:9001/_calls") as r: scalls = await r.json()
        check("CORE POST /services/persistent_notification/dismiss" in scalls, "the 'agreement waiting' notification goes away once accepted")
        for _ in range(30):
            async with s.get("http://127.0.0.1:8099/api/state") as r: ps = await r.json()
            if ps["active"]: break
            await asyncio.sleep(0.3)
        check(ps["active"] and ps["agreement"]["accepted"]["by"] == "Pat Owner", "support active after acceptance")

        st, d, _ = await call("GET", f"/customers/{cid}/agent/status", cookie=c)
        check(st == 200 and d["core"]["update_available"] and d["permissions"]["restart"] is False, "status through portal")
        # Remote Support keeps itself up to date: Home Assistant's auto update on after acceptance, support can update now
        for _ in range(20):
            async with s.get("http://127.0.0.1:9001/_self") as r: me = await r.json()
            if me["auto_update"]: break
            await asyncio.sleep(0.2)
        check(me["auto_update"], "accepting turns on Home Assistant's automatic updates for Remote Support")
        rs = d.get("remote_support") or {}
        check(rs.get("update_available") and rs.get("version_latest") == "0.8.1" and rs.get("allowed") and rs.get("auto_update"),
              f"portal sees Remote Support's version and its waiting update {rs}")
        st, d2, _ = await call("GET", "/customers", cookie=c)
        bx = next(x for x in d2["customers"] if x["id"] == cid)["box"]
        check((bx.get("remote_support") or {}).get("version_latest") == "0.8.1", "box list knows a Remote Support update waits")
        st, d2, _ = await call("POST", f"/customers/{cid}/agent/update/addon/91864324_remote_support", {}, cookie=c)
        check(st == 403, f"the plain add-on update still refuses Remote Support itself ({st})")
        st, d2, _ = await call("POST", f"/customers/{cid}/agent/update/self", {}, cookie=c)
        check(st == 202 and d2.get("to") == "0.8.1", f"support starts the Remote Support update ({st} {d2})")
        await asyncio.sleep(1.6)
        async with s.get("http://127.0.0.1:9001/_calls") as r: scalls = await r.json()
        check("INSTALL update.remote_support_update" in scalls, "it goes through Home Assistant's update entity for the add-on")
        async with s.get("http://127.0.0.1:8099/api/state") as r: ps = await r.json()
        check(any("update of Remote Support" in e["action"] for e in ps["audit"]) and ps["permissions"]["self_update"],
              "owner's activity log shows support updated Remote Support")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/updates", cookie=c)
        ids = [e["entity_id"] for e in d["entities"]]
        check(st == 200 and "update.kitchen_plug_firmware" in ids and not any(i.startswith("camera") for i in ids), "updates: firmware listed, no camera")
        kinds = {e["entity_id"]: e["kind"] for e in d["entities"]}
        check(kinds == {"update.kitchen_plug_firmware": "firmware", "update.hacs_update": "other"}, f"updates sorted: firmware / other, Supervisor copies dropped ({kinds})")
        check(d["system"]["core"]["update_available"] and d["system"]["os"]["version"] == "16.2", "updates: system block")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/integrations", cookie=c)
        txt = json.dumps(d)
        check(st == 200 and "sensor.garage_temp" in txt and "camera.front_door" not in txt and "21.4" not in txt, "integrations: offline names only, no values, camera hidden")
        fr = next(x for x in d if x["domain"] == "frigate"); check(fr["blocked"] and "unavailable" not in fr["health"], "blocked integration shows counts only")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/flows", cookie=c)
        check(st == 200 and [f["handler"] for f in d] == ["shelly"], "discovered flows: blocked onvif hidden")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/flows", {"handler": "frigate"}, cookie=c); check(st == 403, "blocked integration setup refused")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/flows", {"handler": "shelly"}, cookie=c); check(st == 200 and d["step_id"] == "user", "start shelly setup")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/flows/{d['flow_id']}", {"host": "192.0.2.50"}, cookie=c)
        check(st == 200 and d.get("type") == "create_entry" and "nope" not in json.dumps(d), f"finish setup; entry data not passed back {st} {d}")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/logs/core?lines=50", cookie=c)
        check(st == 200 and "hunter2" not in d and "bob@example.com" not in d and "ERROR something broke" in d, "logs masked")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/core/restart", cookie=c); check(st == 403, "restart refused when owner turned it off")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/update/core", {"backup": True}, cookie=c); check(st == 202, "core update started as a job")
        jid = d["id"]; await asyncio.sleep(0.5)
        st, d, _ = await call("GET", f"/customers/{cid}/agent/jobs", cookie=c)
        j = next(x for x in d if x["id"] == jid)
        check(j["state"] == "running" and j["target"] == "core" and j.get("step") == "Downloading" and j.get("progress") == 42.4, f"core update shows live step and percent {j}")
        await asyncio.sleep(1.6)
        st, d, _ = await call("GET", f"/customers/{cid}/agent/jobs/{jid}", cookie=c); check(d["state"] == "done" and ("+" in d["finished"][19:] or "-" in d["finished"][19:]), f"core update job done, time with offset {d}")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/update/entity/update.kitchen_plug_firmware", {}, cookie=c)
        jid = d["id"]; await asyncio.sleep(0.5)
        st, d, _ = await call("GET", f"/customers/{cid}/agent/jobs/{jid}", cookie=c)
        check(d["target"] == "entity:update.kitchen_plug_firmware" and d.get("progress") == 65 and d.get("step") == "Installing", f"firmware install shows percent {d}")
        await asyncio.sleep(1.6)
        # Marketplace (community) items: refused until the owner turns the option on; then the warning is accepted for support
        st, d, _ = await call("POST", f"/customers/{cid}/agent/update/entity/update.hacs_update", {}, cookie=c)
        check(st == 403 and "Marketplace" in d.get("error", ""), f"Marketplace install refused while the option is off {st} {d}")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/household", cookie=c)
        check(st == 403 and "household" in d.get("error", ""), f"household management refused while the option is off {st} {d}")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/dashboards", cookie=c)
        check(st == 403 and "dashboards" in d.get("error", ""), f"dashboard setup refused while the option is off {st} {d}")
        agent_proc.terminate(); agent_proc.wait(10)
        opts = json.loads((T / "agent/options.json").read_text()); opts["allow_marketplace"] = True; opts["allow_household"] = True; opts["allow_dashboards"] = True
        (T / "agent/options.json").write_text(json.dumps(opts))
        # pretend the owner accepted an older agreement: support must stay off until they accept the new one
        stj = json.loads((T / "agent/state.json").read_text()); stj["agreement"]["version"] = "1"; stj.pop("told_version", None)
        (T / "agent/state.json").write_text(json.dumps(stj))
        procs.append(spawn([sys.executable, str(ROOT / "addon/remote_support/agent/agent.py")], agent_env)); agent_proc = procs[-1]
        await wait_http(s, "http://127.0.0.1:8099/"); await asyncio.sleep(1)
        async with s.get("http://127.0.0.1:8099/api/state") as r: ps = await r.json()
        check(ps["agreement"]["updated"] and ps["agreement"]["accepted"] is None and not ps["active"], "older acceptance: panel asks to accept the updated agreement")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/status", cookie=c); check(st in (403, 502), f"support off until the updated agreement is accepted ({st})")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/hello", cookie=c)
        check(st == 200 and d["state"] == "waiting_for_agreement" and d["agreement"]["accepted"] == "1", f"box says it waits for the owner {st} {d}")
        st, d, _ = await call("GET", "/customers", cookie=c)
        bx = next(x for x in d["customers"] if x["id"] == cid)["box"]
        check(bx and bx.get("agent_state") == "waiting_for_agreement", f"box list shows 'waiting for agreement' {bx}")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/hello/remind", {}, cookie=c); check(st == 200, f"admin reminds the owner {st} {d}")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/hello/remind", {}, cookie=c); check(st == 429, f"reminders are limited ({st})")
        async with s.get("http://127.0.0.1:9001/_calls") as r: ncalls = await r.json()
        check("CORE POST /services/persistent_notification/create" in ncalls, "owner told in Home Assistant that the agreement changed")
        async with s.post("http://127.0.0.1:8099/api/accept", json={"version": ps["agreement"]["version"]}, headers={"X-Remote-User-Display-Name": "Pat Owner"}) as r: check(r.status == 200, "owner accepts the updated agreement")
        for _ in range(40):
            st, d, _ = await call("GET", f"/customers/{cid}/agent/status", cookie=c)
            if st == 200: break
            await asyncio.sleep(0.5)
        check(st == 200 and d["permissions"]["marketplace"], f"agent back with Marketplace allowed {st}")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/update/entity/update.hacs_update", {}, cookie=c)
        jid = d["id"]; await asyncio.sleep(1)
        st, d, _ = await call("GET", f"/customers/{cid}/agent/jobs/{jid}", cookie=c)
        async with s.get("http://127.0.0.1:9001/_calls") as r: mcalls = await r.json()
        check(d["state"] == "done" and "WS marketplace/warning/accept" in mcalls, f"Marketplace warning accepted, then the update installs {d}")
        async with s.get("http://127.0.0.1:8099/api/state") as r: ps = await r.json()
        check(any("Marketplace warning" in e["action"] for e in ps["audit"]), "owner panel shows the Marketplace acceptance")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/addons/5c53de3b_esphome/install", cookie=c); check(st == 403, "install of non-listed add-on refused")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/../../users", cookie=c); check(st in (400, 404), f"path traversal refused ({st})")
        async with s.get("http://127.0.0.1:8765/v1/status", headers={"Authorization": "Bearer wrong"}) as r: check(r.status == 401, "agent refuses a wrong token")
        async with s.get("http://127.0.0.1:8765/v1/states") as r: check(r.status in (401, 404), "no generic state route on agent")
        async with s.get("http://127.0.0.1:9001/_calls") as r: calls = await r.json()
        check(any("POST /core/update" in x for x in calls), "supervisor got the core update")
        check(not any("camera_proxy" in x for x in calls), "agent never asked for camera images")

        # ---- tech user
        st, d, ck = await call("POST", "/login", {"username": "tech1", "password": tech_pw}); tc = ck.value
        await call("POST", "/me/password", {"current": tech_pw, "new": "tech-password-long-1"}, cookie=tc)
        st, d, _ = await call("GET", "/users", cookie=tc); check(st == 403, "tech cannot manage users")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/status", cookie=tc); check(st == 200, "tech can do support")

        # ---- support levels
        tmp = {}
        for name, role in (("view1", "viewer"), ("sup1", "support1")):
            st, d, _ = await call("POST", "/users", {"username": name, "role": role}, cookie=c); tmp[name] = d["temporary_password"]
        sess = {}
        for name in tmp:
            st, d, ck = await call("POST", "/login", {"username": name, "password": tmp[name]}); sess[name] = ck.value
            await call("POST", "/me/password", {"current": tmp[name], "new": name + "-long-password"}, cookie=ck.value)
        st, d, _ = await call("GET", f"/customers/{cid}/agent/status", cookie=sess["view1"]); check(st == 200, "viewer sees status")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/update/core", {}, cookie=sess["view1"]); check(st == 403, "viewer cannot update")
        # household people, managed by support (names and settings only)
        hh = f"/customers/{cid}/agent/household"
        st, d, _ = await call("GET", hh, cookie=sess["view1"]); check(st == 403, "viewer cannot see household people")
        st, d, _ = await call("POST", hh + "/people", {"name": "Emma", "role": "kid", "pin": "4821", "areas": ["emma_room"]}, cookie=sess["sup1"])
        check(st == 200 and d.get("role") == "kid" and d.get("areas") == ["emma_room"] and "secret" not in d, f"support L1 adds a kid {st} {d}")
        kid_id = d.get("id")
        st, d, _ = await call("POST", hh + "/people", {"name": "Max", "role": "kid", "pin": "1234"}, cookie=sess["sup1"])
        check(st == 400 and "easy" in d.get("error", ""), f"easy PIN refused for support too {st}")
        st, d, _ = await call("GET", hh, cookie=sess["sup1"])
        check(st == 200 and [p["name"] for p in d["people"]] == ["Emma"] and d["areas"] and d["entities"], "support sees people, rooms and device names")
        check("log" not in d and "urls" in d and all(set(e) == {"entity_id", "name", "domain", "area"} for e in d["entities"]),
              "support gets no activity log and no device states")
        st, d, _ = await call("POST", f"{hh}/people/{kid_id}", {"disabled": True}, cookie=sess["sup1"])
        check(st == 200 and d.get("disabled") and not d.get("active"), "support L1 disables a person")
        st, d, _ = await call("POST", f"{hh}/people/{kid_id}", {"disabled": False, "allow": ["lock.front_door"]}, cookie=sess["sup1"])
        check(st == 400 and "never" in d.get("error", ""), "support cannot give a kid a lock either")
        st, d, _ = await call("POST", f"{hh}/people/{kid_id}/secret", {"pin": "5930"}, cookie=sess["sup1"]); check(st == 200, "support sets a new PIN")
        st, d, _ = await call("GET", f"{hh}/people/{kid_id}/preview", cookie=c); check(st in (404, 405), f"support has no preview ({st})")
        st, d, _ = await call("DELETE", f"{hh}/people/{kid_id}", cookie=sess["sup1"]); check(st == 403, "support L1 cannot delete a person")
        st, d, _ = await call("DELETE", f"{hh}/people/{kid_id}", cookie=c); check(st == 200, "admin deletes a person")
        st, d, _ = await call("GET", hh, cookie=c); check(st == 200 and d["people"] == [], "person gone")
        hlog = [json.loads(x) for x in (T / "agent/household.log").read_text().splitlines()]
        check(any(e["who"] == "support (sup1)" and e["action"] == "added kid Emma" for e in hlog)
              and any(e["who"] == "support (admin)" and e["action"] == "removed Emma" for e in hlog), "owner's household log names the staff member")
        st, d, _ = await call("GET", "/audit", cookie=c)
        check(any(a["action"] == "Removed a household person" for a in d) and any(a["action"] == "Added a household person" for a in d), "portal audit lists household changes")
        # family dashboards, set up by support (names, types and rooms only)
        db_ = f"/customers/{cid}/agent/dashboards"
        st, d, _ = await call("GET", db_, cookie=sess["view1"]); check(st == 403, "viewer cannot open the dashboards editor")
        st, d, _ = await call("GET", db_, cookie=sess["sup1"])
        check(st == 200 and d["suggestion"]["floors"] and "21.4" not in json.dumps(d), f"support L1 sees the suggestion, no readings ({st})")
        spec = d["suggestion"]
        st, d, _ = await call("POST", db_, {"spec": spec}, cookie=sess["sup1"]); check(st == 200 and d["spec"]["languages"] == ["en", "fr"], f"support saves the dashboards {st}")
        st, d, _ = await call("POST", f"{db_}/publish", {"spec": spec}, cookie=sess["sup1"]); check(st == 200 and d["paths"] == ["home-en", "home-fr"], f"support publishes {st} {d}")
        st, d, _ = await call("POST", f"{db_}/publish", {"spec": {**spec, "url_path": {"en": "family-board", "fr": "home-fr"}}, "take_over": True}, cookie=sess["sup1"])
        check(st == 409, f"support cannot overwrite the owner's own dashboard ({st})")
        async with s.get("http://127.0.0.1:8099/api/state") as r: ps = await r.json()
        check(any(e["action"].startswith("published the dashboards") and "sup1" in e.get("who", json.dumps(e)) for e in ps["audit"]), "owner's log names the staff member who published")
        st, d, _ = await call("GET", "/audit", cookie=c)
        check(any(a["action"] == "Published the family dashboards" for a in d) and any(a["action"] == "Saved the family dashboards" for a in d), "portal audit lists dashboard changes")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/backups", {}, cookie=sess["sup1"]); check(st == 202, "support L1 takes a backup")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/addons/core_mosquitto/uninstall", {}, cookie=sess["sup1"]); check(st == 403, "support L1 cannot remove apps")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/store/repositories", cookie=sess["sup1"])
        rp = {r["slug"]: r for r in d} if st == 200 else {}
        check(rp.get("91864324", {}).get("ours") and rp.get("core", {}).get("installed") == ["core_mosquitto"], f"repositories listed with their installed apps {st} {d}")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/store/repositories/a0268524/remove", {}, cookie=sess["sup1"]); check(st == 403, "support L1 cannot remove repositories")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/store/repositories/91864324/remove", {}, cookie=c); check(st == 403, f"Remote Support's own repository is kept ({st})")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/store/repositories/core/remove", {}, cookie=c); check(st == 409 and "core_mosquitto" in d.get("error", ""), f"repository with installed apps refused {st} {d}")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/store/repositories/a0268524/remove", {}, cookie=c)
        async with s.get("http://127.0.0.1:9001/_calls") as r: rcalls = await r.json()
        check(st == 200 and "DELETE /store/repositories/a0268524" in rcalls, f"admin removes an unused repository {st} {d}")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/resolution/issue/27ed2ce833b2530fb66fd79b5d9feb67/dismiss", {}, cookie=sess["sup1"])
        async with s.get("http://127.0.0.1:9001/_calls") as r: rcalls = await r.json()
        check(st == 200 and "DELETE /resolution/issue/27ed2ce833b2530fb66fd79b5d9feb67" in rcalls, f"support dismisses a resolved issue {st} {d}")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/resolution/check", {}, cookie=sess["sup1"])
        async with s.get("http://127.0.0.1:9001/_calls") as r: rcalls = await r.json()
        check(st == 200 and "issues" in d and "POST /resolution/healthcheck" in rcalls, f"support L1 reruns the health checks {st} {d}")
        # NetBird server moves: a renamed server is followed on start; an Admin can move a box while it is connected
        check((T / "agent/stub_mgmt").read_text().strip() == "https://nb2.example.com", "box enrolled under a moved server name uses the new name")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/status", cookie=c); check(d.get("management_url") == "https://nb2.example.com", "status reports the server name in use")
        ld = d.get("load") or {}
        check(0 <= ld.get("cpu_percent", -1) <= 100 and ld.get("mem_total", 0) > ld.get("mem_used", -1) > 0 and ld.get("cores"), f"status reports box CPU and RAM {ld}")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/link/server", {"management_url": "https://nb3.example.com"}, cookie=sess["sup1"]); check(st == 403, "support L1 cannot move a box")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/link/server", {"management_url": "http://nb3.example.com/x"}, cookie=c); check(st == 400, f"bad server address refused ({st})")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/link/server", {"management_url": "https://nb3.example.com"}, cookie=c); check(st == 202, f"admin moves the box {st} {d}")
        await asyncio.sleep(9)
        st, d, _ = await call("GET", f"/customers/{cid}/agent/status", cookie=c)
        check((T / "agent/stub_mgmt").read_text().strip() == "https://nb3.example.com" and d.get("management_url") == "https://nb3.example.com", "box moved to the new server name and keeps it")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/integrations/remove", {"entry_ids": ["uptime0001"]}, cookie=sess["sup1"]); check(st == 403, "support L1 cannot remove integrations")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/integrations/remove", {"entry_ids": ["frigate0001"]}, cookie=c); check(st == 403, f"camera integration cannot be removed by support ({st})")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/integrations/remove", {"entry_ids": ["uptime0001"]}, cookie=c)
        check(st == 202, f"admin removes an unused integration as a job {st} {d}")
        jid = d["id"]; await asyncio.sleep(1)
        st, d, _ = await call("GET", f"/customers/{cid}/agent/jobs/{jid}", cookie=c)
        async with s.get("http://127.0.0.1:9001/_calls") as r: icalls = await r.json()
        bi = max((k for k, x in enumerate(icalls) if x == "POST /backups/new/partial"), default=-1)
        di = icalls.index("CORE DELETE /config/config_entries/entry/uptime0001") if "CORE DELETE /config/config_entries/entry/uptime0001" in icalls else -1
        check(d["state"] == "done" and d["result"]["removed"] == ["Uptime Kuma (uptime_kuma)"] and 0 <= bi < di, f"config backed up, then the integration removed {d}")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/addons/91864324_remote_support/uninstall", {}, cookie=c); check(st == 403, f"Remote Support never removes itself ({st})")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/addons/core_mosquitto/uninstall", {"remove_config": False}, cookie=c)
        check(st == 202 and d.get("target") == "addon:core_mosquitto", f"admin removes an app as a job {st} {d}")
        jid = d["id"]; await asyncio.sleep(1)
        st, d, _ = await call("GET", f"/customers/{cid}/agent/jobs/{jid}", cookie=c)
        async with s.get("http://127.0.0.1:9001/_calls") as r: ucalls = await r.json()
        bi = ucalls.index("POST /backups/new/partial") if "POST /backups/new/partial" in ucalls else -1
        ui = ucalls.index("POST /addons/core_mosquitto/uninstall") if "POST /addons/core_mosquitto/uninstall" in ucalls else -1
        check(d["state"] == "done" and 0 <= bi < ui, f"app backed up first, then removed {d}")
        st, d, _ = await call("GET", f"/customers/{cid}/agent/logs/core", cookie=sess["sup1"]); check(st == 403, "support L1 cannot read logs")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/flows", {"handler": "shelly"}, cookie=sess["sup1"]); check(st == 403, "support L1 cannot set up integrations")
        st, d, _ = await call("GET", "/invoices", cookie=sess["sup1"]); check(st == 403, "support L1 has no billing")
        st, d, _ = await call("GET", "/audit", cookie=sess["view1"]); check(st == 403, "viewer has no activity log")

        # ---- billing (customers sign in at domova.ca, not here)
        st, d, _ = await call("POST", "/settings", {"business_name": "Domova", "invoice_prefix": "DOM", "payment_instructions": "Interac e-Transfer"}, cookie=c); check(st == 200 and d["invoice_prefix"] == "DOM", "billing settings saved")
        st, d, _ = await call("POST", "/plans", {"name": "Care monthly", "price": "30.00", "period": "month"}, cookie=c); check(st == 200 and d[0]["price_cents"] == 3000, "plan added")
        pid = d[0]["id"]
        st, d, _ = await call("POST", f"/customers/{cid}", {"plan_id": pid, "renews": "2026-12-01", "email": "pat@example.com"}, cookie=c); check(st == 200, "customer gets plan")
        st, d, _ = await call("POST", f"/customers/{cid}/invoice-plan", cookie=c)
        check(st == 200 and d["status"] == "draft" and d["total_cents"] == 3449 and "2026-12-01 to 2026-12-31" in d["lines"][0]["description"], f"plan invoice drafted with GST+QST ({d.get('total_cents')})")
        inv1 = d["id"]
        st, d, _ = await call("GET", "/customers", cookie=c); check(next(x for x in d["customers"] if x["id"] == cid)["renews"] == "2027-01-01", "renewal date moved on")
        st, d, _ = await call("POST", f"/customers/{cid}/members", {"email": "pat@example.com"}, cookie=c); check(st in (404, 405), f"no member logins any more ({st})")
        st, d, _ = await call("GET", "/account", cookie=c); check(st in (404, 405), f"no member pages any more ({st})")
        st, d, _ = await call("POST", f"/invoices/{inv1}", {"action": "send", "issued": "2026-11-30"}, cookie=c); check(st == 200 and d["number"] == "DOM-2026-0001" and d["due"] == "2026-12-30", "invoice issued with number and due date")
        st, d, _ = await call("POST", f"/invoices/{inv1}", {"lines": [{"description": "x", "qty": 1, "unit": "1"}]}, cookie=c); check(st == 409, "issued invoice cannot change")
        st, d, _ = await call("POST", f"/invoices/{inv1}", {"action": "paid", "paid_note": "etransfer ref 123"}, cookie=c); check(st == 200 and d["status"] == "paid", "payment recorded")
        st, d, _ = await call("POST", "/customers", {"name": "Other Home"}, cookie=c); other = d["id"]
        st, d, _ = await call("POST", "/invoices", {"customer_id": other, "lines": [{"description": "Setup", "qty": 2, "unit": "45"}]}, cookie=c); inv2 = d["id"]
        await call("POST", f"/invoices/{inv2}", {"action": "send"}, cookie=c)
        st, d, _ = await call("GET", "/tickets", cookie=c); check(st == 404, f"no requests tab any more ({st})")
        st, d, _ = await call("DELETE", f"/customers/{cid}", cookie=c); check(st == 409, "customer with invoices cannot be deleted")

        # ---- phone access: set up by itself (random name), then renamed by an Admin
        auto = None
        for _ in range(40):
            st, d, _ = await call("GET", "/customers", cookie=c)
            auto = next(x for x in d["customers"] if x["id"] == cid)["phone"]
            if auto["cert_ok"]: break
            await asyncio.sleep(0.5)
        import re as _re
        check(auto["cert_ok"] and _re.fullmatch(r"[a-z][a-z0-9]{5}", auto["name"] or "") and auto["url"] == f"https://{auto['name']}.home.example.com",
              f"phone access set up automatically with a random name ({auto})")
        st, d, _ = await call("POST", f"/customers/{cid}/agent/phone/csr", {"name": "x.home.example.com"}, cookie=c); check(st == 403, "staff cannot call the box's certificate routes")
        st, d, _ = await call("POST", f"/customers/{cid}/phones", {"name": "test"}, cookie=sess["sup1"]); check(st == 403, "only an Admin sets up phone access")
        st, d, _ = await call("POST", f"/customers/{cid}/phones", {"name": "Bad Name"}, cookie=c); check(st == 400, "bad phone name refused")
        st, d, _ = await call("POST", f"/customers/{cid}/phones", {"name": "test"}, cookie=c)
        check(st == 200 and d["url"] == "https://test.home.example.com" and d["cert_ok"] and not d["error"], f"phone access set up ({d})")
        async with s.get("http://127.0.0.1:9002/_cf") as r: cfs = await r.json()
        check(sorted((x["name"], x["content"], x["proxied"]) for x in cfs["records"]) == [("test-family.home.example.com", "127.0.0.1", False), ("test.home.example.com", "127.0.0.1", False)],
              f"DNS-only A records to the box's NetBird address, for Home Assistant and the household app ({cfs['records']})")
        check(d.get("family_url") == "https://test-family.home.example.com", f"certificate covers the household app's own name ({d.get('family_url')})")
        async with s.get("http://127.0.0.1:9002/_nb") as r: nbs = await r.json()
        g = {x["name"]: x for x in nbs["groups"]}
        pol = next((x for x in nbs["policies"] if x["name"] == "phones-ha-test-family"), None)
        check(pol is not None and pol["rules"][0]["ports"] == ["443", "8443"] and pol["rules"][0]["sources"] == [g["phones-ha-test-family"]["id"]]
              and pol["rules"][0]["destinations"] == [g["box-ha-test-family"]["id"]] and [x["id"] for x in g["box-ha-test-family"]["peers"]] == ["peer1"],
              "NetBird: the owner's phones reach this box only, TCP 443 + 8443")
        import ssl as _ssl
        ctx = _ssl.create_default_context(cafile=str(ca / "ca.pem")); ctx.verify_flags &= ~_ssl.VERIFY_X509_STRICT
        line = ""
        for _ in range(20):
            try:
                rd, wr = await asyncio.open_connection("127.0.0.1", 9443, ssl=ctx, server_hostname="test.home.example.com")
                wr.write(b"GET /supervisor/info HTTP/1.1\r\nHost: test.home.example.com\r\nConnection: close\r\n\r\n"); await wr.drain()
                line = (await rd.readline()).decode().strip(); wr.close(); break
            except (OSError, _ssl.SSLError) as e:
                line = repr(e); await asyncio.sleep(0.3)
        check(line.startswith("HTTP/1.1 200"), f"phone https: certificate valid for the name, relayed to Home Assistant ({line})")
        hl = ""
        for _ in range(20):
            try:
                rd, wr = await asyncio.open_connection("127.0.0.1", 9444, ssl=ctx, server_hostname="test.home.example.com")
                wr.write(b"GET /api/people HTTP/1.1\r\nHost: test.home.example.com\r\nConnection: close\r\n\r\n"); await wr.drain()
                hl = (await rd.readline()).decode().strip(); wr.close(); break
            except (OSError, _ssl.SSLError) as e:
                hl = repr(e); await asyncio.sleep(0.3)
        check(hl.startswith("HTTP/1.1 200"), f"household app over NetBird: https on :8443 with the same certificate ({hl})")
        async def get443(host, path):
            rd, wr = await asyncio.open_connection("127.0.0.1", 9443, ssl=ctx, server_hostname=host)
            wr.write(f"GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode()); await wr.drain()
            out = (await rd.read()).decode("utf-8", "replace"); wr.close(); return out
        fam = await get443("test-family.home.example.com", "/api/people")
        ha = await get443("test.home.example.com", "/api/people")
        check(fam.startswith("HTTP/1.1 200") and "\r\n\r\n[" in fam and "\r\n\r\n[" not in ha,
              f"port 443: test-family.<domain> is the household app, the box's own name stays Home Assistant ({fam[:60]!r} / {ha[:60]!r})")
        async def phone_get():
            rd, wr = await asyncio.open_connection("127.0.0.1", 9443, ssl=ctx, server_hostname="test.home.example.com")
            wr.write(b"GET /supervisor/info HTTP/1.1\r\nHost: test.home.example.com\r\nConnection: close\r\n\r\n"); await wr.drain()
            l = (await rd.readline()).decode().strip(); wr.close(); return l
        async with s.post("http://127.0.0.1:9001/_core_ssl?on=1") as r: pass
        st, d, _ = await call("POST", f"/customers/{cid}/phones", {"renew": True}, cookie=c)  # listener restarts, reads "HA has HTTPS"
        async with s.post("http://127.0.0.1:9001/_core_ssl?on=0") as r: pass  # the owner turns Home Assistant's own HTTPS off
        line = await phone_get()
        check(d.get("cert_ok") and line.startswith("HTTP/1.1 200"), f"phone https keeps working when Home Assistant's own HTTPS is turned off ({line})")
        st, d, _ = await call("POST", f"/customers/{cid}/phones/code", cookie=c)
        check(st == 200 and d["key"] and d["management_url"] == "https://nb.example.com" and d["url"] == "https://test.home.example.com", "phone code issued")
        async with s.get("http://127.0.0.1:9002/_nb") as r: nbs = await r.json()
        k = nbs["keys"][-1]; check(k["type"] == "reusable" and k["auto_groups"] == [g["phones-ha-test-family"]["id"]] and not k["ephemeral"], "phone code joins the phones group only")
        check(len(nbs["peers"]) == 1, "a phone code does not touch the box")
        # the owner adds a phone in Home Assistant: one-time code from the portal, QR code, join page, list, remove
        own = {"X-Remote-User-Display-Name": "Pat Owner"}
        async with s.post("http://127.0.0.1:8099/api/phones", json={"name": "Pat's Pixel"}, headers=own) as r: st, d = r.status, await r.json()
        check(st == 200 and d["join_url"].startswith("http://127.0.0.1:8080/join/") and d["key"] and d["management_url"] == "https://nb.example.com"
              and d["hours"] == 24, f"owner gets a one-time phone code without staff {st} {d.get('error')}")
        check((d.get("qr") or "").find("<svg") >= 0, "panel gets a QR code of the join link")
        join, key = d["join_url"], d["key"]
        async with s.get("http://127.0.0.1:9002/_nb") as r: nbs = await r.json()
        k = next(x for x in nbs["keys"] if x["key"] == key)
        check(k["type"] == "one-off" and k["usage_limit"] == 1 and k["expires_in"] == 86400 and k["auto_groups"] == [g["phones-ha-test-family"]["id"]],
              "owner's code: one phone, 24 hours, phone group only")
        async with s.get(join) as r: st, page = r.status, await r.text()
        check(st == 200 and key in page and "https://nb.example.com" in page and "https://test-family.home.example.com" in page and "id6469329339" in page,
              "join page on the phone: app links, server, code, addresses")
        check("homeassistant://invite#url=https%3A%2F%2Ftest.home.example.com" in page and "id1099568401" in page,
              "join page opens the Home Assistant app already set up with the address")
        async with s.get(join + "?os=windows") as r: wpage = await r.text()
        check("pkgs.netbird.io/windows/$a" in wpage and f"--setup-key {key}" in wpage and "--management-url https://nb.example.com" in wpage,
              "join page for Windows: one PowerShell command installs NetBird and joins with the code")
        async with s.get(join, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5)"}) as r: mpage = await r.text()
        check("pkgs.netbird.io/macos/universal" in mpage and f"--setup-key {key}" in mpage and "homeassistant://invite" in mpage,
              "join page on a Mac: Terminal command, then the Home Assistant app already set up")
        async with s.get("http://127.0.0.1:8099/api/phones") as r: d = await r.json()
        check(d["phone_url"] == "https://test.home.example.com" and (d["external_url"] or "").endswith(".home.example.com")
              and d["external_url"] != d["phone_url"], f"empty External URL filled with the first phone address, later ones don't replace it {d.get('external_url')}")
        async with s.post("http://127.0.0.1:8099/api/phone/external", json={}, headers=own) as r: st = r.status
        async with s.get("http://127.0.0.1:8099/api/phones") as r: d = await r.json()
        check(st == 200 and d["external_url"] == "https://test.home.example.com", "owner sets the External URL to the phone address")
        async with s.get(join[:-4] + "xxxx") as r: check(r.status == 404, "wrong join link refused")
        async with s.post("http://127.0.0.1:9002/api/_join", json={"key": key, "name": "pixel-9"}, headers={"Authorization": "Token testtoken"}) as r: pass
        async with s.get("http://127.0.0.1:8099/api/phones") as r: d = await r.json()
        check([p["name"] for p in d["phones"]] == ["pixel-9"] and d["phones"][0]["connected"] and d["pending"] == [], f"owner sees the phone that joined, its code is gone {d}")
        async with s.get(join) as r: check(r.status == 404, "a used join link stops working")
        phone_id = d["phones"][0]["id"]
        async with s.post("http://127.0.0.1:8099/api/phones/peer1/remove", json={}) as r: check(r.status == 404, "the box itself can't be removed as a phone")
        async with s.get("http://127.0.0.1:8080/api/box/phones", headers={"X-Box": "ha-test-family", "Authorization": "Bearer wrong"}) as r:
            check(r.status == 401, "portal refuses a wrong box token")
        async with s.post(f"http://127.0.0.1:8099/api/phones/{phone_id}/remove", json={}, headers=own) as r: st = r.status
        async with s.get("http://127.0.0.1:8099/api/phones") as r: d = await r.json()
        check(st == 200 and d["phones"] == [], "owner removes a phone, it is cut off")
        for i in range(5):
            async with s.post("http://127.0.0.1:8099/api/phones", json={"name": f"p{i}"}) as r: st = r.status
        check(st == 429, f"phone codes are limited per hour ({st})")
        async with s.get("http://127.0.0.1:8099/api/state") as r: ps = await r.json()
        check(any(e["action"].startswith("made a one-time code for a phone") and e["who"] == "Pat Owner" for e in ps["audit"]), "owner's log lists the phone code")
        async with s.get("http://127.0.0.1:8099/api/state") as r: ps = await r.json()
        check(ps["phone"]["https"] and ps["phone"]["name"] == "test.home.example.com" and ps["phone"]["expires"], f"owner panel shows the phone address and certificate ({ps['phone']})")
        st, d, _ = await call("GET", "/customers", cookie=c); check(next(x for x in d["customers"] if x["id"] == cid)["phone"]["cert_ok"], "customer list shows the phone certificate")

        # ---- owner pauses
        async with s.post("http://127.0.0.1:8099/api/pause", json={"paused": True}) as r: pass
        await asyncio.sleep(1)
        st, d, _ = await call("GET", f"/customers/{cid}/agent/status", cookie=c); check(st in (403, 502), f"paused: support blocked ({st})")
        async with s.get("http://127.0.0.1:9123/supervisor/info", headers={"Authorization": "Bearer suptoken"}) as r: check(r.status < 500, f"paused: phone access still relays to Home Assistant ({r.status})")
        async with s.get("http://127.0.0.1:8099/api/state") as r: check((await r.json())["phone_access"], "panel shows phone access on")
        async with s.get("http://127.0.0.1:8099/api/state") as r: ps = await r.json()
        check(len(ps["audit"]) > 5 and ps["audit"][0]["action"] == "paused support", "owner audit log records actions")
        st, d, _ = await call("GET", "/audit", cookie=c); check(st == 200 and len(d) > 5, "portal audit log")
        st, d, _ = await call("POST", "/customers", {"name": "Throwaway"}, cookie=c)
        st, d, _ = await call("DELETE", f"/customers/{d['id']}", cookie=c); check(st == 200, "customer without invoices removed")
    for p in procs: p.terminate()
    print("\n%d failed" % len(FAILS) if FAILS else "\nALL PASSED")
    if FAILS:
        for f in ("portal.log", "agent.log", "fakes.log"):
            print(f"--- {f}"); print((T / f).read_text()[-3000:])
    sys.exit(1 if FAILS else 0)

asyncio.run(main())
