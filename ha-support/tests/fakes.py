"""Fake Supervisor + Core (port 9001) and fake NetBird management API (port 9002) for tests."""
import asyncio, json
from aiohttp import web

ok = lambda d: web.json_response({"result": "ok", "data": d})
CALLS = []
BUSY = set()
MARKET = {"accepted": False}
SELF = {"slug": "91864324_remote_support", "ingress_panel": False, "network": {"8100/tcp": 8100}, "version": "0.8.0",
        "version_latest": "0.8.1", "update_available": True, "auto_update": False}  # this add-on, as Supervisor sees it
CORE = {"ssl": False}  # whether Home Assistant itself serves HTTPS (POST /_core_ssl?on=1)  # what the fakes are "updating" right now

async def sup(request):
    p = request.path
    CALLS.append(f"{request.method} {p}")
    table = {
        "/core/info": {"version": "2026.11.1", "version_latest": "2026.11.3", "update_available": True, "boot": True, "machine": "raspberrypi5-64", "ssl": CORE["ssl"]},
        "/os/info": {"version": "16.2", "version_latest": "16.2", "update_available": False, "board": "rpi5-64"},
        "/supervisor/info": {"version": "2026.11.0", "version_latest": "2026.11.0", "update_available": False, "channel": "stable", "healthy": True, "supported": True},
        "/host/info": {"hostname": "homeassistant", "operating_system": "Home Assistant OS 16.2", "disk_total": 58.0, "disk_used": 12.3, "disk_free": 45.7},
        "/resolution/info": {"unsupported": [], "unhealthy": [], "issues": [], "suggestions": []},
        "/info": {"machine": "raspberrypi5-64"},
        "/network/info": {"interfaces": [{"interface": "end0", "primary": True, "ipv4": {"address": ["192.0.2.10/24"]}}]},
        "/store/repositories": [{"slug": "core", "name": "Official add-ons", "source": "core"},
                                {"slug": "91864324", "name": "Domova add-ons", "source": "https://github.com/DomovaInc/ha-remote-support"},
                                {"slug": "a0268524", "name": "Josh's add-ons", "source": "https://github.com/joshgetter/hassio-addons"}],
        "/available_updates": {"available_updates": [{"update_type": "core", "version_latest": "2026.11.3"}]},
        "/addons": {"addons": [{"name": "Mosquitto", "slug": "core_mosquitto", "version": "6.4", "version_latest": "6.5", "update_available": True, "state": "started"}]},
        "/backups": {"backups": [{"slug": "abc", "name": "nightly", "date": "2026-11-29T03:00:00", "type": "full", "size": 220.1}]},
    }
    if p in table:
        return ok(table[p])
    if p == "/addons/self/info":
        return ok(SELF)
    if p == "/addons/self/options" and request.method == "POST":
        SELF.update({k: v for k, v in (await request.json()).items() if k in ("ingress_panel", "auto_update")})
        return ok({})
    if p == "/jobs/info":
        jobs = []
        if "core" in BUSY:
            jobs.append({"name": "home_assistant_core_update", "reference": None, "done": False, "progress": 0, "stage": None, "child_jobs": [
                {"name": "backup_manager_partial_backup", "done": True, "progress": 0, "child_jobs": []},
                {"name": "docker_interface_install", "done": False, "progress": 42.37, "stage": None, "child_jobs": []}]})
        return ok({"jobs": jobs})
    if request.method == "DELETE" and (p.startswith("/store/repositories/") or p.startswith("/resolution/issue/")):
        return ok({})
    if p.endswith("/logs"):
        # streamed in several chunks, like the real journal
        r = web.StreamResponse(headers={"Content-Type": "text/plain"}); await r.prepare(request)
        for part in ("2026-11-30 INFO started\n", "password: hunter2 user=bob@example.com\n", "x" * 50 + "\n", "ERROR something broke"):
            await r.write(part.encode()); await asyncio.sleep(0.05)
        await r.write_eof(); return r
    if p == "/core/update":
        BUSY.add("core")
        try: await asyncio.sleep(1.5)
        finally: BUSY.discard("core")
        return ok({})
    if request.method == "POST":
        await asyncio.sleep(0.2)
        return ok({})
    return web.json_response({"result": "error", "message": f"fake: no {p}"}, status=404)

STATES = [
    {"entity_id": "update.home_assistant_core_update", "state": "on", "attributes": {"title": "Home Assistant Core", "installed_version": "2026.11.1", "latest_version": "2026.11.3"}},
    {"entity_id": "update.kitchen_plug_firmware", "state": "on", "attributes": {"title": "Kitchen plug", "installed_version": "1.0", "latest_version": "1.2", "device_class": "firmware"}},
    {"entity_id": "update.hacs_update", "state": "off", "attributes": {"title": "HACS", "installed_version": "2.0", "latest_version": "2.0"}},
    {"entity_id": "update.mosquitto_broker_update", "state": "on", "attributes": {"title": "Mosquitto", "installed_version": "6.4", "latest_version": "6.5"}},
    {"entity_id": "camera.front_door", "state": "unavailable", "attributes": {"entity_picture": "/api/camera_proxy/camera.front_door?token=SECRET"}},
    {"entity_id": "sensor.living_temp", "state": "21.4", "attributes": {}},
    {"entity_id": "sensor.garage_temp", "state": "unavailable", "attributes": {}},
    # household: rooms
    {"entity_id": "light.emma_lamp", "state": "off", "attributes": {"friendly_name": "Emma's lamp", "supported_color_modes": ["brightness"]}},
    {"entity_id": "media_player.emma_speaker", "state": "paused", "attributes": {"friendly_name": "Emma's speaker", "volume_level": 0.3}},
    {"entity_id": "switch.emma_pc_plug", "state": "on", "attributes": {"friendly_name": "Gaming PC plug"}},
    {"entity_id": "light.kitchen", "state": "on", "attributes": {"friendly_name": "Kitchen", "brightness": 200}},
    {"entity_id": "light.hall", "state": "off", "attributes": {"friendly_name": "Hall"}},
    {"entity_id": "lock.front_door", "state": "locked", "attributes": {"friendly_name": "Front door"}},
    {"entity_id": "lock.emma_window", "state": "locked", "attributes": {"friendly_name": "Emma's window lock"}},
    {"entity_id": "switch.kitchen_config", "state": "on", "attributes": {"friendly_name": "Kitchen plug LED"}},
    # integrations: a WLED strip, a custom (HACS) printer integration, a phone
    {"entity_id": "light.stairs_wled", "state": "on", "attributes": {"friendly_name": "Stairs WLED", "effect": "Rainbow"}},
    {"entity_id": "select.stairs_wled_preset", "state": "Evening", "attributes": {"friendly_name": "Stairs WLED Preset"}},
    {"entity_id": "select.stairs_wled_color_palette", "state": "Party", "attributes": {"friendly_name": "Stairs WLED Color palette"}},
    {"entity_id": "number.stairs_wled_speed", "state": "128", "attributes": {"friendly_name": "Stairs WLED Speed"}},
    {"entity_id": "switch.stairs_wled_nightlight", "state": "off", "attributes": {"friendly_name": "Stairs WLED Nightlight"}},
    {"entity_id": "sensor.stairs_wled_estimated_current", "state": "512", "attributes": {"friendly_name": "Stairs WLED Estimated current"}},
    {"entity_id": "sensor.printer_progress", "state": "42", "attributes": {"friendly_name": "P1S Print progress"}},
    {"entity_id": "button.printer_pause", "state": "unknown", "attributes": {"friendly_name": "P1S Pause printing"}},
    {"entity_id": "sensor.pat_phone_battery", "state": "80", "attributes": {"friendly_name": "Pat phone battery"}},
    # a battery blind: its battery level is a diagnostic sensor on the same device
    {"entity_id": "cover.kitchen_blind", "state": "open", "attributes": {"friendly_name": "Kitchen blind", "device_class": "shade"}},
    {"entity_id": "sensor.kitchen_blind_battery", "state": "37", "attributes": {"friendly_name": "Kitchen blind Battery", "device_class": "battery"}},
]
AREAS = [{"area_id": "emma_room", "name": "Emma's room", "floor_id": "upstairs"}, {"area_id": "kitchen", "name": "Kitchen", "floor_id": "ground"},
         {"area_id": "entrance", "name": "Entrance"}]
FLOORS = [{"floor_id": "upstairs", "name": "Second floor", "level": 1}, {"floor_id": "ground", "name": "Main floor", "level": 0}]
LOVELACE = {"dashboards": [{"id": "family_board", "url_path": "family-board", "title": "Family", "mode": "storage"}], "configs": {}}
DEVICES = [{"id": "dev_emma_lamp", "area_id": "emma_room"}, {"id": "dev_kitchen", "area_id": "kitchen"},
           {"id": "dev_wled", "name": "Stairs WLED"}, {"id": "dev_printer", "name": "P1S", "name_by_user": None},
           {"id": "dev_phone", "name": "Pat phone"}, {"id": "dev_kitchen_blind", "name": "Kitchen blind", "area_id": "kitchen"}]
MANIFESTS = [{"domain": "wled", "name": "WLED", "is_built_in": True, "integration_type": "device"},
             {"domain": "bambu_lab", "name": "Bambu Lab", "is_built_in": False, "integration_type": None},
             {"domain": "mobile_app", "name": "Mobile App", "is_built_in": True, "integration_type": "device"},
             {"domain": "hassio", "name": "Home Assistant Supervisor", "is_built_in": True}]
ENTRIES = [
    {"entry_id": "e1", "domain": "esphome", "title": "Kitchen plug", "state": "loaded", "source": "zeroconf"},
    {"entry_id": "e2", "domain": "frigate", "title": "Frigate", "state": "loaded", "source": "user"},
    {"entry_id": "frigate0001", "domain": "frigate", "title": "Frigate 2", "state": "not_loaded", "source": "user"},
    {"entry_id": "uptime0001", "domain": "uptime_kuma", "title": "Uptime Kuma", "state": "not_loaded", "source": "user"},
]
REGISTRY = [
    {"entity_id": "update.home_assistant_core_update", "platform": "hassio"},
    {"entity_id": "update.mosquitto_broker_update", "platform": "hassio"},
    {"entity_id": "update.kitchen_plug_firmware", "platform": "esphome"},
    {"entity_id": "update.hacs_update", "platform": "hacs"},
    {"entity_id": "update.remote_support_update", "platform": "hassio", "unique_id": "91864324_remote_support_version_latest"},
    {"entity_id": "sensor.living_temp", "config_entry_id": "e1"},
    {"entity_id": "sensor.garage_temp", "config_entry_id": "e1"},
    {"entity_id": "camera.front_door", "config_entry_id": "e2"},
    {"entity_id": "light.emma_lamp", "device_id": "dev_emma_lamp", "area_id": None},  # room from its device
    {"entity_id": "media_player.emma_speaker", "area_id": "emma_room"},
    {"entity_id": "switch.emma_pc_plug", "area_id": "emma_room"},
    {"entity_id": "light.kitchen", "device_id": "dev_kitchen"},
    {"entity_id": "switch.kitchen_config", "device_id": "dev_kitchen", "entity_category": "config"},
    {"entity_id": "lock.front_door", "area_id": "entrance"},
    {"entity_id": "lock.emma_window", "area_id": "emma_room"},
    {"entity_id": "light.stairs_wled", "platform": "wled", "device_id": "dev_wled", "translation_key": "segment"},
    {"entity_id": "select.stairs_wled_preset", "platform": "wled", "device_id": "dev_wled", "translation_key": "preset"},
    {"entity_id": "select.stairs_wled_color_palette", "platform": "wled", "device_id": "dev_wled", "translation_key": "color_palette", "entity_category": "config"},
    {"entity_id": "number.stairs_wled_speed", "platform": "wled", "device_id": "dev_wled", "translation_key": "speed", "entity_category": "config"},
    {"entity_id": "switch.stairs_wled_nightlight", "platform": "wled", "device_id": "dev_wled", "translation_key": "nightlight", "entity_category": "config"},
    {"entity_id": "sensor.stairs_wled_estimated_current", "platform": "wled", "device_id": "dev_wled", "translation_key": "estimated_current", "entity_category": "diagnostic"},
    {"entity_id": "sensor.printer_progress", "platform": "bambu_lab", "device_id": "dev_printer"},
    {"entity_id": "button.printer_pause", "platform": "bambu_lab", "device_id": "dev_printer"},
    {"entity_id": "sensor.pat_phone_battery", "platform": "mobile_app", "device_id": "dev_phone"},
    {"entity_id": "cover.kitchen_blind", "device_id": "dev_kitchen_blind"},
    {"entity_id": "sensor.kitchen_blind_battery", "device_id": "dev_kitchen_blind", "entity_category": "diagnostic"},
]
HA_CONFIG = {"external_url": None, "internal_url": None, "version": "2026.12.2"}
SUBS = []  # (websocket, subscription id) for state_changed
FLOWS = {"flow0001": {"flow_id": "flow0001", "handler": "shelly", "type": "form", "step_id": "user",
                "data_schema": [{"name": "host", "type": "string", "required": True}], "errors": {}}}

async def core(request):
    p = request.path[len("/core/api"):]
    CALLS.append(f"CORE {request.method} {p}")
    if p == "/states": return web.json_response(STATES)
    if p == "/states/update.kitchen_plug_firmware":
        st = next(x for x in STATES if x["entity_id"] == "update.kitchen_plug_firmware")
        busy = "plug" in BUSY
        return web.json_response({**st, "attributes": {**st["attributes"], "in_progress": busy, "update_percentage": 65 if busy else None}})
    if p == "/services/update/install":
        b = await request.json()
        if b["entity_id"] == "update.remote_support_update":
            CALLS.append("INSTALL update.remote_support_update"); return web.json_response([])
        if b["entity_id"] == "update.hacs_update":
            if not MARKET["accepted"]:
                return web.json_response({"message": "Open the Marketplace and read the warning first, installing and updating work once it is accepted."}, status=500)
            return web.json_response([])
        BUSY.add("plug")
        try: await asyncio.sleep(1.5)
        finally: BUSY.discard("plug")
        return web.json_response([])
    if p == "/config/config_entries/entry": return web.json_response(ENTRIES)
    if p == "/config/config_entries/flow" and request.method == "POST":
        b = await request.json(); f = {**FLOWS["flow0001"], "flow_id": "flow0002", "handler": b["handler"]}; FLOWS["flow0002"] = f
        return web.json_response(f)
    if p.startswith("/config/config_entries/entry/") and request.method == "DELETE":
        eid = p.rsplit("/", 1)[1]
        ENTRIES[:] = [e for e in ENTRIES if e["entry_id"] != eid]
        return web.json_response({"require_restart": False})
    if p.startswith("/config/config_entries/flow/"):
        fid = p.rsplit("/", 1)[1]
        if request.method == "GET": return web.json_response(FLOWS[fid])
        if request.method == "DELETE": return web.json_response({})
        b = await request.json()
        return web.json_response({"flow_id": fid, "handler": FLOWS[fid]["handler"], "type": "create_entry", "title": f"Shelly {b.get('host')}", "result": {"entry_id": "e9", "domain": "shelly", "title": "Shelly", "state": "loaded", "data": {"password": "nope"}}})
    if request.method == "POST": return web.json_response([])
    return web.json_response({}, status=404)

async def ws(request):
    """Like Core's websocket: many requests on one connection, and state_changed subscriptions."""
    w = web.WebSocketResponse(); await w.prepare(request)
    await w.send_json({"type": "auth_required"})
    await w.receive_json(); await w.send_json({"type": "auth_ok"})
    try:
        async for msg in w:
            m = json.loads(msg.data)
            CALLS.append(f"WS {m['type']}")
            res, ok = None, True
            if m["type"] == "config/entity_registry/get":
                res = next((x for x in REGISTRY if x["entity_id"] == m["entity_id"]), None); ok = bool(res)
            elif m["type"] in ("marketplace/info", "marketplace/warning/accept"):
                if m["type"].endswith("accept"): MARKET["accepted"] = True
                res = {"warning_accepted": MARKET["accepted"]}
            elif m["type"] == "config/entity_registry/list": res = REGISTRY
            elif m["type"] == "config/area_registry/list": res = AREAS
            elif m["type"] == "config/device_registry/list": res = DEVICES
            elif m["type"] == "config/floor_registry/list": res = FLOORS
            elif m["type"] == "lovelace/dashboards/list": res = LOVELACE["dashboards"]
            elif m["type"] == "lovelace/dashboards/create":
                res = {k: m[k] for k in ("url_path", "title", "icon", "show_in_sidebar", "require_admin", "mode") if k in m}
                res["id"] = m["url_path"].replace("-", "_"); LOVELACE["dashboards"].append(res)
            elif m["type"] == "lovelace/dashboards/update":
                res = next(d for d in LOVELACE["dashboards"] if d["id"] == m["dashboard_id"]); res["title"] = m.get("title", res["title"])
            elif m["type"] == "lovelace/config/save": LOVELACE["configs"][m.get("url_path")] = m["config"]
            elif m["type"] == "lovelace/config":
                res = LOVELACE["configs"].get(m.get("url_path")); ok = res is not None
            elif m["type"] == "get_states": res = STATES
            elif m["type"] == "manifest/list": res = MANIFESTS
            elif m["type"] == "get_config": res = dict(HA_CONFIG)
            elif m["type"] == "config/core/update":
                HA_CONFIG.update({k: v for k, v in m.items() if k in ("external_url", "internal_url")})
            elif m["type"] == "subscribe_events":
                if m.get("event_type") == "state_changed": SUBS.append((w, m["id"]))
            else:
                res = [{"flow_id": "flow0001", "handler": "shelly", "step_id": "user", "context": {"source": "zeroconf", "title_placeholders": {"name": "Shelly Plug S"}}},
                       {"flow_id": "flow0003", "handler": "onvif", "step_id": "user", "context": {"source": "zeroconf"}}]
            await w.send_json({"id": m["id"], "type": "result", "success": ok, "result": res, "error": None if ok else {"code": "not_found"}})
    finally:
        SUBS[:] = [x for x in SUBS if x[0] is not w]
    return w

async def set_state(request):
    """Test hook: a device changed (pushes state_changed to subscribers)."""
    b = await request.json()
    st = next((x for x in STATES if x["entity_id"] == b["entity_id"]), None)
    if st is None:
        st = {"entity_id": b["entity_id"], "attributes": {}}; STATES.append(st)
    st["state"] = b["state"]; st["attributes"] = {**st["attributes"], **b.get("attributes", {})}
    for w, sid in list(SUBS):
        await w.send_json({"id": sid, "type": "event", "event": {"event_type": "state_changed", "data": {"entity_id": st["entity_id"], "new_state": st}}})
    return web.json_response({"ok": True, "subscribers": len(SUBS)})

NB = {"groups": [{"id": "g0", "name": "All", "peers_count": 2}], "policies": [{"id": "p0", "name": "Default", "enabled": True,
      "rules": [{"name": "Default", "sources": [{"id": "g0", "name": "All"}], "destinations": [{"id": "g0", "name": "All"}], "bidirectional": True, "protocol": "all"}]}],
      "keys": [], "peers": []}

async def nb(request):
    assert request.headers.get("Authorization") == "Token testtoken", "bad NB token"
    p, m = request.path[4:], request.method
    CALLS.append(f"NB {m} {p}")
    if p == "/groups" and m == "GET": return web.json_response(NB["groups"])
    if p == "/groups" and m == "POST":
        b = await request.json(); g = {"id": "g" + str(len(NB["groups"])), "name": b["name"], "peers_count": 0, "peers": []}; NB["groups"].append(g); return web.json_response(g)
    if p.startswith("/groups/"):
        gid = p.split("/")[2]; g = next(x for x in NB["groups"] if x["id"] == gid)
        if m == "DELETE": NB["groups"].remove(g); return web.json_response({})
        b = await request.json(); g["peers"] = [{"id": i, "name": i} for i in b.get("peers", [])]; g["peers_count"] = len(g["peers"]); return web.json_response(g)
    if p == "/policies" and m == "GET": return web.json_response(NB["policies"])
    if p == "/policies" and m == "POST":
        b = await request.json(); b["id"] = "p" + str(len(NB["policies"])); NB["policies"].append(b); return web.json_response(b)
    if p.startswith("/policies/"):
        pid = p.split("/")[2]; pol = next(x for x in NB["policies"] if x["id"] == pid)
        if m == "GET": return web.json_response(pol)
        if m == "DELETE": NB["policies"].remove(pol); return web.json_response({})
        b = await request.json(); pol.update(b); return web.json_response(pol)
    if p == "/setup-keys" and m == "POST":
        b = await request.json(); k = {"id": "k" + str(len(NB["keys"])), "key": "SETUPKEY-" + str(len(NB["keys"])), **b}; NB["keys"].append(k)
        # the box "joins" right away in this fake (enrollment keys only)
        if b.get("type") == "one-off" and "phone" not in b.get("name", ""): NB["peers"] = [{"id": "peer1", "name": "ha-test-family", "dns_label": "ha-test-family.netbird.cloud", "ip": "127.0.0.1", "connected": True,
                        "last_seen": "2026-11-30T10:00:00Z", "os": "Alpine", "version": "0.83.2", "groups": [{"id": "g1", "name": "ha-boxes"}]}]
        return web.json_response(k)
    if p.startswith("/setup-keys/") and m == "DELETE": return web.json_response({})
    if p.startswith("/setup-keys/") and m == "GET":
        k = next((x for x in NB["keys"] if x["id"] == p.split("/")[2]), None)
        return web.json_response(k) if k else web.json_response({"message": "not found"}, status=404)
    if p == "/peers": return web.json_response(NB["peers"])
    if p.startswith("/peers/") and m == "DELETE":
        pid = p.split("/")[2]; NB["peers"] = [x for x in NB["peers"] if x["id"] != pid]; return web.json_response({})
    if p == "/_join" and m == "POST":  # test hook: a phone joins with a setup key
        b = await request.json(); k = next(x for x in NB["keys"] if x["key"] == b["key"]); k["used_times"] = k.get("used_times", 0) + 1
        gs = [{"id": g["id"], "name": g["name"]} for g in NB["groups"] if g["id"] in k.get("auto_groups", [])]
        peer = {"id": "phone" + str(len(NB["peers"])), "name": b.get("name", "pixel"), "ip": "127.0.0.9", "connected": True,
                "last_seen": "2026-12-03T10:00:00Z", "os": "Android 15", "groups": gs}
        NB["peers"].append(peer); return web.json_response(peer)
    return web.json_response({"message": "fake: no " + p}, status=404)

CF = {"records": []}
async def cf(request):
    assert request.headers.get("Authorization") == "Bearer cftoken", "bad CF token"
    p, m = request.path[3:], request.method
    CALLS.append(f"CF {m} {p}")
    res = lambda r: web.json_response({"success": True, "errors": [], "result": r})
    if p == "/zones": return res([{"id": "z1", "name": request.query.get("name")}] if request.query.get("name") == "example.com" else [])
    if p == "/zones/z1/dns_records" and m == "GET":
        return res([r for r in CF["records"] if r["name"] == request.query.get("name") and r["type"] == request.query.get("type", r["type"])])
    if p == "/zones/z1/dns_records" and m == "POST":
        b = await request.json(); b["id"] = "r" + str(len(CF["records"])); CF["records"].append(b); return res(b)
    if p.startswith("/zones/z1/dns_records/"):
        rid = p.split("/")[-1]; r = next(x for x in CF["records"] if x["id"] == rid)
        if m == "DELETE": CF["records"].remove(r); return res({"id": rid})
        b = await request.json(); r.update(b); return res(r)
    return web.json_response({"success": False, "errors": ["fake: no " + p]}, status=404)

async def cf_state(request): return web.json_response(CF)
async def nb_state(request): return web.json_response(NB)

async def calls(request): return web.json_response(CALLS)
async def self_state(request): return web.json_response(SELF)
async def lovelace_state(request): return web.json_response(LOVELACE)
async def core_ssl(request): CORE["ssl"] = request.query.get("on") == "1"; return web.json_response(CORE)

async def main():
    a = web.Application()
    a.router.add_get("/core/websocket", ws)
    a.router.add_route("*", "/core/api/{p:.*}", core)
    a.router.add_get("/_self", self_state); a.router.add_get("/_calls", calls); a.router.add_get("/_lovelace", lovelace_state)
    a.router.add_post("/_core_ssl", core_ssl)
    a.router.add_post("/_state", set_state)
    a.router.add_route("*", "/{p:.*}", sup)
    b = web.Application(); b.router.add_route("*", "/api/{p:.*}", nb); b.router.add_route("*", "/cf/{p:.*}", cf)
    b.router.add_get("/_cf", cf_state); b.router.add_get("/_nb", nb_state)
    for app, port in ((a, 9001), (b, 9002)):
        r = web.AppRunner(app); await r.setup(); await web.TCPSite(r, "127.0.0.1", port).start()
    await asyncio.Event().wait()

asyncio.run(main())
