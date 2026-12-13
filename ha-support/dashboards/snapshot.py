"""A read-only HTML snapshot of the family dashboards, to send around for feedback.

    python3 snapshot.py sites/<home>.json out/snapshot.html

The page looks like the Home Assistant dashboards dashgen makes, in both languages, with made-up states.
It never talks to Home Assistant. Nothing private goes in: people become "Person 1..", their names are
taken out of every label, and entity ids are never written to the page (only labels, icons and sample states).
"""
import copy
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "addon/remote_support/agent"))
import dashgen  # noqa: E402

E = html.escape


# --------------------------------------------------------------- privacy: no names, no ids
def scrub(site):
    site = copy.deepcopy(site)
    for n, p in enumerate(site.get("people") or [], 1):
        for w in {p.get("en"), p.get("fr")} - {None, ""}:
            NAME_TO_N[w.lower()] = n
        p["en"], p["fr"], p["_n"] = f"Person {n}", f"Personne {n}", n

    def fix(text, lang):
        def rep(m):
            n = next(v for k, v in NAME_TO_N.items() if m.group(0).lower().startswith(k))
            return f"Personne {n}" if lang == "fr" else f"Person {n}"
        for w in sorted(NAME_TO_N, key=len, reverse=True):
            text = re.sub(rf"\b{re.escape(w)}\w*", rep, text, flags=re.I)
        return text

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("en", "fr", "title") and isinstance(v, str):
                    o[k] = fix(v, "fr" if k == "fr" else "en")
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk({k: v for k, v in site.items() if k != "people"})
    return site


NAME_TO_N = {}


# --------------------------------------------------------------- made-up states
WORDS = {"on": ("On", "Allumé"), "off": ("Off", "Éteint"), "closed": ("Closed", "Fermé"), "open": ("Open", "Ouvert"),
         "locked": ("Locked", "Verrouillée"), "dry": ("Dry", "Sec"), "clear": ("Clear", "Rien détecté"),
         "playing": ("Playing", "Lecture"), "idle": ("Idle", "Inactif"), "heat": ("Heat", "Chauffage"),
         "run": ("Run", "Exécuter"), "ready": ("Ready", "Prêt"), "sunny": ("Sunny", "Ensoleillé")}


def sample_states(site):
    """entity -> {"on": bool, "en": text, "fr": text, extra}. Plausible, never real."""
    S = {}
    def put(e, key=None, on=False, text=None, **kw):
        en, fr = (WORDS[key] if key else (text, text))
        S[e] = {"on": on, "en": en, "fr": fr, **kw}
    temps = iter([19.5, 21.0, 21.5, 20.5, 20.0])
    nl = nm = 0
    floors = site.get("floors") or []
    for f in floors:
        for i in f["items"]:
            e, k, dom = i["entity"], i["kind"], i["entity"].split(".")[0]
            if k == "light" or (k == "appliance" and dom in ("switch", "light")):
                nl += 1
                put(e, "on" if (nl % 3 == 1 and i.get("all") != "off") else "off", on=nl % 3 == 1 and i.get("all") != "off")
            elif k == "climate":
                t = next(temps)
                put(e, text=f"{t:.1f} °C", on=True, target=21, current=t)
            elif k == "temperature":
                t = next((S[x["entity"]]["current"] for x in f["items"] if x["kind"] == "climate" and x["entity"] in S), 20.5)
                put(e, text=f"{t:.1f} °C")
            elif k == "humidity":
                put(e, text="42 %")
            elif k == "air":
                for suf, v in (("temperature", "21.3 °C"), ("humidity", "41 %"), ("carbon_dioxide", "620 ppm"), ("pm2", "4 µg/m³"),
                               ("volatile", "120 ppb"), ("formaldehyde", "0.01 mg/m³")):
                    if suf in e:
                        put(e, text=v)
                        break
                else:
                    put(e, text="OK")
            elif k == "door":
                put(e, "closed")
            elif k == "water":
                put(e, "dry")
            elif k == "motion":
                put(e, "clear")
            elif k == "lock":
                put(e, "locked", on=True)
            elif k == "garage":
                put(e, "closed")
            elif k == "blind":
                put(e, "open", on=True)
            elif k == "media":
                nm += 1
                put(e, "playing" if nm == 1 else "idle" if nm % 2 else "off", on=nm == 1)
            elif k == "appliance":
                put(e, "ready" if "status" in e else None, text=None if "status" in e else "—")
            elif k == "camera":
                put(e, "idle")
            else:
                put(e, "off")
    for i in site.get("house") or []:
        e = i["entity"]
        put(e, "run") if e.startswith("script.") else put(e, text="24 °C" if "cool" in e else "21 °C")
    for part in site.get("system") or []:
        for n, i in enumerate(part["items"]):
            e = i["entity"]
            v = ("480 Mbit/s" if "download" in e else "45 Mbit/s" if "upload" in e else "9 ms" if "ping" in e
                 else f"{95 - 7 * (n % 5)} %" if "battery" in e or "cartridge" in e else None)
            put(e, "idle") if v is None else put(e, text=v)
    for p in site.get("people") or []:
        put(p["entity"], text="Home" if p["_n"] % 2 else "Away", on=bool(p["_n"] % 2))
    if site.get("weather"):
        put(site["weather"], "sunny", temp="-3 °C")
    return S


def right_now(site, S, lang):
    """The home page's status card, filled in like Home Assistant would with the sample states."""
    s = dashgen.STRINGS[lang]
    items = [i for f in site["floors"] for i in f["items"]]
    lab = lambda o: o.get(lang) or o.get("en") or ""  # noqa: E731
    sep = " : " if lang == "fr" else ": "
    out = []
    lights = [i for i in items if i["kind"] == "light" and i.get("all", "both") != "off"]
    if lights:
        n = sum(S[i["entity"]]["on"] for i in lights)
        out.append("💡 " + (s["lights_on_0"] if n == 0 else s["lights_on_1"] if n == 1 else s["lights_on_n"].replace("{n}", str(n))))
    for i in items:
        if i["kind"] == "lock":
            out.append(f"🔒 {lab(i)}{sep}{s['locked']}")
        if i["kind"] == "garage":
            out.append(f"🚗 {lab(i)}{sep}{s['closed_f']}")
    if any(i["kind"] == "door" for i in items):
        out.append("🚪 " + s["doors_ok"])
    if any(i["kind"] == "water" for i in items):
        out.append("💧 " + s["leaks_ok"])
    temps = [(f, next(i for i in f["items"] if i["kind"] == "temperature")) for f in site["floors"]
             if any(i["kind"] == "temperature" for i in f["items"])]
    if temps:
        out.append("🌡️ " + " · ".join(f"{lab(f)} {S[i['entity']]['en']}" for f, i in temps))
    home = [lab(p) for p in site.get("people") or [] if S[p["entity"]]["on"]]
    if site.get("people"):
        out.append("🏠 " + (s["home_people"] + sep + ", ".join(home) if home else s["nobody"]))
    return out


# --------------------------------------------------------------- rendering Home Assistant cards as HTML
COLORS = {"light": "#f5a623", "switch": "#f5a623", "climate": "#ff8a3d", "cover": "#8e6bd8", "lock": "#2e9d5b",
          "media_player": "#3a8dde", "binary_sensor": "#3a8dde", "sensor": "#3a8dde", "camera": "#607d8b",
          "input_number": "#ff8a3d", "script": "#3a8dde"}
ICONS = {"light": "lightbulb", "switch": "toggle-switch-variant", "climate": "thermostat", "cover": "blinds",
         "lock": "lock", "media_player": "speaker", "camera": "cctv", "input_number": "thermometer", "script": "play",
         "person": "account", "device_tracker": "account"}
SENSOR_ICONS = {"temperature": "thermometer", "humidity": "water-percent", "door": "door-closed", "water": "water-off",
                "motion": "motion-sensor-off", "air": "air-filter", "appliance": "washing-machine", "garage": "garage",
                "blind": "blinds-open", "lock": "lock", "media": "speaker", "camera": "cctv"}


def icon(name):
    return f'<i class="mdi mdi-{E((name or "mdi:help").split(":", 1)[-1])}"></i>'


class Page:
    def __init__(self, site, S, kinds, lang, url):
        self.S, self.kinds, self.lang, self.url = S, kinds, lang, url

    def st(self, e):
        return self.S.get(e, {"on": False, "en": "—", "fr": "—"})

    def state_text(self, e):
        return self.st(e)[self.lang]

    def ent_icon(self, e, given=None):
        if given:
            return given
        dom, kind = e.split(".")[0], self.kinds.get(e)
        if dom == "cover" and kind == "garage":
            return "mdi:garage"
        if dom in ("binary_sensor", "sensor"):
            return "mdi:" + SENSOR_ICONS.get(kind, "gauge")
        if dom == "light" and not self.st(e)["on"]:
            return "mdi:lightbulb-outline"
        return "mdi:" + ICONS.get(dom, "gauge")

    def link(self, path):
        return "#" + self.lang + "-" + path.rstrip("/").rsplit("/", 1)[-1]

    def span(self, c, default):
        n = (c.get("grid_options") or {}).get("columns", default)
        return f' style="grid-column:span {n if isinstance(n, int) else 12}"'

    def card(self, c):
        t = c["type"]
        if t == "heading":
            inner = f'{icon(c.get("icon"))}<span>{E(c["heading"])}</span>'
            nav = (c.get("tap_action") or {}).get("navigation_path")
            if nav:
                return f'<a class="head" href="{self.link(nav)}"{self.span(c, 12)}>{inner}<i class="mdi mdi-chevron-right"></i></a>'
            return f'<div class="head"{self.span(c, 12)}>{inner}</div>'
        if t == "tile":
            e = c["entity"]
            on = self.st(e)["on"]
            col = COLORS.get(e.split(".")[0], "#3a8dde")
            feat = ""
            if any(f.get("type") == "cover-open-close" for f in c.get("features") or []):
                feat = '<div class="feat"><span><i class="mdi mdi-arrow-up"></i></span><span><i class="mdi mdi-stop"></i></span><span><i class="mdi mdi-arrow-down"></i></span></div>'
            return (f'<div class="tile{" on" if on else ""}" style="--c:{col};grid-column:span {(c.get("grid_options") or {}).get("columns", 6)}">'
                    f'<div class="row"><span class="bub">{icon(self.ent_icon(e, c.get("icon")))}</span>'
                    f'<span class="txt"><b>{E(c.get("name") or "")}</b><small>{E(self.state_text(e))}</small></span></div>{feat}</div>')
        if t == "thermostat":
            st = self.st(c["entity"])
            lbl = ("Chauffage" if self.lang == "fr" else "Heat") + f" · {st.get('current', 20):.1f} °C"
            return (f'<div class="card thermo"{self.span(c, 12)}><div class="dial"><small>{E(lbl)}</small>'
                    f'<b>{st.get("target", 21)}<sup>°C</sup></b><div class="pm"><span>−</span><span>+</span></div></div>'
                    f'<p>{E(c.get("name") or "")}</p></div>')
        if t == "picture-entity":
            note = "Image de caméra non montrée dans l'aperçu" if self.lang == "fr" else "Camera picture not shown in this preview"
            return (f'<div class="card cam"{self.span(c, 12)}><div class="pic"><i class="mdi mdi-cctv"></i><small>{E(note)}</small></div>'
                    f'<p>{E(c.get("name") or "")}</p></div>')
        if t == "markdown":
            lines = "".join(f"<p>{l}</p>" for l in self.now)
            return f'<div class="card md"{self.span(c, 12)}><h3>{E(c.get("title") or "")}</h3>{lines}</div>'
        if t == "entities":
            title = f'<h3>{icon(c.get("icon")) if c.get("icon") else ""}{E(c["title"])}</h3>' if c.get("title") else ""
            rows = "".join(self.row(r) for r in c["entities"])
            return f'<div class="card ents"{self.span(c, 12)}>{title}{rows}</div>'
        if t == "grid":
            title = f'<h3 class="gt">{E(c["title"])}</h3>' if c.get("title") else ""
            cards = "".join(self.card(x) for x in c["cards"])
            return f'<div class="sub"{self.span(c, 12)}>{title}<div class="cols" style="--n:{c.get("columns", 2)}">{cards}</div></div>'
        if t == "button":
            nav = (c.get("tap_action") or {}).get("navigation_path")
            inner = f'{icon(c.get("icon"))}<span>{E(c.get("name") or "")}</span>'
            return f'<a class="big" href="{self.link(nav)}">{inner}</a>' if nav else f'<div class="big">{inner}</div>'
        if t == "conditional":
            return self.card(c["card"]) if "card" in c else ""
        return ""

    def row(self, r):
        if isinstance(r, str):
            r = {"entity": r}
        t = r.get("type")
        if t == "conditional":
            return self.row(r["row"])
        if t == "buttons":
            chips = "".join(f'<span class="chip">{icon(b.get("icon"))}{E(b.get("name") or "")}</span>' for b in r["entities"])
            return f'<div class="chips">{chips}</div>'
        if t == "button" or r.get("action_name"):
            nav = (r.get("tap_action") or {}).get("navigation_path")
            right = (f'<a class="act" href="{self.link(nav)}">{E(r.get("action_name") or "›")}</a>' if nav
                     else f'<span class="act">{E(r.get("action_name") or "")}</span>')
            return f'<div class="erow">{icon(r.get("icon"))}<span class="nm">{E(r.get("name") or "")}</span>{right}</div>'
        if "entity" in r:
            e = r["entity"]
            nav = (r.get("tap_action") or {}).get("navigation_path")
            val = f'<a class="act" href="{self.link(nav)}">›</a>' if nav else f'<span class="val">{E(self.state_text(e))}</span>'
            return (f'<div class="erow">{icon(self.ent_icon(e, r.get("icon")))}<span class="nm">{E(r.get("name") or "")}</span>{val}</div>')
        if r.get("type") == "section":
            return f'<div class="sect">{E(r.get("label") or "")}</div>'
        return ""

    def view(self, v, tabs):
        secs = "".join(f'<section class="{"bg" if s.get("background") else ""}">{"".join(self.card(c) for c in s["cards"])}</section>'
                       for s in v["sections"])
        badges = ""
        for b in v.get("badges") or []:
            st = self.st(b["entity"])
            badges += f'<span class="badge">{icon("mdi:weather-sunny")}{E(st.get("temp", ""))} · {E(st[self.lang])}</span>'
        if v.get("subview"):
            back = self.link(v.get("back_path") or "home")
            top = f'<header><a class="back" href="{back}"><i class="mdi mdi-arrow-left"></i></a><h2>{E(v["title"])}</h2>{LANGSWITCH}</header>'
        else:
            tab = "".join(f'<a href="#{self.lang}-{p}" class="{"cur" if p == v["path"] else ""}" title="{E(t)}">{icon(i)}<span>{E(t)}</span></a>'
                          for p, t, i in tabs)
            top = f'<header><h2>{E(self.title)}</h2><nav>{tab}</nav>{LANGSWITCH}</header>'
        return (f'<div class="view" id="{self.lang}-{v["path"]}" hidden>{top}'
                f'<div class="badges">{badges}</div><main style="--max:{v.get("max_columns", 3)}">{secs}</main></div>')


LANGSWITCH = '<span class="lang"><a data-l="en">EN</a><a data-l="fr">FR</a></span>'


def build(site_path, out_path):
    site = scrub(json.loads(Path(site_path).read_text()))
    S = sample_states(site)
    kinds = {i["entity"]: i["kind"] for f in site["floors"] for i in f["items"]}
    views = []
    for lang in site.get("languages") or ["en"]:
        cfg = dashgen.build(site, lang)
        p = Page(site, S, kinds, lang, None)
        p.title, p.now = cfg["title"], right_now(site, S, lang)
        tabs = [(v["path"], v["title"], v.get("icon")) for v in cfg["views"] if not v.get("subview")]
        views += [p.view(v, tabs) for v in cfg["views"]]
    page = TEMPLATE.replace("{{VIEWS}}", "".join(views))
    Path(out_path).write_text(page)
    # nothing private may be written: no entity ids, no family names
    leaks = [e for e in S if e in page] + [n for n in NAME_TO_N if re.search(rf"\b{re.escape(n)}\b", page, re.I)]
    if leaks:
        raise SystemExit(f"refusing: {len(leaks)} private strings would be in the page")
    print(f"wrote {out_path} ({len(page) // 1024} KB)")


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Home dashboard preview</title>
<meta name="claude:search" content="A read-only preview of a family home dashboard in English and French, made to collect feedback. It looks like a Home Assistant dashboard: a home page with a status card and big buttons, then pages per kind of device and per floor, with light, thermostat, blind and camera tiles. States are made up and nothing can be controlled.">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/MaterialDesign-Webfont/7.4.47/css/materialdesignicons.min.css">
<style>
:root{color-scheme:light dark;--bg:light-dark(#f2f4f7,#111315);--card:light-dark(#fff,#1c1e21);--sec:light-dark(#e6eaf0,#181a1d);--ink:light-dark(#1f2328,#e6e8eb);--mut:light-dark(#69707a,#9aa1aa);--line:light-dark(#e1e5ea,#2a2d31);--acc:#03a9f4}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.4 Roboto,system-ui,-apple-system,"Segoe UI",sans-serif;overflow-x:clip}
a{color:inherit;text-decoration:none}
.note{background:#03a9f4;color:#fff;font-size:13px;text-align:center;padding:6px 12px}
header{position:sticky;top:0;z-index:2;display:flex;align-items:center;gap:12px;background:light-dark(#03a9f4,#1c1e21);color:#fff;padding:0 12px;min-height:56px}
header h2{margin:0;font-size:20px;font-weight:500;white-space:nowrap}
header nav{display:flex;overflow-x:auto;flex:1;gap:2px;scrollbar-width:none}
header nav a{display:flex;align-items:center;gap:6px;padding:16px 10px;opacity:.75;border-bottom:2px solid transparent;white-space:nowrap}
header nav a span{font-size:14px}header nav a .mdi{font-size:20px}
header nav a.cur{opacity:1;border-color:#fff}
@media(max-width:900px){header nav a span{display:none}}
.back{font-size:24px;padding:8px}
.lang{margin-inline-start:auto;display:flex;border:1px solid rgba(255,255,255,.6);border-radius:16px;overflow:hidden;flex:none}
.lang a{padding:4px 10px;font-size:13px;font-weight:600;cursor:pointer}.lang a.cur{background:#fff;color:#0288d1}
.badges{display:flex;justify-content:center;gap:8px;padding:12px 12px 0}
.badges:empty{display:none}
.badge{display:inline-flex;align-items:center;gap:6px;background:var(--card);border:1px solid var(--line);border-radius:18px;padding:4px 12px;font-size:14px}
.badge .mdi{color:#f5a623;font-size:18px}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,330px),1fr));gap:16px;padding:16px;max-width:calc(var(--max)*420px);margin:0 auto;align-items:start}
section{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:8px;align-content:start}
section.bg{background:var(--sec);border-radius:16px;padding:12px}
.head{display:flex;align-items:center;gap:8px;font-size:20px;font-weight:500;padding:4px 4px 2px}
.head .mdi{font-size:24px;color:var(--mut)}.head .mdi-chevron-right{margin-inline-start:auto}
.card,.tile,.big{background:var(--card);border:1px solid var(--line);border-radius:12px}
.card{padding:12px 16px}
.card h3{margin:0 0 8px;font-size:18px;font-weight:500;display:flex;gap:8px;align-items:center}
.card h3 .mdi{color:var(--mut)}
.md p{margin:6px 0}
.tile{padding:10px 12px;display:flex;flex-direction:column;justify-content:center;gap:8px;min-height:64px}
.tile .row{display:flex;align-items:center;gap:12px}
.bub{flex:none;width:40px;height:40px;border-radius:50%;display:grid;place-items:center;background:light-dark(#eef0f3,#2a2d31);color:var(--mut);font-size:22px}
.tile.on .bub{background:color-mix(in srgb,var(--c) 22%,transparent);color:var(--c)}
.txt{display:flex;flex-direction:column;overflow:hidden}.txt b{font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.txt small{color:var(--mut);font-size:13px}
.feat{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.feat span{background:light-dark(#eef0f3,#2a2d31);border-radius:10px;text-align:center;padding:8px;font-size:18px}
.thermo{text-align:center}.thermo p,.cam p{margin:8px 0 0;font-weight:500}
.dial{margin:4px auto;width:170px;height:170px;border-radius:50%;border:10px solid #ff8a3d;border-bottom-color:light-dark(#eef0f3,#2a2d31);display:flex;flex-direction:column;align-items:center;justify-content:center}
.dial small{color:var(--mut);font-size:13px}.dial b{font-size:44px;font-weight:400}.dial sup{font-size:16px}
.pm{display:flex;gap:16px;margin-top:4px}.pm span{width:32px;height:32px;border:1px solid var(--line);border-radius:50%;display:grid;place-items:center;font-size:18px}
.cam .pic{aspect-ratio:16/9;background:#263238;color:#90a4ae;border-radius:8px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;font-size:40px}
.cam .pic small{font-size:12px}
.erow{display:flex;align-items:center;gap:14px;min-height:44px}
.erow .mdi{font-size:22px;color:var(--mut);flex:none}
.nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.val{color:var(--mut)}
.act{color:var(--acc);font-weight:500;text-transform:uppercase;font-size:13px;padding:6px 8px}
.chips{display:flex;flex-wrap:wrap;gap:8px;padding:4px 0}
.chip{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);border-radius:18px;padding:6px 12px;font-size:14px}
.sub{display:block}.gt{margin:4px 4px 8px;font-size:18px;font-weight:500}
.cols{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:8px}
.big{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;padding:18px 8px;text-align:center;font-weight:500}
.big .mdi{font-size:44px;color:var(--acc)}
a.big:hover,a.head:hover,.erow a:hover{filter:brightness(.95)}
.foot{color:var(--mut);font-size:13px;text-align:center;padding:8px 16px 24px}
</style>
</head>
<body>
<div class="note" id="note">Preview for feedback: states are made up and nothing here controls a home.</div>
{{VIEWS}}
<p class="foot" id="foot">Tap the big buttons, the headings and the arrows to move between pages. EN / FR switches the language.</p>
<script>
{
  const NOTE = {en: "Preview for feedback: states are made up and nothing here controls a home.",
                fr: "Aperçu pour commentaires : les états sont inventés et rien ici ne contrôle une maison."};
  const FOOT = {en: "Tap the big buttons, the headings and the arrows to move between pages. EN / FR switches the language.",
                fr: "Touchez les gros boutons, les titres et les flèches pour changer de page. EN / FR change la langue."};
  const show = () => {
    let id = location.hash.slice(1);
    if (!document.getElementById(id)) id = "en-home";
    const lang = id.split("-")[0];
    document.querySelectorAll(".view").forEach((v) => v.hidden = v.id !== id);
    document.querySelectorAll(".lang a").forEach((a) => a.classList.toggle("cur", a.dataset.l === lang));
    document.documentElement.lang = lang;
    document.getElementById("note").textContent = NOTE[lang];
    document.getElementById("foot").textContent = FOOT[lang];
    window.scrollTo(0, 0);
  };
  document.addEventListener("click", (ev) => {
    const a = ev.target.closest(".lang a");
    if (!a) return;
    const cur = location.hash.slice(1) || "en-home";
    const next = a.dataset.l + "-" + cur.split("-").slice(1).join("-");
    location.hash = document.getElementById(next) ? next : a.dataset.l + "-home";
  });
  window.addEventListener("hashchange", show);
  show();
}
</script>
</body>
</html>
"""

if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "out/snapshot.html")
