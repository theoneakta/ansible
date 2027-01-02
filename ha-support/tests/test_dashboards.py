"""Family dashboards end to end: the owner's panel against the fake Core. Run like run_test.py."""
import asyncio, json, os, stat, subprocess, sys
from pathlib import Path
from aiohttp import ClientSession

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "addon/remote_support/agent"))
import dashgen  # noqa: E402
import dashboards  # noqa: E402
T = Path("/tmp/hd-test"); (T / "agent").mkdir(parents=True, exist_ok=True)
FAILS = []
def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond: FAILS.append(what)

PANEL, FAKE = "http://127.0.0.1:8099", "http://127.0.0.1:9001"

async def main():
    for f in ("dashboards.json", "household.json", "state.json"):
        (T / "agent" / f).unlink(missing_ok=True)
    (T / "agent/options.json").write_text(json.dumps({"enrollment_code": "", "household": True, "phone_access": False,
        "allow_dashboards": True, "installable_addons": [], "blocked_integrations": []}))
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
            async def req(m, path, body=None, base=PANEL, raw=False):
                async with s.request(m, base + path, json=body, headers={"X-Remote-User-Display-Name": "Pat Owner"}) as r:
                    if raw: return r.status, await r.text()
                    return r.status, (await r.json() if "json" in r.headers.get("Content-Type", "") else await r.text())
            for _ in range(100):
                try:
                    st, d = await req("GET", "/api/dashboards")
                    if st == 200 and d["inventory"]["entities"]: break
                except Exception: pass
                await asyncio.sleep(0.2)
            check(st == 200, f"owner opens the dashboards editor ({st})")
            ents = {e["entity_id"]: e for e in d["inventory"]["entities"]}
            check("switch.kitchen_config" not in ents and not any(e.startswith("update.") for e in ents), "inventory skips settings entities and updates")
            check(all("state" not in e for e in ents.values()) and "21.4" not in json.dumps(d), "inventory carries no states or readings")
            sug = d["suggestion"]
            check([f["en"] for f in sug["floors"]] == ["Main floor", "Second floor", "Entrance", "Elsewhere"],
                  f"suggestion: Home Assistant floors by level, a room without a floor, then the rest ({[f['en'] for f in sug['floors']]})")
            check([f["fr"] for f in sug["floors"]][:2] == ["Rez-de-chaussée", "2e étage"], f"suggested French floor names ({[f['fr'] for f in sug['floors']]})")
            up = next(f for f in sug["floors"] if f["en"] == "Second floor")
            check({i["entity"]: i["kind"] for i in up["items"]} == {"light.emma_lamp": "light", "media_player.emma_speaker": "media",
                  "switch.emma_pc_plug": "light", "lock.emma_window": "lock"}, f"devices placed by their room's floor, typed ({up['items']})")
            check(d["spec"] is None and d["published"] is None, "nothing saved or published yet")

            # integrations: built in and custom, WLED with its own card
            apps = {a["domain"]: a for a in d["inventory"]["integrations"]}
            check(set(apps) == {"wled", "bambu_lab"}, f"integrations listed, phones and add-ons left out ({sorted(apps)})")
            check(apps["bambu_lab"]["custom"] and not apps["wled"]["custom"], "custom (HACS) integrations are marked as such")
            wl = {x["entity_id"] for x in apps["wled"]["devices"][0]["entities"]}
            check("number.stairs_wled_speed" in wl and "sensor.stairs_wled_estimated_current" not in wl,
                  f"WLED brings its settings (speed, palette), not its diagnostics ({sorted(wl)})")
            check("21.4" not in json.dumps(apps) and "Evening" not in json.dumps(d), "integration list carries no states")
            check(sug.get("integrations") == [{"domain": "wled", "en": "Light strips", "fr": "Bandes lumineuses"}],
                  f"a box with WLED gets its page in the suggestion ({sug.get('integrations')})")
            check(d["app_defaults"]["wled"]["made_for"], "editor knows which integrations have their own card")
            ispec = {**sug, "integrations": [{"domain": "wled", "en": "Strips", "fr": "Bandes"}, {"domain": "bambu_lab", "en": "Printer"},
                                             {"domain": "nope"}, {"domain": "wled"}]}
            st, r = await req("POST", "/api/dashboards/preview", {"spec": ispec})
            pages = [p["title"] for p in r["outline"]["fr"]["pages"]] if st == 200 else []
            check(st == 200 and "Bandes" in pages and "Printer" in pages and "nope" in r["dropped"] and pages.count("Bandes") == 1,
                  f"integration pages in the preview, unknown one left out, no duplicate ({st} {pages} {r.get('dropped')})")
            full = dashboards.expand(dashboards.clean(ispec, d["inventory"])[0], d["inventory"])
            cfg = dashgen.build(full, "fr")
            check(ents.get("cover.kitchen_blind", {}).get("battery") == "sensor.kitchen_blind_battery"
                  and "sensor.kitchen_blind_battery" not in ents and "37" not in json.dumps(d),
                  "a blind knows its battery sensor (no reading), the sensor is no button of its own")
            blind = [i for f in full["floors"] for i in f["items"] if i["entity"] == "cover.kitchen_blind"]
            check(blind and blind[0].get("battery") == "sensor.kitchen_blind_battery", f"expand adds the battery to the blind ({blind})")
            allc = [c for v in cfg["views"] for sct in v.get("sections", []) for c in sct.get("cards", [])]
            bt = [c for c in allc if c.get("entity") == "sensor.kitchen_blind_battery"]
            bl = [c for c in allc if c.get("entity") == "cover.kitchen_blind" and c["type"] == "tile"]
            check(bt and all(c["name"] == "Batterie" and c["grid_options"]["columns"] == 4 for c in bt)
                  and bl and all(c["grid_options"]["columns"] == 8 for c in bl),
                  f"blinds get their battery level beside them ({len(bt)} battery tiles, {len(bl)} blind tiles)")
            home = json.dumps(cfg["views"][0], ensure_ascii=False)
            check('"/home-fr/app-wled"' in home and '"/home-fr/app-bambu-lab"' in home, "Home has a button per integration page")
            wv = next(v for v in cfg["views"] if v["path"] == "app-wled")
            cards = wv["sections"][0]["cards"]
            feats = {c["entity"]: [f["type"] for f in c.get("features", [])] for c in cards if c["type"] == "tile"}
            check(cards[0]["heading"] == "Escalier WLED" and feats.get("light.stairs_wled") == ["light-brightness", "light-color", "light-effect"],
                  f"WLED card: the strip with brightness, colour and effects ({feats.get('light.stairs_wled')})")
            check(feats.get("select.stairs_wled_preset") == ["select-options"] and feats.get("number.stairs_wled_speed") == ["numeric-input"]
                  and "switch.stairs_wled_nightlight" in feats and "sensor.stairs_wled_estimated_current" not in feats,
                  f"WLED card: preset, speed, nightlight; no diagnostics ({sorted(feats)})")
            names = {c["entity"]: c["name"] for c in cards if c["type"] == "tile"}
            check(names["select.stairs_wled_preset"] == "Préréglage" and names["number.stairs_wled_speed"] == "Vitesse", f"WLED rows in French ({names})")
            old = dashgen.build({**full, "ha_version": "2026.6.1"}, "en")
            ot = next(c for v in old["views"] if v["path"] == "app-wled" for c in v["sections"][0]["cards"] if c.get("entity") == "light.stairs_wled")
            check([f["type"] for f in ot["features"]] == ["light-brightness"], "older Home Assistant: no colour or effect rows it cannot draw")
            bv = next(v for v in cfg["views"] if v["path"] == "app-bambu-lab")
            bt = {c["entity"]: c for c in bv["sections"][0]["cards"] if c["type"] == "tile"}
            check(bt["button.printer_pause"]["tap_action"]["perform_action"] == "button.press" and bt["sensor.printer_progress"]["name"] == "Print progress",
                  f"other integrations: plain tiles, names without the device's name ({ {k: v['name'] for k, v in bt.items()} })")
            st, r = await req("POST", "/api/dashboards", {"spec": {**ispec, "floors": [{**sug["floors"][0], "id": "app-wled"}]}})
            check(st == 400, f"a floor cannot take an integration page's address ({st})")
            st, r = await req("POST", "/api/dashboards", {"spec": {**ispec, "integrations": [{"domain": "wled", "icon": "fa:x"}]}})
            check(st == 400, f"integration icon must be mdi ({st})")

            st, page = await req("GET", "/dashboards", raw=True); check(st == 200 and "dash-editor.js" in page, "owner page served in the panel")
            st, js = await req("GET", "/dash-editor.js", raw=True)
            check(st == 200 and js == (ROOT / "portal/app/static/dash-editor.js").read_text(), "panel and portal use the same editor file")
            st, ps = await req("GET", "/api/state"); check("dashboards" in ps["permissions"], "support panel lists the dashboards permission")

            bad = lambda **kw: {**sug, **kw}
            for what, spec in (("no language", bad(languages=[])), ("bad address", bad(url_path={"en": "Home", "fr": "home-fr"})),
                               ("same address twice", bad(url_path={"en": "home-x", "fr": "home-x"})),
                               ("floor id that is a page name", bad(floors=[{**sug["floors"][0], "id": "lights"}])),
                               ("icon not mdi", bad(floors=[{**sug["floors"][0], "items": [{"entity": "light.kitchen", "kind": "light", "en": "K", "icon": "fa:x"}]}])),
                               ("unknown type", bad(floors=[{**sug["floors"][0], "items": [{"entity": "light.kitchen", "kind": "rocket", "en": "K"}]}]))):
                st, r = await req("POST", "/api/dashboards", {"spec": spec}); check(st == 400, f"refused: {what} ({st} {r})")

            st, r = await req("POST", "/api/dashboards", {"spec": bad(floors=[{**sug["floors"][0], "items": [{"entity": "light.kitchen", "kind": "light", "en": "Kitchen ceiling " * 6, "fr": "   "}]}])})
            it = r["spec"]["floors"][0]["items"][0] if st == 200 else {}
            check(st == 200 and len(it.get("en", "")) <= 60 and it["en"].startswith("Kitchen ceiling") and "fr" not in it,
                  f"a too-long label is shortened at a word, a blank one left out ({st} {it})")
            spec = json.loads(json.dumps(sug))
            spec["floors"][0]["items"].append({"entity": "light.not_here", "kind": "light", "en": "Ghost"})
            spec["floors"][0]["items"][0]["fr"] = "Cuisine"
            st, r = await req("POST", "/api/dashboards", {"spec": spec})
            check(st == 200 and r["dropped"] == ["light.not_here"] and r["spec"]["floors"][0]["items"][0]["fr"] == "Cuisine", f"saved; unknown device left out ({r.get('dropped')})")
            check(stat.S_IMODE((T / "agent/dashboards.json").stat().st_mode) == 0o600, "store is private (600)")
            st, r = await req("POST", "/api/dashboards/preview", {"spec": spec})
            check(st == 200 and set(r["outline"]) == {"en", "fr"} and len(r["outline"]["fr"]["pages"]) >= 3, "preview lists the pages per language")
            async with s.get(FAKE + "/_lovelace") as x: lv = await x.json()
            check(lv["configs"] == {}, "preview publishes nothing")

            st, r = await req("POST", "/api/dashboards/publish", {"spec": spec})
            check(st == 200 and r["paths"] == ["home-en", "home-fr"], f"published both languages ({st} {r})")
            async with s.get(FAKE + "/_lovelace") as x: lv = await x.json()
            made = {x["url_path"]: x for x in lv["dashboards"]}
            check(made["home-en"]["title"] == "Home" and made["home-fr"]["title"] == "Maison" and not made["home-fr"]["require_admin"],
                  "dashboards created, in the sidebar, for everyone")
            cfg_fr = json.dumps(lv["configs"]["home-fr"], ensure_ascii=False)
            check("Cuisine" in cfg_fr and "light.not_here" not in cfg_fr and "family-board" not in lv["configs"], "French dashboard has the French labels; others untouched")
            _, cur = await req("GET", "/api/dashboards")
            check(lv["configs"]["home-en"] == {"views": dashgen.build(dashboards.expand(cur["spec"], cur["inventory"]), "en")["views"]},
                  "published config is exactly the generator's output")
            n = len(lv["dashboards"])
            spec["title"]["fr"] = "Chez nous"
            st, r = await req("POST", "/api/dashboards/publish", {"spec": spec})
            async with s.get(FAKE + "/_lovelace") as x: lv = await x.json()
            check(st == 200 and len(lv["dashboards"]) == n and next(x for x in lv["dashboards"] if x["url_path"] == "home-fr")["title"] == "Chez nous",
                  "publishing again updates, never duplicates")
            st, r = await req("POST", "/api/dashboards/publish", {"spec": {**spec, "url_path": {"en": "family-board", "fr": "home-fr"}}})
            async with s.get(FAKE + "/_lovelace") as x: lv = await x.json()
            check(st == 409 and "family-board" not in lv["configs"], f"a dashboard Remote Support did not make is never overwritten ({st})")
            check("replace it" in str(r), f"the refusal offers to replace it ({r})")

            st, d = await req("GET", "/api/dashboards")
            saved_spec = d["spec"]
            st, r = await req("POST", "/api/dashboards/publish", {"spec": {**spec, "url_path": {"en": "family-board", "fr": "home-fr"}}, "take_over": True})
            async with s.get(FAKE + "/_lovelace") as x: lv = await x.json()
            st2, d = await req("GET", "/api/dashboards")
            check(st == 200 and "family-board" in lv["configs"] and "family-board" in d["managed"],
                  f"the owner can replace it on purpose, and it is ours from then on ({st} {d.get('managed')})")
            check("replace existing dashboards" in (T / "agent/audit.log").read_text(), "owner's log says they let it replace a dashboard")
            # back to the normal addresses for the checks below
            await req("POST", "/api/dashboards/publish", {"spec": spec})

            st, d = await req("GET", "/api/dashboards")
            check(d["spec"]["title"]["fr"] == "Chez nous" and d["published"]["by"] == "Pat Owner", f"owner's last publish remembered ({d['published']})")
            st, ps = await req("GET", "/api/state")
            acts = [e["action"] for e in ps["audit"]]
            check("saved the dashboards" in acts and any(a.startswith("published the dashboards") for a in acts), f"activity log shows saves and publishes")
            async with s.get(FAKE + "/_calls") as x: calls = await x.json()
            check("CORE POST /services/persistent_notification/create" in calls, "publishing raises a Home Assistant notification")
            empty = dashgen.build({"languages": ["en"], "title": {"en": "T"}, "url_path": {"en": "t-en"}, "floors": [{"id": "a", "en": "A", "items": []}]}, "en")
            check(empty["views"], "generator copes with an empty floor and no people, weather or extras")
    finally:
        for p in procs: p.terminate()
    print("\n%d failed" % len(FAILS) if FAILS else "\nALL PASSED")
    if FAILS:
        for f in ("agent.log", "fakes.log"):
            print(f"--- {f}"); print((T / f).read_text()[-3000:])
    sys.exit(1 if FAILS else 0)

asyncio.run(main())
