#!/usr/bin/env python3
"""Remote Support portal.

Staff sign in here to enroll customers' Home Assistant boxes in NetBird and to
maintain them through each box's Remote Support add-on. This container shares a
network namespace with a NetBird client in the group `ha-support`, so it can
reach boxes (group `ha-boxes`) on the agent port, and nothing else.

Staff roles (each includes the one before):
  viewer    - sees boxes, versions, updates, integration health, jobs
  support1  - also installs updates, takes backups, checks the configuration
  support2  - also sets up integrations and add-ons, reads logs, restarts, applies repairs
  admin     - also users, customers, billing and NetBird
Customers have no logins here: they use their account at domova.ca/dashboard.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import ssl
import tempfile
import urllib.parse
import time
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout, web

DATA = Path(os.environ.get("PORTAL_DATA", "/data"))
STATIC = Path(__file__).parent / "static"
NB_API = os.environ.get("NB_API_URL", "http://netbird-server/api").rstrip("/")
NB_TOKEN = os.environ.get("NB_API_TOKEN", "")
NB_MGMT = os.environ.get("NB_MANAGEMENT_URL", "")
PROVIDER = os.environ.get("PROVIDER_NAME", "your support provider")
AGENT_PORT = int(os.environ.get("AGENT_PORT", "8765"))
GROUP_BOXES = os.environ.get("NB_GROUP_BOXES", "ha-boxes")
GROUP_SUPPORT = os.environ.get("NB_GROUP_SUPPORT", "ha-support")
POLICY_NAME = "ha-support-access"
KEY_DAYS = int(os.environ.get("ENROLL_KEY_DAYS", "7"))
# Phone access: each box gets <name>.<PHONE_DOMAIN> (Cloudflare A record -> its NetBird address) and a
# Let's Encrypt certificate for that name. The box makes the key; the portal only signs its request (certbot,
# DNS-01 on Cloudflare). Phones join with a per-customer setup key into phones-<box>, which may reach only
# box-<box> on TCP 443 (Home Assistant) and 8443 (the add-on's household app).
PHONE_DOMAIN = os.environ.get("PHONE_DOMAIN", "").strip().lower().strip(".")
PHONE_PORTS = [p.strip() for p in os.environ.get("PHONE_PORTS", "443,8443").split(",") if p.strip()]
PHONE_KEY_DAYS = int(os.environ.get("PHONE_KEY_DAYS", "7"))  # staff's reusable phone code
PORTAL_URL = os.environ.get("PORTAL_URL", "").rstrip("/")  # https://<portal name>; boxes call it for phone codes
JOIN_HOURS = 24          # an owner's one-time phone code and its join page
JOINS_PER_HOUR = 5       # per box
IOS_APP = "https://apps.apple.com/app/id6469329339"
ANDROID_APP = "https://play.google.com/store/apps/details?id=io.netbird.client"
HA_IOS_APP = "https://apps.apple.com/app/id1099568401"
HA_ANDROID_APP = "https://play.google.com/store/apps/details?id=io.homeassistant.companion.android"
PHONE_RENEW_DAYS = 30
CF_API = os.environ.get("CF_API_URL", "https://api.cloudflare.com/client/v4").rstrip("/")
CF_TOKEN = os.environ.get("CF_API_TOKEN", "")
CF_ZONE = os.environ.get("CF_ZONE_NAME", ".".join(PHONE_DOMAIN.split(".")[-2:]) if PHONE_DOMAIN else "")
ACME_EMAIL = os.environ.get("ACME_EMAIL", "")
ACME_SERVER = os.environ.get("ACME_SERVER", "")
CERT_ISSUER = os.environ.get("CERT_ISSUER", "certbot")  # tests: testca:<dir with ca.pem + ca.key>
LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$")
PHONE_LOOP_SECONDS = int(os.environ.get("PHONE_LOOP_SECONDS", "600"))  # new boxes get set up within this
PHONE_FULL_CHECK = 6 * 3600  # boxes already done: NetBird rule re-checked this often
SESSION_HOURS = 12
COOKIE = "hs_session"
JSON = "application/json"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
USER_RE = re.compile(r"^[a-zA-Z0-9._@+-]{2,80}$")
STAFF_ROLES = ("viewer", "support1", "support2", "admin")
LEVEL = {"viewer": 0, "support1": 1, "support2": 2, "admin": 2}
ROLE_NAMES = {"viewer": "Viewer", "support1": "Support L1", "support2": "Support L2", "admin": "Admin", "member": "Member"}
SUB_STATUSES = ("trial", "active", "paused", "cancelled")
INVOICE_STATUSES = ("draft", "sent", "paid", "void")
DEFAULT_SETTINGS = {
    "business_name": PROVIDER, "business_address": "", "business_email": "", "tax_number": "",
    "currency": "CAD", "invoice_prefix": "INV", "due_days": "30",
    "taxes": json.dumps([{"name": "GST", "rate": 5.0}, {"name": "QST", "rate": 9.975}]),
    "payment_instructions": "",
}


def now():
    return int(time.time())


def iso(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else None


def fail(status, msg):
    return {
        400: web.HTTPBadRequest, 401: web.HTTPUnauthorized, 403: web.HTTPForbidden, 404: web.HTTPNotFound,
        409: web.HTTPConflict, 429: web.HTTPTooManyRequests, 502: web.HTTPBadGateway,
    }[status](text=json.dumps({"error": msg}), content_type=JSON)


# --------------------------------------------------------------- database
DB = None


def db():
    global DB
    if DB is None:
        DATA.mkdir(parents=True, exist_ok=True)
        DB = sqlite3.connect(DATA / "portal.db", isolation_level=None)
        DB.row_factory = sqlite3.Row
        DB.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(
          id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL COLLATE NOCASE, pw TEXT NOT NULL,
          role TEXT NOT NULL CHECK(role IN ('viewer','support1','support2','admin','member')),
          must_change INTEGER NOT NULL DEFAULT 1, disabled INTEGER NOT NULL DEFAULT 0, created INTEGER,
          last_login INTEGER, customer_id INTEGER, full_name TEXT);
        CREATE TABLE IF NOT EXISTS sessions(
          token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          expires INTEGER NOT NULL, ip TEXT);
        CREATE TABLE IF NOT EXISTS customers(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, contact TEXT, notes TEXT,
          peer_name TEXT UNIQUE NOT NULL, agent_token TEXT NOT NULL, setup_key_id TEXT,
          code_issued INTEGER, created INTEGER);
        CREATE TABLE IF NOT EXISTS audit(
          id INTEGER PRIMARY KEY, at INTEGER, user TEXT, action TEXT, detail TEXT);
        CREATE TABLE IF NOT EXISTS failures(key TEXT, at INTEGER);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS plans(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT, price_cents INTEGER NOT NULL,
          period TEXT NOT NULL CHECK(period IN ('month','year')), active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS invoices(
          id INTEGER PRIMARY KEY, number TEXT UNIQUE, customer_id INTEGER NOT NULL, status TEXT NOT NULL,
          issued TEXT, due TEXT, paid_at TEXT, paid_note TEXT, currency TEXT NOT NULL, taxes TEXT NOT NULL,
          notes TEXT, created INTEGER, created_by TEXT);
        CREATE TABLE IF NOT EXISTS invoice_lines(
          id INTEGER PRIMARY KEY, invoice_id INTEGER NOT NULL, pos INTEGER, description TEXT NOT NULL,
          qty REAL NOT NULL, unit_cents INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS tickets(
          id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, subject TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'open', created INTEGER, updated INTEGER, created_by TEXT);
        CREATE TABLE IF NOT EXISTS phone_joins(
          token_hash TEXT PRIMARY KEY, customer_id INTEGER NOT NULL, key TEXT NOT NULL, key_id TEXT,
          name TEXT, expires INTEGER NOT NULL, created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS join_requests(
          id INTEGER PRIMARY KEY, check_code TEXT NOT NULL, secret_hash TEXT NOT NULL, name TEXT, contact TEXT,
          ha_name TEXT, ip TEXT, created INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
          customer_id INTEGER, code TEXT, decided_by TEXT, decided_at INTEGER);
        CREATE TABLE IF NOT EXISTS ticket_messages(
          id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL, at INTEGER, user TEXT, staff INTEGER, body TEXT);
        """)
        migrate(DB)
        os.chmod(DATA / "portal.db", 0o600)
    return DB


def migrate(d):
    """Bring a database from an older portal version up to date, keeping every row."""
    cols = lambda t: {r[1] for r in d.execute(f"PRAGMA table_info({t})")}  # noqa: E731
    if "customer_id" not in cols("users"):
        # 0.1: roles admin/tech only. tech did everything except admin work -> support2.
        d.executescript("""
        BEGIN;
        CREATE TABLE users_new(
          id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL COLLATE NOCASE, pw TEXT NOT NULL,
          role TEXT NOT NULL CHECK(role IN ('viewer','support1','support2','admin','member')),
          must_change INTEGER NOT NULL DEFAULT 1, disabled INTEGER NOT NULL DEFAULT 0, created INTEGER,
          last_login INTEGER, customer_id INTEGER, full_name TEXT);
        INSERT INTO users_new(id,username,pw,role,must_change,disabled,created,last_login)
          SELECT id,username,pw,CASE role WHEN 'tech' THEN 'support2' ELSE role END,must_change,disabled,created,last_login
          FROM users;
        DROP TABLE users;
        ALTER TABLE users_new RENAME TO users;
        COMMIT;""")
        print("migrated users table (tech -> support2, member logins)")
    for col, typ in (("email", "TEXT"), ("address", "TEXT"), ("plan_id", "INTEGER"), ("plan_start", "TEXT"),
                     ("renews", "TEXT"), ("sub_status", "TEXT")):
        if col not in cols("customers"):
            d.execute(f"ALTER TABLE customers ADD COLUMN {col} {typ}")
    for col, typ in (("phone_name", "TEXT"), ("phone_key_id", "TEXT"), ("phone_ip", "TEXT"),
                     ("phone_cert_name", "TEXT"), ("phone_cert_expires", "INTEGER"), ("phone_error", "TEXT")):
        if col not in cols("customers"):
            d.execute(f"ALTER TABLE customers ADD COLUMN {col} {typ}")
    if "customer_id" not in cols("audit"):
        d.execute("ALTER TABLE audit ADD COLUMN customer_id INTEGER")


def audit(user, action, detail="", customer_id=None):
    db().execute("INSERT INTO audit(at,user,action,detail,customer_id) VALUES(?,?,?,?,?)",
                 (now(), user, action, (detail or "")[:500], customer_id))


def setting(key):
    r = db().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else DEFAULT_SETTINGS.get(key, "")


def hash_pw(pw):
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def check_pw(pw, stored):
    try:
        _, s, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(s), n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(got, base64.b64decode(h))
    except ValueError:
        return False


def temp_password():
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(4))


def password_ok(pw):
    return isinstance(pw, str) and len(pw) >= 12


def first_admin():
    if db().execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        return
    pw = temp_password()
    db().execute("INSERT INTO users(username,pw,role,must_change,created) VALUES('admin',?,'admin',1,?)",
                 (hash_pw(pw), now()))
    f = DATA / "initial_admin_password"
    f.write_text(pw + "\n")
    os.chmod(f, 0o600)
    print(f"First admin 'admin' created; temporary password in {f} (deleted at first password change).")


# --------------------------------------------------------------- NetBird API
class NB:
    http: ClientSession = None
    groups = {}

    @classmethod
    async def req(cls, method, path, body=None):
        if not NB_TOKEN:
            raise fail(502, "NB_API_TOKEN is not set on the portal")
        try:
            async with cls.http.request(method, NB_API + path, json=body, timeout=ClientTimeout(total=30),
                                        headers={"Authorization": f"Token {NB_TOKEN}", "Accept": JSON}) as r:
                raw = await r.read()
                status = r.status
        except (ClientError, asyncio.TimeoutError, OSError) as e:
            raise fail(502, f"NetBird API unreachable: {e.__class__.__name__}")
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            data = raw.decode("utf-8", "replace")[:200]
        if status >= 400:
            msg = data.get("message") if isinstance(data, dict) else data
            raise fail(502, f"NetBird {method} {path}: {status} {msg}")
        return data

    @classmethod
    async def ensure(cls):
        """Groups ha-boxes / ha-support and one policy: support -> boxes, TCP agent port only."""
        changes = []
        groups = {g["name"]: g["id"] for g in await cls.req("GET", "/groups")}
        for name in (GROUP_BOXES, GROUP_SUPPORT):
            if name not in groups:
                g = await cls.req("POST", "/groups", {"name": name, "peers": []})
                groups[name] = g["id"]
                changes.append(f"created group {name}")
        cls.groups = groups
        want_rule = {"name": POLICY_NAME, "description": "support staff reach HA boxes on the agent port",
                     "enabled": True, "action": "accept", "bidirectional": False, "protocol": "tcp",
                     "ports": [str(AGENT_PORT)], "sources": [groups[GROUP_SUPPORT]],
                     "destinations": [groups[GROUP_BOXES]]}
        want = {"name": POLICY_NAME, "description": "Remote Support portal (managed by the portal)",
                "enabled": True, "rules": [want_rule]}
        policies = await cls.req("GET", "/policies")
        cur = next((p for p in policies if p["name"] == POLICY_NAME), None)
        if not cur:
            await cls.req("POST", "/policies", want)
            changes.append(f"created policy {POLICY_NAME}")
        else:
            r = (cur.get("rules") or [{}])[0]
            ids = lambda xs: sorted(x["id"] if isinstance(x, dict) else x for x in (xs or []))  # noqa: E731
            same = (cur.get("enabled") and len(cur.get("rules", [])) == 1 and r.get("protocol") == "tcp"
                    and r.get("ports") == want_rule["ports"] and not r.get("bidirectional")
                    and ids(r.get("sources")) == want_rule["sources"]
                    and ids(r.get("destinations")) == want_rule["destinations"])
            if not same:
                await cls.req("PUT", f"/policies/{cur['id']}", want)
                changes.append(f"corrected policy {POLICY_NAME}")
        return changes

    @classmethod
    async def overview(cls):
        groups = await cls.req("GET", "/groups")
        policies = await cls.req("GET", "/policies")
        g = {x["name"]: x for x in groups}

        def summary(p):
            rules = []
            for r in p.get("rules") or []:
                rules.append({"from": [s.get("name", s) if isinstance(s, dict) else s for s in r.get("sources") or []],
                              "to": [s.get("name", s) if isinstance(s, dict) else s for s in r.get("destinations") or []],
                              "protocol": r.get("protocol"), "ports": r.get("ports"),
                              "bidirectional": r.get("bidirectional")})
            return {"id": p["id"], "name": p["name"], "enabled": p.get("enabled"), "rules": rules}

        return {"groups": {n: {"exists": n in g, "peers": g.get(n, {}).get("peers_count")}
                           for n in (GROUP_BOXES, GROUP_SUPPORT)},
                "policies": [summary(p) for p in policies]}

    @classmethod
    async def set_policy_enabled(cls, pid, enabled):
        p = await cls.req("GET", f"/policies/{pid}")
        flat = lambda xs: [x["id"] if isinstance(x, dict) else x for x in (xs or [])]  # noqa: E731
        rules = []
        for r in p.get("rules") or []:
            r = dict(r)
            r["sources"], r["destinations"] = flat(r.get("sources")), flat(r.get("destinations"))
            r.pop("sourceResource", None), r.pop("destinationResource", None)
            rules.append(r)
        body = {"name": p["name"], "description": p.get("description", ""), "enabled": enabled, "rules": rules}
        await cls.req("PUT", f"/policies/{pid}", body)
        return p["name"]

    @classmethod
    async def setup_key(cls, name):
        if not cls.groups:
            await cls.ensure()
        k = await cls.req("POST", "/setup-keys", {
            "name": name, "type": "one-off", "expires_in": KEY_DAYS * 86400, "revoked": False,
            "auto_groups": [cls.groups[GROUP_BOXES]], "usage_limit": 1, "ephemeral": False})
        return k["id"], k["key"]

    @classmethod
    async def peers(cls):
        out = []
        for p in await cls.req("GET", "/peers"):
            if any(g.get("name") == GROUP_BOXES for g in p.get("groups") or []):
                out.append(p)
        return out


def match_peer(peers, name):
    for p in peers:
        label = (p.get("dns_label") or "").split(".")[0]
        if p.get("name") == name or label == name or p.get("hostname") == name:
            return p
    return None


# --------------------------------------------------------------- auth
def client_ip(request):
    # Cloudflare (when proxied) sets CF-Connecting-IP; NPM sets X-Real-IP. The portal is
    # reachable only through NPM, and the user-name lockout does not depend on this.
    return request.headers.get("CF-Connecting-IP") or request.headers.get("X-Real-IP") or request.remote


def current(request):
    tok = request.cookies.get(COOKIE)
    if not tok:
        return None
    row = db().execute("""SELECT u.* , s.expires FROM sessions s JOIN users u ON u.id=s.user_id
                          WHERE s.token=? AND s.expires>? AND u.disabled=0""",
                       (hashlib.sha256(tok.encode()).hexdigest(), now())).fetchone()
    return row


@web.middleware
async def guard(request, handler):
    path = request.path
    if not path.startswith("/api/"):
        return await handler(request)
    if request.method not in ("GET", "HEAD", "POST", "DELETE"):
        return web.json_response({"error": "method not allowed"}, status=405)
    if path.startswith("/api/box/"):  # the box itself, with its own token (no cookies, no browser)
        return await handler(request)
    if request.method != "GET" and request.headers.get("X-Requested-With") != "portal":
        return web.json_response({"error": "missing X-Requested-With"}, status=403)
    if path in ("/api/login", "/api/logout"):
        return await handler(request)
    user = current(request)
    if not user:
        return web.json_response({"error": "sign in"}, status=401)
    request["user"] = user
    if user["must_change"] and path not in ("/api/me", "/api/me/password"):
        return web.json_response({"error": "change your password first", "must_change": True}, status=403)
    if user["role"] == "member":
        return web.json_response({"error": "customers sign in at domova.ca/dashboard"}, status=403)
    return await handler(request)


def admin_only(request):
    if request["user"]["role"] != "admin":
        raise fail(403, "admins only")


async def body_of(request):
    try:
        b = await request.json() if request.body_exists else {}
    except json.JSONDecodeError:
        raise fail(400, "body must be JSON")
    if not isinstance(b, dict):
        raise fail(400, "body must be a JSON object")
    return b


def too_many(key):
    cutoff = now() - 900
    db().execute("DELETE FROM failures WHERE at<?", (cutoff,))
    return db().execute("SELECT COUNT(*) FROM failures WHERE key=?", (key,)).fetchone()[0] >= 8


async def a_login(request):
    b = await body_of(request)
    username, pw = str(b.get("username", "")).strip(), str(b.get("password", ""))
    ip = client_ip(request)
    if too_many("ip:" + ip) or too_many("user:" + username.lower()):
        raise fail(429, "too many attempts, wait 15 minutes")
    u = db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if u and u["role"] == "member":
        raise fail(403, "customers sign in at domova.ca/dashboard")
    if not u or u["disabled"] or not check_pw(pw, u["pw"]):
        db().executemany("INSERT INTO failures VALUES(?,?)", [("ip:" + ip, now()), ("user:" + username.lower(), now())])
        audit(username or "?", "sign-in failed", ip)
        await asyncio.sleep(1)
        raise fail(401, "wrong user name or password")
    tok = secrets.token_urlsafe(32)
    db().execute("DELETE FROM sessions WHERE expires<?", (now(),))
    db().execute("INSERT INTO sessions VALUES(?,?,?,?)",
                 (hashlib.sha256(tok.encode()).hexdigest(), u["id"], now() + SESSION_HOURS * 3600, ip))
    db().execute("UPDATE users SET last_login=? WHERE id=?", (now(), u["id"]))
    audit(u["username"], "signed in", ip)
    resp = web.json_response({"ok": True, "must_change": bool(u["must_change"])})
    resp.set_cookie(COOKIE, tok, max_age=SESSION_HOURS * 3600, httponly=True, secure=True, samesite="Strict", path="/")
    return resp


async def a_logout(request):
    tok = request.cookies.get(COOKIE)
    if tok:
        db().execute("DELETE FROM sessions WHERE token=?", (hashlib.sha256(tok.encode()).hexdigest(),))
    resp = web.json_response({"ok": True})
    resp.del_cookie(COOKIE, path="/")
    return resp


async def a_me(request):
    u = request["user"]
    out = {"username": u["username"], "role": u["role"], "role_name": ROLE_NAMES[u["role"]],
           "full_name": u["full_name"], "must_change": bool(u["must_change"]), "provider": setting("business_name"),
           "level": LEVEL.get(u["role"])}
    if u["role"] == "admin":
        out["nb_management"] = NB_MGMT  # boxes on another server name get a "move" button
    return web.json_response(out)


async def a_me_password(request):
    u = request["user"]
    b = await body_of(request)
    if not check_pw(str(b.get("current", "")), u["pw"]):
        raise fail(400, "current password is wrong")
    new = b.get("new")
    if not password_ok(new):
        raise fail(400, "use at least 12 characters")
    db().execute("UPDATE users SET pw=?, must_change=0 WHERE id=?", (hash_pw(new), u["id"]))
    tok = hashlib.sha256(request.cookies.get(COOKIE, "").encode()).hexdigest()
    db().execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (u["id"], tok))
    (DATA / "initial_admin_password").unlink(missing_ok=True)
    audit(u["username"], "changed own password")
    return web.json_response({"ok": True})


# --------------------------------------------------------------- users (admin)
def user_row(r):
    return {"id": r["id"], "username": r["username"], "full_name": r["full_name"], "role": r["role"],
            "role_name": ROLE_NAMES[r["role"]], "disabled": bool(r["disabled"]), "must_change": bool(r["must_change"]),
            "created": iso(r["created"]), "last_login": iso(r["last_login"]), "customer_id": r["customer_id"]}


async def a_users(request):
    admin_only(request)
    return web.json_response([user_row(r) for r in db().execute("SELECT * FROM users WHERE role<>'member' ORDER BY username")])


async def a_user_add(request):
    admin_only(request)
    b = await body_of(request)
    name, role = str(b.get("username", "")).strip(), b.get("role", "support1")
    if not USER_RE.match(name) or role not in STAFF_ROLES:
        raise fail(400, "user name: 2-80 letters, digits . _ @ + -; role " + ", ".join(STAFF_ROLES))
    pw = temp_password()
    try:
        db().execute("INSERT INTO users(username,pw,role,must_change,created,full_name) VALUES(?,?,?,1,?,?)",
                     (name, hash_pw(pw), role, now(), str(b.get("full_name", ""))[:80]))
    except sqlite3.IntegrityError:
        raise fail(409, "that user name exists")
    audit(request["user"]["username"], "added user", f"{name} ({role})")
    return web.json_response({"ok": True, "temporary_password": pw})


def other_user(request):
    uid = int(request.match_info["id"])
    if uid == request["user"]["id"]:
        raise fail(400, "use your own account page for yourself")
    u = db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        raise fail(404, "no such user")
    return u


def admins_left_without(uid):
    return db().execute("SELECT COUNT(*) FROM users WHERE role='admin' AND disabled=0 AND id<>?",
                        (uid,)).fetchone()[0]


async def a_user_edit(request):
    admin_only(request)
    u = other_user(request)
    b = await body_of(request)
    me = request["user"]["username"]
    if "role" in b:
        if u["role"] == "member" or b["role"] not in STAFF_ROLES:
            raise fail(400, "role: " + ", ".join(STAFF_ROLES) + " (members keep the member role)")
        if u["role"] == "admin" and b["role"] != "admin" and not admins_left_without(u["id"]):
            raise fail(400, "keep at least one admin")
        db().execute("UPDATE users SET role=? WHERE id=?", (b["role"], u["id"]))
        audit(me, "changed role", f"{u['username']} -> {b['role']}")
    if "disabled" in b:
        if b["disabled"] and u["role"] == "admin" and not admins_left_without(u["id"]):
            raise fail(400, "keep at least one admin")
        db().execute("UPDATE users SET disabled=? WHERE id=?", (1 if b["disabled"] else 0, u["id"]))
        if b["disabled"]:
            db().execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))
        audit(me, "disabled user" if b["disabled"] else "enabled user", u["username"])
    out = {"ok": True}
    if b.get("reset_password"):
        pw = temp_password()
        db().execute("UPDATE users SET pw=?, must_change=1 WHERE id=?", (hash_pw(pw), u["id"]))
        db().execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))
        audit(me, "reset password", u["username"])
        out["temporary_password"] = pw
    return web.json_response(out)


async def a_user_delete(request):
    admin_only(request)
    u = other_user(request)
    if u["role"] == "admin" and not admins_left_without(u["id"]):
        raise fail(400, "keep at least one admin")
    db().execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))
    db().execute("DELETE FROM users WHERE id=?", (u["id"],))
    audit(request["user"]["username"], "deleted user", u["username"])
    return web.json_response({"ok": True})


# --------------------------------------------------------------- customers / boxes
def enrollment_code(peer_name, setup_key, token):
    payload = {"m": NB_MGMT, "k": setup_key, "t": token, "n": peer_name, "p": PROVIDER}
    return "HARS1." + base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")


def customer_row(c, peer):
    return {"id": c["id"], "name": c["name"], "contact": c["contact"], "notes": c["notes"],
            "email": c["email"], "address": c["address"], "plan_id": c["plan_id"], "plan_start": c["plan_start"],
            "renews": c["renews"], "sub_status": c["sub_status"] or "active",
            "peer_name": c["peer_name"], "code_issued": iso(c["code_issued"]), "created": iso(c["created"]),
            "phone": phone_row(c),
            "box": None if not peer else {
                "peer_id": peer.get("id"), "ip": peer.get("ip"), "online": bool(peer.get("connected")),
                "last_seen": peer.get("last_seen"), "os": peer.get("os"), "netbird": peer.get("version"),
                "hostname": peer.get("hostname")}}


async def agent_hello(c, box):
    """Ask a connected box what support may always see: agent version, and whether the owner still has
    to accept an updated agreement. Short timeout; the list must not wait on a slow box."""
    if not box or not box["online"] or not c["agent_token"]:
        return
    try:
        async with NB.http.get(f"http://{box['ip']}:{AGENT_PORT}/v1/hello", timeout=ClientTimeout(total=4),
                               headers={"Authorization": f"Bearer {c['agent_token']}",
                                        **({"X-Portal-URL": PORTAL_URL} if PORTAL_URL else {})}) as r:
            if r.status == 200:
                d = await r.json(content_type=None)
                box["agent"], box["agent_state"] = d.get("agent"), d.get("state")
                box["agreement"] = d.get("agreement")
                box["remote_support"] = d.get("remote_support")  # add-on 0.8.0+: its version, waiting update
            elif r.status == 403:
                box["agent_state"] = "off"  # paused, or an add-on older than 0.1.15 waiting for agreement
    except (asyncio.TimeoutError, ClientError):
        box["agent_state"] = "unreachable"


async def a_customers(request):
    rows = list(db().execute("SELECT * FROM customers ORDER BY name COLLATE NOCASE"))
    try:
        peers, nb_error = await NB.peers(), None
    except web.HTTPException as e:
        peers, nb_error = [], json.loads(e.text)["error"]
    known = {c["peer_name"] for c in rows}
    out = [customer_row(c, match_peer(peers, c["peer_name"])) for c in rows]
    await asyncio.gather(*(agent_hello(c, o["box"]) for c, o in zip(rows, out)))
    stray = [{"name": p.get("name"), "ip": p.get("ip"), "online": p.get("connected")} for p in peers
             if not any(match_peer([p], n) for n in known)]
    return web.json_response({"customers": out, "unmatched_boxes": stray, "netbird_error": nb_error})


def slugify(s):
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return ("ha-" + s)[:40].rstrip("-")


async def new_code_for(c_id, peer_name, user):
    key_id, key = await NB.setup_key(f"{peer_name} enrollment")
    token = secrets.token_urlsafe(32)
    old = db().execute("SELECT setup_key_id FROM customers WHERE id=?", (c_id,)).fetchone()
    db().execute("UPDATE customers SET agent_token=?, setup_key_id=?, code_issued=? WHERE id=?",
                 (token, key_id, now(), c_id))
    if old and old["setup_key_id"]:
        try:
            await NB.req("DELETE", f"/setup-keys/{old['setup_key_id']}")
        except web.HTTPException:
            pass
    audit(user, "issued enrollment code", peer_name, c_id)
    return enrollment_code(peer_name, key, token)


async def a_customer_add(request):
    admin_only(request)
    b = await body_of(request)
    cid, code = await create_customer(b, request["user"]["username"])
    return web.json_response({"ok": True, "id": cid, "enrollment_code": code, "key_days": KEY_DAYS})


async def create_customer(b, user):
    """New customer + its box's NetBird key and enrollment code. Returns (id, code)."""
    name = str(b.get("name", "")).strip()[:80]
    if not name:
        raise fail(400, "name is required")
    peer = str(b.get("peer_name") or slugify(name)).strip().lower()
    if not NAME_RE.match(peer):
        raise fail(400, "box name: lower-case letters, digits and -, up to 41 characters")
    if not NB_MGMT:
        raise fail(502, "NB_MANAGEMENT_URL is not set on the portal")
    try:
        cur = db().execute("INSERT INTO customers(name,contact,notes,peer_name,agent_token,created,email,sub_status) "
                           "VALUES(?,?,?,?,?,?,?,'active')",
                           (name, str(b.get("contact", ""))[:200], str(b.get("notes", ""))[:2000], peer, "", now(),
                            str(b.get("email", "")).strip()[:120]))
    except sqlite3.IntegrityError:
        raise fail(409, f"box name {peer} is in use")
    audit(user, "added customer", f"{name} ({peer})")
    if PHONE_DOMAIN:
        pn = random_phone_name()
        db().execute("UPDATE customers SET phone_name=? WHERE id=?", (pn, cur.lastrowid))
    try:
        code = await new_code_for(cur.lastrowid, peer, user)
    except web.HTTPException:
        db().execute("DELETE FROM customers WHERE id=?", (cur.lastrowid,))
        raise
    return cur.lastrowid, code


def get_customer(request):
    c = db().execute("SELECT * FROM customers WHERE id=?", (int(request.match_info["id"]),)).fetchone()
    if not c:
        raise fail(404, "no such customer")
    return c


async def a_customer_edit(request):
    admin_only(request)
    c = get_customer(request)
    b = await body_of(request)
    plan_id = b.get("plan_id", c["plan_id"])
    plan_id = int(plan_id) if plan_id not in (None, "", 0, "0") else None
    if plan_id and not db().execute("SELECT 1 FROM plans WHERE id=?", (plan_id,)).fetchone():
        raise fail(400, "no such plan")
    status = b.get("sub_status", c["sub_status"] or "active")
    if status not in SUB_STATUSES:
        raise fail(400, "status: " + ", ".join(SUB_STATUSES))
    dates = {k: date_or_none(b.get(k, c[k])) for k in ("plan_start", "renews")}
    db().execute("UPDATE customers SET name=?, contact=?, notes=?, email=?, address=?, plan_id=?, plan_start=?, "
                 "renews=?, sub_status=? WHERE id=?",
                 (str(b.get("name", c["name"]))[:80], str(b.get("contact", c["contact"] or ""))[:200],
                  str(b.get("notes", c["notes"] or ""))[:2000], str(b.get("email", c["email"] or ""))[:120],
                  str(b.get("address", c["address"] or ""))[:500], plan_id, dates["plan_start"], dates["renews"],
                  status, c["id"]))
    audit(request["user"]["username"], "edited customer", c["name"])
    return web.json_response({"ok": True})


async def a_customer_code(request):
    admin_only(request)
    c = get_customer(request)
    code = await new_code_for(c["id"], c["peer_name"], request["user"]["username"])
    return web.json_response({"ok": True, "enrollment_code": code, "key_days": KEY_DAYS})


async def a_customer_delete(request):
    admin_only(request)
    c = get_customer(request)
    if db().execute("SELECT 1 FROM invoices WHERE customer_id=? AND status IN ('sent','paid')", (c["id"],)).fetchone():
        raise fail(409, "this customer has invoices; set the plan status to cancelled instead")
    peer = match_peer(await NB.peers(), c["peer_name"])
    if peer:
        await NB.req("DELETE", f"/peers/{peer['id']}")
    await phone_cleanup(c)
    if c["setup_key_id"]:
        try:
            await NB.req("DELETE", f"/setup-keys/{c['setup_key_id']}")
        except web.HTTPException:
            pass
    members = [r["id"] for r in db().execute("SELECT id FROM users WHERE customer_id=?", (c["id"],))]
    for uid in members:
        db().execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    db().execute("DELETE FROM users WHERE customer_id=?", (c["id"],))
    for t in ("invoice_lines WHERE invoice_id IN (SELECT id FROM invoices WHERE customer_id=?)",
              "invoices WHERE customer_id=?", "ticket_messages WHERE ticket_id IN (SELECT id FROM tickets WHERE customer_id=?)",
              "tickets WHERE customer_id=?"):
        db().execute("DELETE FROM " + t, (c["id"],))
    db().execute("DELETE FROM customers WHERE id=?", (c["id"],))
    audit(request["user"]["username"], "removed customer and box", f"{c['name']} ({c['peer_name']})")
    return web.json_response({"ok": True})


AGENT_PATH = re.compile(r"^[A-Za-z0-9_./:-]{1,240}$")
ADMIN_ONLY_AGENT = re.compile(r"^(addons/[^/]+/uninstall|integrations/remove|link/server|store/repositories/[^/]+/remove)$")  # removing is for Admins only


def agent_level(method, path):
    """Support level a call on a box needs: 0 view, 1 updates/backups, 2 setup/logs/restart/repairs."""
    if path == "household" or path.startswith("household/"):  # the family's names: not for Viewers
        return 2 if method == "DELETE" else 1
    if path == "dashboards" or path.startswith("dashboards/"):  # names, types and rooms: not for Viewers
        return 1
    if method == "GET":
        return 2 if path.startswith("logs/") else 0
    if path.startswith(("update/", "updates/refresh", "backups", "core/check", "hello/remind", "resolution/check", "resolution/issue/")):
        return 1
    return 2


def friendly(method, path):
    parts = path.split("?")[0].split("/")
    head = "/".join(parts[:2])
    if parts[0] == "flows":
        return "Cancelled a device setup" if method == "DELETE" else "Set up a device or integration"
    simple = {"update/core": "Updated Home Assistant Core", "update/os": "Updated Home Assistant OS",
              "update/supervisor": "Updated the Supervisor", "updates/refresh": "Checked for updates",
              "core/check": "Checked the configuration", "core/restart": "Restarted Home Assistant",
              "host/reboot": "Rebooted the box"}
    if head in simple:
        return simple[head]
    if head == "update/self":
        return "Started the update of Remote Support"
    if head == "update/addon" and len(parts) > 2:
        return f"Updated the add-on {parts[2]}"
    if head == "update/entity" and len(parts) > 2:
        return f"Installed the update {parts[2]}"
    if parts[0] == "backups":
        return "Took a full backup"
    if parts[0] == "resolution":
        return "Applied a repair"
    if parts[0] == "addons" and len(parts) > 2:
        verb = {"install": "Installed", "uninstall": "Removed"}.get(parts[2], "Restarted")
        return f"{verb} the add-on {parts[1]}"
    if parts[0] == "integrations":
        return "Removed unused integrations" if parts[1:2] == ["remove"] else "Reloaded an integration"
    if head == "store/repositories" and len(parts) > 2:
        return f"Removed the add-on repository {parts[2]}"
    if head == "resolution/issue":
        return "Dismissed a resolved health issue"
    if head == "resolution/check":
        return "Ran the health checks again"
    if parts[0] == "household" and len(parts) > 2:
        if method == "DELETE":
            return "Removed a household person"
        return {"secret": "Set a household person's PIN or password",
                "signout": "Signed a household person out everywhere"}.get(parts[3] if len(parts) > 3 else "",
                                                                         "Changed a household person's access")
    if head == "household/people":
        return "Added a household person"
    if path.split("?")[0] == "dashboards":
        return "Saved the family dashboards"
    if head == "dashboards/publish":
        return "Published the family dashboards"
    if head == "dashboards/preview":
        return "Previewed the family dashboards"
    if head == "hello/remind":
        return "Reminded you to accept the updated agreement"
    if head == "link/server":
        return "Moved the private link to the new server name"
    return f"{method} {path}"


async def a_agent(request):
    """Pass a call to the box's agent. The agent holds the allowlist; this only adds the token."""
    if request.method not in ("GET", "POST", "DELETE"):
        raise fail(400, "method not allowed")
    c = get_customer(request)
    path = request.match_info["path"]
    if not AGENT_PATH.match(path) or ".." in path:
        raise fail(400, "bad path")
    need = agent_level(request.method, path)
    if LEVEL.get(request["user"]["role"], -1) < need:
        raise fail(403, f"your role ({ROLE_NAMES[request['user']['role']]}) cannot do this; it needs Support L{need}")
    if path.startswith("phone/"):
        raise fail(403, "phone certificates are handled by the portal itself")
    if ADMIN_ONLY_AGENT.match(path) and request["user"]["role"] != "admin":
        raise fail(403, "only an Admin can remove apps or integrations from a box")
    peer = match_peer(await NB.peers(), c["peer_name"])
    if not peer:
        raise fail(404, "this box has not joined NetBird yet")
    if not peer.get("connected"):
        raise fail(502, "the box is offline")
    body = await request.read() if request.method != "GET" else None
    url = f"http://{peer['ip']}:{AGENT_PORT}/v1/{path}"
    try:
        async with NB.http.request(request.method, url, params=request.query, data=body,
                                   headers={"Authorization": f"Bearer {c['agent_token']}",
                                            "Content-Type": JSON,
                                            "X-Support-Staff": request["user"]["username"],
                                            "X-Portal-URL": portal_url(request)},
                                   timeout=ClientTimeout(total=200)) as r:
            data = await r.read()
            ctype = r.content_type
            status = r.status
    except (ClientError, asyncio.TimeoutError, OSError) as e:
        raise fail(502, f"could not reach the box's agent: {e.__class__.__name__}")
    if request.method != "GET":
        audit(request["user"]["username"], friendly(request.method, path),
              f"{c['name']}: {'started' if status == 202 else 'ok' if status < 300 else f'refused ({status})'}", c["id"])
    return web.Response(body=data, status=status, content_type=ctype or JSON)


# --------------------------------------------------------------- phone access
def phone_fqdn(c):
    return f"{c['phone_name']}.{PHONE_DOMAIN}" if c["phone_name"] and PHONE_DOMAIN else None


def family_fqdn(c):
    """The household app's address next to Home Assistant's: same box, same port 443, routed by name."""
    return f"{c['phone_name']}-family.{PHONE_DOMAIN}" if c["phone_name"] and PHONE_DOMAIN else None


def cert_names(c):
    return (c["phone_cert_name"] or "").split(",")


def version_at_least(v, want):
    try:
        return tuple(int(x) for x in str(v).split(".")[:3]) >= want
    except ValueError:
        return False


def phone_row(c):
    fq = phone_fqdn(c)
    return {"enabled": bool(PHONE_DOMAIN), "domain": PHONE_DOMAIN, "name": c["phone_name"],
            "url": f"https://{fq}" if fq else None, "cert_expires": iso(c["phone_cert_expires"]),
            "cert_ok": bool(c["phone_cert_expires"] and fq in cert_names(c) and c["phone_cert_expires"] > now()),
            "family_url": f"https://{family_fqdn(c)}" if fq and family_fqdn(c) in cert_names(c) else None,
            "code_issued": bool(c["phone_key_id"]), "error": c["phone_error"]}


def ids(xs):
    return sorted(x["id"] if isinstance(x, dict) else x for x in (xs or []))


async def customer_net(c, peer):
    """box-<box> (the box), phones-<box> (its owner's phones), policy phones -> box on PHONE_PORTS only."""
    box_n, ph_n = f"box-{c['peer_name']}", f"phones-{c['peer_name']}"
    groups = {g["name"]: g for g in await NB.req("GET", "/groups")}
    for n in (box_n, ph_n):
        if n not in groups:
            groups[n] = await NB.req("POST", "/groups", {"name": n, "peers": []})
    box_g = groups[box_n]
    if peer and peer["id"] not in ids(box_g.get("peers")):
        await NB.req("PUT", f"/groups/{box_g['id']}", {"name": box_n, "peers": ids(box_g.get("peers")) + [peer["id"]]})
    rule = {"name": ph_n, "description": "owner's phones reach their own box (https)", "enabled": True,
            "action": "accept", "bidirectional": False, "protocol": "tcp", "ports": PHONE_PORTS,
            "sources": [groups[ph_n]["id"]], "destinations": [box_g["id"]]}
    want = {"name": ph_n, "description": "Phone access (managed by the portal)", "enabled": True, "rules": [rule]}
    cur = next((x for x in await NB.req("GET", "/policies") if x["name"] == ph_n), None)
    if not cur:
        await NB.req("POST", "/policies", want)
    else:
        r = (cur.get("rules") or [{}])[0]
        if not (cur.get("enabled") and len(cur.get("rules") or []) == 1 and r.get("protocol") == "tcp"
                and r.get("ports") == rule["ports"] and not r.get("bidirectional")
                and ids(r.get("sources")) == rule["sources"] and ids(r.get("destinations")) == rule["destinations"]):
            await NB.req("PUT", f"/policies/{cur['id']}", want)
    return groups[ph_n]["id"]


CF_ZONE_ID = {}


async def cf(method, path, body=None):
    if not CF_TOKEN:
        raise fail(502, "CF_API_TOKEN is not set on the portal")
    try:
        async with NB.http.request(method, CF_API + path, json=body, timeout=ClientTimeout(total=30),
                                   headers={"Authorization": f"Bearer {CF_TOKEN}"}) as r:
            d = await r.json(content_type=None)
    except (ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
        raise fail(502, f"Cloudflare unreachable: {e.__class__.__name__}")
    if not isinstance(d, dict) or not d.get("success"):
        errs = d.get("errors") if isinstance(d, dict) else d
        raise fail(502, f"Cloudflare {method} {path.split('?')[0]}: {errs}")
    return d["result"]


async def cf_set_a(fqdn, ip):
    """A record fqdn -> ip, DNS only (a private address; nothing for Cloudflare to proxy)."""
    if CF_ZONE not in CF_ZONE_ID:
        zones = await cf("GET", f"/zones?name={CF_ZONE}")
        if not zones:
            raise fail(502, f"Cloudflare zone {CF_ZONE} not found for this token")
        CF_ZONE_ID[CF_ZONE] = zones[0]["id"]
    z = CF_ZONE_ID[CF_ZONE]
    rec = {"type": "A", "name": fqdn, "content": ip, "ttl": 300, "proxied": False,
           "comment": "Remote Support phone access (managed by the portal)"}
    cur = await cf("GET", f"/zones/{z}/dns_records?type=A&name={fqdn}")
    if cur and cur[0].get("content") == ip:
        return False
    if cur:
        await cf("PUT", f"/zones/{z}/dns_records/{cur[0]['id']}", rec)
    else:
        await cf("POST", f"/zones/{z}/dns_records", rec)
    return True


async def cf_delete(fqdn):
    try:
        if CF_ZONE not in CF_ZONE_ID:
            CF_ZONE_ID[CF_ZONE] = (await cf("GET", f"/zones?name={CF_ZONE}"))[0]["id"]
        z = CF_ZONE_ID[CF_ZONE]
        for r in await cf("GET", f"/zones/{z}/dns_records?type=A&name={fqdn}"):
            await cf("DELETE", f"/zones/{z}/dns_records/{r['id']}")
    except (web.HTTPException, IndexError):
        pass


async def run_cmd(*args, env=None, timeout=300):
    p = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                             env={**os.environ, **(env or {})})
    try:
        out, _ = await asyncio.wait_for(p.communicate(), timeout)
    except asyncio.TimeoutError:
        p.kill()
        return 124, "timeout"
    return p.returncode, out.decode("utf-8", "replace")


async def issue_cert(fqdn, csr_pem):
    """Sign the box's request: Let's Encrypt over DNS-01 (certbot + Cloudflare), or a test CA."""
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        t = Path(tmp)
        (t / "csr.pem").write_text(csr_pem)
        if CERT_ISSUER.startswith("testca:"):
            ca = Path(CERT_ISSUER[7:])
            rc, out = await run_cmd("openssl", "x509", "-req", "-in", str(t / "csr.pem"), "-CA", str(ca / "ca.pem"),
                                    "-CAkey", str(ca / "ca.key"), "-days", "90", "-copy_extensions", "copy",
                                    "-out", str(t / "fullchain.pem"))
        else:
            if not CF_TOKEN:
                raise fail(502, "CF_API_TOKEN is not set on the portal (Cloudflare token, DNS edit on the phone domain's zone)")
            ini = t / "cf.ini"
            ini.write_text(f"dns_cloudflare_api_token = {CF_TOKEN}\n")
            os.chmod(ini, 0o600)
            who = ["-m", ACME_EMAIL] if ACME_EMAIL else ["--register-unsafely-without-email"]
            args = ["certbot", "certonly", "--non-interactive", "--agree-tos", *who,
                    "--csr", str(t / "csr.pem"), "--dns-cloudflare", "--dns-cloudflare-credentials", str(ini),
                    "--dns-cloudflare-propagation-seconds", "30",
                    "--config-dir", str(DATA / "certbot"), "--work-dir", str(t / "work"), "--logs-dir", str(DATA / "certbot-logs"),
                    "--cert-path", str(t / "cert.pem"), "--chain-path", str(t / "chain.pem"),
                    "--fullchain-path", str(t / "fullchain.pem")]
            if ACME_SERVER:
                args += ["--server", ACME_SERVER]
            rc, out = await run_cmd(*args)
        if rc != 0 or not (t / "fullchain.pem").exists():
            raise fail(502, f"certificate for {fqdn} not issued: {out.strip()[-300:]}")
        chain = (t / "fullchain.pem").read_text()
        d = ssl._ssl._test_decode_cert(str(t / "fullchain.pem"))
        return chain, int(ssl.cert_time_to_seconds(d["notAfter"]))


async def agent_call(c, peer, method, path, body=None, timeout=60):
    try:
        async with NB.http.request(method, f"http://{peer['ip']}:{AGENT_PORT}/v1/{path}", json=body,
                                   headers={"Authorization": f"Bearer {c['agent_token']}",
                                            **({"X-Portal-URL": PORTAL_URL} if PORTAL_URL else {})},
                                   timeout=ClientTimeout(total=timeout)) as r:
            d = await r.json(content_type=None)
            status = r.status
    except (ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
        raise fail(502, f"could not reach the box's agent: {e.__class__.__name__}")
    if status >= 300:
        raise fail(502, f"the box refused ({status}): {(d or {}).get('error') if isinstance(d, dict) else d}")
    return d


PHONE_LOCKS = {}
TASKS = {}


def random_phone_name():
    """A name that says nothing about the customer: it is public (DNS, certificate logs)."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    while True:
        name = secrets.choice("abcdefghjkmnpqrstuvwxyz") + "".join(secrets.choice(alphabet) for _ in range(5))
        if not db().execute("SELECT 1 FROM customers WHERE phone_name=?", (name,)).fetchone():
            return name


PHONE_CHECKED = {}


async def phone_sync(cid, force_cert=False, user="portal", peers=None):
    """Bring one box's phone access up to date: groups and policy, DNS record, certificate.
    With peers given (the loop), a box that is fully set up and unchanged costs no API calls."""
    lock = PHONE_LOCKS.setdefault(cid, asyncio.Lock())
    async with lock:
        c = db().execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        fq = phone_fqdn(c)
        if not fq:
            return
        try:
            peer = match_peer(peers if peers is not None else await NB.peers(), c["peer_name"])
            if not peer:
                raise fail(409, "waiting for the box to join NetBird")
            settled = (phone_row(c)["cert_ok"] and c["phone_cert_expires"] - now() >= PHONE_RENEW_DAYS * 86400
                       and peer["ip"] == c["phone_ip"] and not force_cert)
            if settled and peers is not None and now() - PHONE_CHECKED.get(cid, 0) < PHONE_FULL_CHECK:
                return
            await customer_net(c, peer)
            PHONE_CHECKED[cid] = now()
            ffq = family_fqdn(c)
            if peer["ip"] != c["phone_ip"] or force_cert:
                if await cf_set_a(fq, peer["ip"]):
                    audit(user, "set the phone address", f"{fq} -> NetBird address", cid)
                if ffq in cert_names(c) and await cf_set_a(ffq, peer["ip"]):
                    audit(user, "set the phone address", f"{ffq} -> NetBird address", cid)
                db().execute("UPDATE customers SET phone_ip=? WHERE id=?", (peer["ip"], cid))
            due = (force_cert or fq not in cert_names(c) or not c["phone_cert_expires"]
                   or c["phone_cert_expires"] - now() < PHONE_RENEW_DAYS * 86400)
            if not due and ffq not in cert_names(c) and peer.get("connected"):
                # boxes from 0.4.3 on also serve the household app at <name>-family; older ones can't ask for it
                due = version_at_least((await agent_call(c, peer, "GET", "hello", timeout=15)).get("agent"), (0, 4, 3))
            if due:
                if not peer.get("connected"):
                    raise fail(502, "the box is offline; retried automatically")
                req = await agent_call(c, peer, "POST", "phone/csr", {"name": fq, "names": [ffq]})
                names = [n for n in (req.get("names") or [fq]) if n in (fq, ffq)]
                if ffq in names and await cf_set_a(ffq, peer["ip"]):
                    audit(user, "set the phone address", f"{ffq} -> NetBird address", cid)
                chain, expires = await issue_cert(fq, req["csr"])
                await agent_call(c, peer, "POST", "phone/cert", {"cert": chain})
                db().execute("UPDATE customers SET phone_cert_name=?, phone_cert_expires=? WHERE id=?",
                             (",".join(names), expires, cid))
                audit(user, "issued the phone certificate", f"{', '.join(names)} until {iso(expires)}", cid)
            db().execute("UPDATE customers SET phone_error=NULL WHERE id=?", (cid,))
        except web.HTTPException as e:
            msg = json.loads(e.text).get("error", e.text) if e.text.startswith("{") else e.text
            db().execute("UPDATE customers SET phone_error=? WHERE id=?", (str(msg)[:300], cid))
            raise


async def phone_loop():
    """Every box gets phone access by itself: a random name, then DNS + certificate as soon as the box has
    joined and its owner accepted the agreement; renewals and NetBird address changes follow."""
    await asyncio.sleep(min(60, PHONE_LOOP_SECONDS))
    last_err = {}
    while True:
        for (cid,) in db().execute("SELECT id FROM customers WHERE phone_name IS NULL").fetchall():
            name = random_phone_name()
            db().execute("UPDATE customers SET phone_name=? WHERE id=?", (name, cid))
            audit("portal", "set phone access name", f"{name}.{PHONE_DOMAIN}", cid)
        try:
            peers = await NB.peers()
        except web.HTTPException as e:
            print("phone access: NetBird:", e.text[:200])
            peers = None
        for (cid,) in db().execute("SELECT id FROM customers WHERE phone_name IS NOT NULL").fetchall() if peers is not None else []:
            try:
                await phone_sync(cid, peers=peers)
                last_err.pop(cid, None)
            except web.HTTPException as e:
                if last_err.get(cid) != e.text:  # say it once, not every round
                    print("phone access:", cid, e.text[:300])
                    last_err[cid] = e.text
            except Exception as e:  # noqa: BLE001 - one box must not stop the others
                print("phone access:", cid, e.__class__.__name__, e)
        if PORTAL_URL and peers:  # a hello tells each box where to ask for phone codes (owner's "Add a phone")
            for c in db().execute("SELECT * FROM customers").fetchall():
                p = match_peer(peers, c["peer_name"])
                if p and p.get("connected"):
                    await agent_hello(c, {"online": True, "ip": p["ip"]})
        await asyncio.sleep(PHONE_LOOP_SECONDS)


async def phone_cleanup(c):
    fq = phone_fqdn(c)
    if fq:
        await cf_delete(fq)
        await cf_delete(family_fqdn(c))
    try:
        if c["phone_key_id"]:
            await NB.req("DELETE", f"/setup-keys/{c['phone_key_id']}")
        for x in await NB.req("GET", "/policies"):
            if x["name"] == f"phones-{c['peer_name']}":
                await NB.req("DELETE", f"/policies/{x['id']}")
        for g in await NB.req("GET", "/groups"):
            if g["name"] in (f"box-{c['peer_name']}", f"phones-{c['peer_name']}"):
                await NB.req("DELETE", f"/groups/{g['id']}")
    except web.HTTPException:
        pass


async def a_phone_set(request):
    """Admin: the box's phone name (label under PHONE_DOMAIN); sets up DNS and the certificate now."""
    admin_only(request)
    c = get_customer(request)
    if not PHONE_DOMAIN:
        raise fail(409, "PHONE_DOMAIN is not set on the portal")
    b = await body_of(request)
    name = str(b.get("name", c["phone_name"] or "")).strip().lower() or random_phone_name()
    if not LABEL_RE.match(name):
        raise fail(400, "name: lower-case letters, digits and -, up to 40 characters")
    if db().execute("SELECT 1 FROM customers WHERE phone_name=? AND id<>?", (name, c["id"])).fetchone():
        raise fail(409, f"{name}.{PHONE_DOMAIN} is used by another box")
    if name.endswith("-family"):
        raise fail(400, "names ending in -family are kept for the household app's address")
    if c["phone_name"] and c["phone_name"] != name:
        await phone_cleanup(c)
        db().execute("UPDATE customers SET phone_ip=NULL WHERE id=?", (c["id"],))
    db().execute("UPDATE customers SET phone_name=? WHERE id=?", (name, c["id"]))
    audit(request["user"]["username"], "set phone access name", f"{name}.{PHONE_DOMAIN}", c["id"])
    try:
        await phone_sync(c["id"], force_cert=bool(b.get("renew")) or c["phone_name"] != name,
                         user=request["user"]["username"])
    except web.HTTPException:
        pass  # kept in phone_error, shown on the card
    c = db().execute("SELECT * FROM customers WHERE id=?", (c["id"],)).fetchone()
    return web.json_response(phone_row(c))


async def a_phone_code(request):
    """Admin: a new phone setup key for this customer (the old one stops working; joined phones stay)."""
    admin_only(request)
    c = get_customer(request)
    peer = match_peer(await NB.peers(), c["peer_name"])
    ph_gid = await customer_net(c, peer)
    k = await NB.req("POST", "/setup-keys", {
        "name": f"{c['peer_name']} phones", "type": "reusable", "expires_in": PHONE_KEY_DAYS * 86400,
        "revoked": False, "auto_groups": [ph_gid], "usage_limit": 0, "ephemeral": False})
    if c["phone_key_id"]:
        try:
            await NB.req("DELETE", f"/setup-keys/{c['phone_key_id']}")
        except web.HTTPException:
            pass
    db().execute("UPDATE customers SET phone_key_id=? WHERE id=?", (k["id"], c["id"]))
    audit(request["user"]["username"], "issued a phone code", c["peer_name"], c["id"])
    return web.json_response({"key": k["key"], "management_url": NB_MGMT, "days": PHONE_KEY_DAYS,
                              "url": f"https://{phone_fqdn(c)}" if phone_fqdn(c) else None})


# --------------------------------------------------------------- owner's phones (the box asks, no staff)
# The owner clicks "Add a phone" in Home Assistant; the box calls these with its own agent token.
# A one-time NetBird code (24 h) joins one phone to this box's phone group only.
def portal_url(request=None):
    if PORTAL_URL:
        return PORTAL_URL
    if request is not None:
        proto = request.headers.get("X-Forwarded-Proto") or ("https" if request.secure else "http")
        return f"{proto}://{request.host}"
    return ""


async def box_customer(request):
    auth = request.headers.get("Authorization", "")
    given = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
    peer = request.headers.get("X-Box", "")
    c = db().execute("SELECT * FROM customers WHERE peer_name=?", (peer,)).fetchone() if peer else None
    if not c or not given or not hmac.compare_digest(hashlib.sha256(given.encode()).digest(),
                                                     hashlib.sha256(c["agent_token"].encode()).digest()):
        await asyncio.sleep(1)
        raise fail(401, "bad box token")
    if not (PHONE_DOMAIN and c["phone_name"]):
        raise fail(409, "phone access is not set up for this box yet")
    return c


def box_phones(peers, c):
    grp = f"phones-{c['peer_name']}"
    return [p for p in peers if any(g.get("name") == grp for g in p.get("groups") or [])]


async def b_phones(request):
    c = await box_customer(request)
    db().execute("DELETE FROM phone_joins WHERE expires<?", (now(),))
    phones = box_phones(await NB.req("GET", "/peers"), c)
    pending = []
    for r in db().execute("SELECT * FROM phone_joins WHERE customer_id=? ORDER BY created DESC", (c["id"],)).fetchall():
        try:
            k = await NB.req("GET", f"/setup-keys/{r['key_id']}")
            used = bool(k.get("used_times")) or k.get("valid") is False
        except web.HTTPException:
            used = False
        if used:  # the phone joined: its join page and stored code go away
            db().execute("DELETE FROM phone_joins WHERE token_hash=?", (r["token_hash"],))
        else:
            pending.append(r)
    return web.json_response({
        "phones": [{"id": p["id"], "name": p.get("name"), "os": p.get("os"), "connected": bool(p.get("connected")),
                    "last_seen": p.get("last_seen"), "signed_in_user": bool(p.get("user_id"))} for p in phones],
        "pending": [{"name": r["name"], "expires": iso(r["expires"])} for r in pending],
        "url": f"https://{phone_fqdn(c)}"})


PHONE_NAME_RE = re.compile(r"^[\w .'’-]{1,40}$")


async def b_phone_add(request):
    c = await box_customer(request)
    b = await body_of(request)
    name = str(b.get("name") or "").strip() or "Phone"
    if not PHONE_NAME_RE.match(name):
        raise fail(400, "name: up to 40 letters, digits, spaces")
    if db().execute("SELECT COUNT(*) FROM audit WHERE customer_id=? AND action='made a one-time phone code' AND at>?",
                    (c["id"], now() - 3600)).fetchone()[0] >= JOINS_PER_HOUR:  # used codes leave phone_joins
        raise fail(429, f"at most {JOINS_PER_HOUR} phone codes per hour")
    peer = match_peer(await NB.peers(), c["peer_name"])
    ph_gid = await customer_net(c, peer)
    k = await NB.req("POST", "/setup-keys", {
        "name": f"{c['peer_name']} phone: {name}"[:60], "type": "one-off", "expires_in": JOIN_HOURS * 3600,
        "revoked": False, "auto_groups": [ph_gid], "usage_limit": 1, "ephemeral": False})
    token = secrets.token_urlsafe(24)
    exp = now() + JOIN_HOURS * 3600
    db().execute("INSERT INTO phone_joins(token_hash,customer_id,key,key_id,name,expires,created) VALUES(?,?,?,?,?,?,?)",
                 (hashlib.sha256(token.encode()).hexdigest(), c["id"], k["key"], k.get("id"), name, exp, now()))
    audit("owner (box)", "made a one-time phone code", f"{c['peer_name']}: {name}", c["id"])
    return web.json_response({"join_url": f"{portal_url(request)}/join/{token}", "key": k["key"], "management_url": NB_MGMT,
                              "expires": iso(exp), "hours": JOIN_HOURS, "url": f"https://{phone_fqdn(c)}"})


async def b_phone_remove(request):
    c = await box_customer(request)
    pid = request.match_info["pid"]
    p = next((x for x in box_phones(await NB.req("GET", "/peers"), c) if x["id"] == pid), None)
    if not p:
        raise fail(404, "no such phone on this box")
    await NB.req("DELETE", f"/peers/{pid}")
    audit("owner (box)", "removed a phone", f"{c['peer_name']}: {p.get('name')}", c["id"])
    return web.json_response({"ok": True, "removed": p.get("name")})


# --------------------------------------------------------------- boxes asking to join
# A new box asks on its own (the owner accepted the agreement in the add-on first) and shows a short check code.
# Staff approve it here: that makes the customer and its enrollment code, and only the box that asked (it holds
# the secret behind secret_hash) can collect the code. Requests expire after a day; at most 5 an hour per address.
JOIN_TTL = 24 * 3600
JOIN_CODE_KEEP = 3600          # an approved code stays collectable this long, then it is wiped
JOIN_ALPHABET = "ACDEFGHJKMNPQRTUVWXY34679"


def join_purge():
    db().execute("DELETE FROM join_requests WHERE status IN ('pending','declined','cancelled') AND created<?",
                 (now() - JOIN_TTL,))
    db().execute("UPDATE join_requests SET code=NULL WHERE code IS NOT NULL AND decided_at<?",
                 (now() - JOIN_CODE_KEEP,))


def join_secret_ok(r, secret):
    return bool(secret) and hmac.compare_digest(hashlib.sha256(secret.encode()).hexdigest(), r["secret_hash"])


async def b_join(request):
    b = await body_of(request)
    ip = client_ip(request)
    join_purge()
    sh = str(b.get("secret_hash", ""))
    if not re.fullmatch(r"[0-9a-f]{64}", sh):
        raise fail(400, "secret_hash: sha256 hex")
    if db().execute("SELECT COUNT(*) FROM join_requests WHERE ip=? AND created>?", (ip, now() - 3600)).fetchone()[0] >= 5:
        raise fail(429, "too many requests from this address, try again in an hour")
    if db().execute("SELECT COUNT(*) FROM join_requests WHERE status='pending'").fetchone()[0] >= 50:
        raise fail(429, "too many boxes waiting, try again later")
    name = str(b.get("name", "")).strip()[:80]
    if not name:
        raise fail(400, "your name is required")
    code = "".join(secrets.choice(JOIN_ALPHABET) for _ in range(6))
    code = f"{code[:3]}-{code[3:]}"
    cur = db().execute("INSERT INTO join_requests(check_code,secret_hash,name,contact,ha_name,ip,created) "
                       "VALUES(?,?,?,?,?,?,?)", (code, sh, name, str(b.get("contact", "")).strip()[:120],
                                                 str(b.get("ha_name", "")).strip()[:80], ip, now()))
    audit("box", "asked to join", f"{name} ({code})")
    return web.json_response({"id": cur.lastrowid, "check_code": code, "expires": iso(now() + JOIN_TTL)})


async def b_join_poll(request):
    b = await body_of(request)
    join_purge()
    r = db().execute("SELECT * FROM join_requests WHERE id=?", (int(request.match_info["id"]),)).fetchone()
    if not r or not join_secret_ok(r, str(b.get("secret", ""))):
        await asyncio.sleep(1)
        raise fail(404, "no such request (it may have expired)")
    if b.get("cancel") and r["status"] == "pending":
        db().execute("UPDATE join_requests SET status='cancelled' WHERE id=?", (r["id"],))
        audit("box", "cancelled its request to join", f"{r['name']} ({r['check_code']})")
        return web.json_response({"status": "cancelled"})
    if r["status"] == "approved":
        if not r["code"]:
            return web.json_response({"status": "expired"})
        return web.json_response({"status": "approved", "enrollment_code": r["code"]})
    return web.json_response({"status": r["status"], "check_code": r["check_code"],
                              "expires": iso(r["created"] + JOIN_TTL)})


async def a_join_requests(request):
    join_purge()
    rows = db().execute("SELECT * FROM join_requests WHERE status='pending' ORDER BY created").fetchall()
    return web.json_response({"requests": [
        {"id": r["id"], "check_code": r["check_code"], "name": r["name"], "contact": r["contact"],
         "ha_name": r["ha_name"], "ip": r["ip"], "created": iso(r["created"]),
         "peer_name": slugify(r["name"])} for r in rows]})


def pending_join(request):
    r = db().execute("SELECT * FROM join_requests WHERE id=? AND status='pending'",
                     (int(request.match_info["id"]),)).fetchone()
    if not r:
        raise fail(404, "no such request (it may have expired or been handled)")
    return r


async def a_join_approve(request):
    admin_only(request)
    r = pending_join(request)
    b = await body_of(request)
    if str(b.get("check_code", "")).strip().upper() != r["check_code"]:
        raise fail(400, "the check code does not match")
    user = request["user"]["username"]
    cid, code = await create_customer({"name": b.get("name") or r["name"], "peer_name": b.get("peer_name"),
                                       "email": b.get("email", ""), "contact": b.get("contact") or r["contact"],
                                       "notes": b.get("notes", "")}, user)
    db().execute("UPDATE join_requests SET status='approved', customer_id=?, code=?, decided_by=?, decided_at=? "
                 "WHERE id=?", (cid, code, user, now(), r["id"]))
    audit(user, "approved a box asking to join", f"{r['name']} ({r['check_code']})", cid)
    return web.json_response({"ok": True, "id": cid})


async def a_join_decline(request):
    admin_only(request)
    r = pending_join(request)
    db().execute("UPDATE join_requests SET status='declined', decided_by=?, decided_at=? WHERE id=?",
                 (request["user"]["username"], now(), r["id"]))
    audit(request["user"]["username"], "declined a box asking to join", f"{r['name']} ({r['check_code']})")
    return web.json_response({"ok": True})


def esc(t):
    return (str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;"))


async def join_page(request):
    """Opened on the phone (QR code from the owner's panel): install NetBird, server, code, then the address."""
    row = db().execute("SELECT * FROM phone_joins WHERE token_hash=? AND expires>?",
                       (hashlib.sha256(request.match_info["token"].encode()).hexdigest(), now())).fetchone()
    hdr = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"}
    if not row:
        body = f"""<h1>This link has expired</h1><p>These links work for {JOIN_HOURS} hours. In Home Assistant, open
          <strong>Remote Support</strong> and click <strong>Add a device</strong> again.</p>"""
        return web.Response(text=JOIN_HTML.replace("{{BODY}}", body), content_type="text/html", status=404, headers=hdr)
    c = db().execute("SELECT * FROM customers WHERE id=?", (row["customer_id"],)).fetchone()
    url = f"https://{phone_fqdn(c)}"
    # Both Home Assistant apps open this on their "connect to this server" screen with the address filled in.
    home_url = f"https://{family_fqdn(c)}" if family_fqdn(c) in cert_names(c) else f"{url}:8443"
    ha_invite = "homeassistant://invite#url=" + urllib.parse.quote(url, safe="")
    step = lambda n, t, more="": f'<li><span class="n">{n}</span><div><strong>{t}</strong>{more}</div></li>'  # noqa: E731
    copy = lambda v, label: f'<div class="copy"><code>{esc(v)}</code><button type="button" data-copy="{esc(v)}">{label}</button></div>'  # noqa: E731
    kind = request.query.get("os") or join_kind(request.headers.get("User-Agent", ""))
    kind = kind if kind in ("phone", "windows", "mac") else "phone"
    tabs = " · ".join(f'<strong>{t}</strong>' if k == kind else f'<a href="?os={k}">{t}</a>'
                      for k, t in (("phone", "Phone or tablet"), ("windows", "Windows"), ("mac", "Mac")))
    expires = f'<p class="note">The code works once, until {esc(iso(row["expires"]))}.</p>'
    household = step("·", "The household app (family members)", f'<p>Family members without a Home Assistant login use the household app instead:</p><div class="stores"><a class="btn" href="{esc(home_url)}">Household app</a></div><p class="note">NetBird must be on to reach your home away from home.</p>')
    manual = ('<details><summary class="note">This computer already uses NetBird for another network</summary><p class="note">The command would move it to your provider. '
              'Instead, open NetBird\'s menu, add a new profile, and use this server and code:</p>' + copy(NB_MGMT, "Copy server") + copy(row["key"], "Copy code") + '</details>')
    shell_ok = re.fullmatch(r"[A-Za-z0-9-]{8,80}", row["key"] or "") and re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?/?", NB_MGMT or "")
    if kind == "phone":
        steps = [
            ("Install the NetBird app", f'<div class="stores"><a class="btn" href="{IOS_APP}">App Store</a><a class="btn" href="{ANDROID_APP}">Google Play</a></div>'),
            ("Point it at your provider's server", '<p>Open NetBird. iPhone: tap the menu, then <em>Change server</em>. Android: <em>Change server</em> on the first screen. Paste:</p>' + copy(NB_MGMT, "Copy server")),
            ("Paste your one-time code", '<p>Choose <em>Use setup key</em> (not sign-in) and paste:</p>' + copy(row["key"], "Copy code") + expires),
            ("Turn NetBird on", '<p>Tap <em>Connect</em> and allow the VPN when the phone asks. On Android, also turn on <em>Always-on VPN</em> for NetBird (Settings, Network, VPN) and set its battery use to <em>Unrestricted</em>, so it stays connected.</p>'),
            ("Open Home Assistant", f'<p>Install the Home Assistant app, then tap <em>Open in the app</em>: it is already set up with your address, you only sign in.</p><div class="stores"><a class="btn" href="{HA_IOS_APP}">App Store</a><a class="btn" href="{HA_ANDROID_APP}">Google Play</a></div><div class="stores"><a class="btn primary" href="{esc(ha_invite)}">Open in the app</a><a class="btn" href="{esc(url)}">Open in the browser</a></div>'),
        ]
    elif kind == "windows":
        cmd = ("$ProgressPreference='SilentlyContinue'; $a=if($env:PROCESSOR_ARCHITECTURE -eq 'ARM64'){'arm64'}else{'x64'}; "
               "$f=\"$env:TEMP\\netbird-installer.exe\"; Invoke-WebRequest \"https://pkgs.netbird.io/windows/$a\" -OutFile $f; "
               "Start-Process $f -ArgumentList '/S' -Wait; Start-Sleep 5; "
               f"& \"$env:ProgramFiles\\NetBird\\netbird.exe\" up --management-url {NB_MGMT} --setup-key {row['key']}")
        steps = [
            ("Open PowerShell as administrator", '<p>Right-click the Start button, then <em>Terminal (Admin)</em> or <em>Windows PowerShell (Admin)</em>, and allow it.</p>'),
            ("Paste this command and press Enter", ('<p>It installs NetBird from netbird.io and connects it to your provider with your one-time code.</p>' + copy(cmd, "Copy command") + expires + manual)
             if shell_ok else '<p>Install NetBird from <a href="https://pkgs.netbird.io/windows/x64">netbird.io</a>, then in its menu set this server and code:</p>' + copy(NB_MGMT, "Copy server") + copy(row["key"], "Copy code") + expires),
            ("Check it is connected", '<p>The NetBird icon near the clock turns on. It starts with Windows and stays connected.</p>'),
            ("Open Home Assistant", f'<p>Open it in your browser and sign in. In Edge or Chrome, use <em>Install as app</em> in the menu to get a desktop icon.</p><div class="stores"><a class="btn primary" href="{esc(url)}">Open Home Assistant</a></div>'),
        ]
    else:
        cmd = ("curl -fsSLo /tmp/netbird.pkg https://pkgs.netbird.io/macos/universal && sudo installer -pkg /tmp/netbird.pkg -target / && sleep 5 && "
               f"sudo netbird up --management-url {NB_MGMT} --setup-key {row['key']}")
        steps = [
            ("Open Terminal", '<p>Press <em>Command + Space</em>, type <em>Terminal</em> and press Return.</p>'),
            ("Paste this command and press Return", ('<p>It installs NetBird from netbird.io and connects it to your provider with your one-time code. Type your Mac password when asked (nothing shows while you type).</p>' + copy(cmd, "Copy command") + expires + manual)
             if shell_ok else '<p>Install NetBird from <a href="https://pkgs.netbird.io/macos/universal">netbird.io</a>, then in its menu set this server and code:</p>' + copy(NB_MGMT, "Copy server") + copy(row["key"], "Copy code") + expires),
            ("Check it is connected", '<p>Open NetBird from Applications; its icon in the menu bar shows <em>Connected</em>. If macOS asks to allow a system extension or VPN, allow it.</p>'),
            ("Open Home Assistant", f'<p>Install the Home Assistant app for Mac, then click <em>Open in the app</em>: it is already set up with your address, you only sign in.</p><div class="stores"><a class="btn" href="{HA_IOS_APP}">Mac App Store</a></div><div class="stores"><a class="btn primary" href="{esc(ha_invite)}">Open in the app</a><a class="btn" href="{esc(url)}">Open in the browser</a></div>'),
        ]
    what = {"phone": "this phone", "windows": "this computer", "mac": "this Mac"}[kind]
    body = f"""<h1>Add {esc(row['name'])}</h1>
      <p class="sub">Five minutes, once. Afterwards {what} opens your home from anywhere.</p>
      <p class="note os">Steps for: {tabs}</p>
      <ol>{"".join(step(i, t, m) for i, (t, m) in enumerate(steps, 1))}{household}</ol>"""
    return web.Response(text=JOIN_HTML.replace("{{BODY}}", body), content_type="text/html", headers=hdr)


def join_kind(ua):
    """Which steps the join page shows first; iPads that claim to be Macs are switched back by join.js."""
    if "Windows" in ua and "Phone" not in ua:
        return "windows"
    if "Macintosh" in ua:
        return "mac"
    return "phone"


JOIN_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Add a device</title><link rel="stylesheet" href="/static/join.css"></head>
<body><main>{{BODY}}</main><script src="/static/join.js"></script></body></html>"""


# --------------------------------------------------------------- NetBird page + audit
async def a_netbird(request):
    admin_only(request)
    info = await NB.overview()
    info.update(management_url=NB_MGMT, agent_port=AGENT_PORT, policy_name=POLICY_NAME)
    return web.json_response(info)


async def a_netbird_apply(request):
    admin_only(request)
    changes = await NB.ensure()
    audit(request["user"]["username"], "applied NetBird config", "; ".join(changes) or "no change")
    return web.json_response({"ok": True, "changes": changes})


async def a_netbird_policy(request):
    admin_only(request)
    b = await body_of(request)
    name = await NB.set_policy_enabled(request.match_info["id"], bool(b.get("enabled")))
    audit(request["user"]["username"], "enabled policy" if b.get("enabled") else "disabled policy", name)
    return web.json_response({"ok": True})


async def a_audit(request):
    if request["user"]["role"] == "viewer":
        raise fail(403, "not for viewers")
    rows = db().execute("SELECT * FROM audit ORDER BY id DESC LIMIT 500")
    return web.json_response([{"at": iso(r["at"]), "user": r["user"], "action": r["action"], "detail": r["detail"]}
                              for r in rows])


# --------------------------------------------------------------- dates, money
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def today():
    return time.strftime("%Y-%m-%d")


def date_or_none(v):
    if v in (None, ""):
        return None
    v = str(v)[:10]
    if not DATE_RE.match(v):
        raise fail(400, "dates are YYYY-MM-DD")
    try:
        time.strptime(v, "%Y-%m-%d")
    except ValueError:
        raise fail(400, f"not a date: {v}")
    return v


def add_period(d, period):
    y, m, day = map(int, d.split("-"))
    if period == "year":
        y += 1
    else:
        m += 1
        if m > 12:
            y, m = y + 1, 1
    last = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return f"{y:04d}-{m:02d}-{min(day, last):02d}"


def add_days(d, n):
    return time.strftime("%Y-%m-%d", time.localtime(time.mktime(time.strptime(d, "%Y-%m-%d")) + n * 86400 + 3600))


def cents(v):
    try:
        return int(round(float(str(v).replace(",", ".").replace("$", "").strip()) * 100))
    except ValueError:
        raise fail(400, f"not an amount: {v}")


def taxes_setting():
    try:
        t = json.loads(setting("taxes") or "[]")
        return [{"name": str(x["name"])[:20], "rate": float(x["rate"])} for x in t]
    except (ValueError, KeyError, TypeError):
        return []


# --------------------------------------------------------------- settings + plans (admin)
async def a_settings(request):
    admin_only(request)
    if request.method == "POST":
        b = await body_of(request)
        for k in DEFAULT_SETTINGS:
            if k not in b:
                continue
            v = b[k]
            if k == "taxes":
                try:
                    v = json.dumps([{"name": str(x["name"])[:20], "rate": float(x["rate"])} for x in v if str(x.get("name", "")).strip()])
                except (TypeError, KeyError, ValueError):
                    raise fail(400, "taxes: a list of {name, rate}")
            elif k == "due_days":
                v = str(max(0, min(365, int(v or 0))))
            elif k == "invoice_prefix":
                v = re.sub(r"[^A-Za-z0-9-]", "", str(v))[:10] or "INV"
            else:
                v = str(v)[:1000]
            db().execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (k, v))
        audit(request["user"]["username"], "changed billing settings")
    out = {k: setting(k) for k in DEFAULT_SETTINGS}
    out["taxes"] = taxes_setting()
    return web.json_response(out)


def plan_row(r):
    return {"id": r["id"], "name": r["name"], "description": r["description"], "price_cents": r["price_cents"],
            "period": r["period"], "active": bool(r["active"])}


async def a_plans(request):
    if request.method == "POST":
        admin_only(request)
        b = await body_of(request)
        name = str(b.get("name", "")).strip()[:80]
        if not name or b.get("period") not in ("month", "year"):
            raise fail(400, "name and period (month or year) are required")
        db().execute("INSERT INTO plans(name,description,price_cents,period,active) VALUES(?,?,?,?,1)",
                     (name, str(b.get("description", ""))[:500], cents(b.get("price", 0)), b["period"]))
        audit(request["user"]["username"], "added plan", name)
    return web.json_response([plan_row(r) for r in db().execute("SELECT * FROM plans ORDER BY active DESC, name")])


async def a_plan_edit(request):
    admin_only(request)
    pid = int(request.match_info["id"])
    p = db().execute("SELECT * FROM plans WHERE id=?", (pid,)).fetchone()
    if not p:
        raise fail(404, "no such plan")
    b = await body_of(request)
    period = b.get("period", p["period"])
    if period not in ("month", "year"):
        raise fail(400, "period: month or year")
    db().execute("UPDATE plans SET name=?, description=?, price_cents=?, period=?, active=? WHERE id=?",
                 (str(b.get("name", p["name"]))[:80], str(b.get("description", p["description"] or ""))[:500],
                  cents(b["price"]) if "price" in b else p["price_cents"], period,
                  1 if b.get("active", bool(p["active"])) else 0, pid))
    audit(request["user"]["username"], "edited plan", p["name"])
    return web.json_response({"ok": True})


# --------------------------------------------------------------- invoices
def invoice_out(inv, with_lines=True):
    taxes = json.loads(inv["taxes"] or "[]")
    lines = [dict(r) for r in db().execute(
        "SELECT description, qty, unit_cents FROM invoice_lines WHERE invoice_id=? ORDER BY pos, id", (inv["id"],))]
    for ln in lines:
        ln["amount_cents"] = int(round(ln["qty"] * ln["unit_cents"]))
    sub = sum(ln["amount_cents"] for ln in lines)
    tax = [{"name": t["name"], "rate": t["rate"], "cents": int(round(sub * t["rate"] / 100))} for t in taxes]
    total = sub + sum(t["cents"] for t in tax)
    c = db().execute("SELECT name, email, address FROM customers WHERE id=?", (inv["customer_id"],)).fetchone()
    status = inv["status"]
    overdue = status == "sent" and inv["due"] and inv["due"] < today()
    out = {"id": inv["id"], "number": inv["number"], "customer_id": inv["customer_id"],
           "customer": dict(c) if c else {}, "status": status, "overdue": bool(overdue), "issued": inv["issued"],
           "due": inv["due"], "paid_at": inv["paid_at"], "currency": inv["currency"], "notes": inv["notes"],
           "subtotal_cents": sub, "taxes": tax, "total_cents": total}
    if with_lines:
        out["lines"] = lines
        out["from"] = {k: setting(k) for k in ("business_name", "business_address", "business_email", "tax_number",
                                                "payment_instructions")}
    else:
        out["paid_note"] = inv["paid_note"]
    return out


def read_lines(b):
    lines = b.get("lines")
    if not isinstance(lines, list) or not lines:
        raise fail(400, "add at least one line")
    out = []
    for ln in lines[:50]:
        desc = str(ln.get("description", "")).strip()[:300]
        if not desc:
            raise fail(400, "every line needs a description")
        try:
            qty = float(ln.get("qty", 1))
        except (TypeError, ValueError):
            raise fail(400, "quantity must be a number")
        unit = ln["unit_cents"] if "unit_cents" in ln else cents(ln.get("unit", 0))
        out.append((desc, qty, int(unit)))
    return out


def save_lines(inv_id, lines):
    db().execute("DELETE FROM invoice_lines WHERE invoice_id=?", (inv_id,))
    db().executemany("INSERT INTO invoice_lines(invoice_id,pos,description,qty,unit_cents) VALUES(?,?,?,?,?)",
                     [(inv_id, i, d, q, u) for i, (d, q, u) in enumerate(lines)])


def new_draft(customer_id, lines, notes, user):
    cur = db().execute("INSERT INTO invoices(customer_id,status,currency,taxes,notes,created,created_by) "
                       "VALUES(?,'draft',?,?,?,?,?)",
                       (customer_id, setting("currency"), json.dumps(taxes_setting()), notes, now(), user))
    save_lines(cur.lastrowid, lines)
    return cur.lastrowid


async def a_invoices(request):
    admin_only(request)
    q, args = "SELECT * FROM invoices WHERE 1=1", []
    if request.query.get("customer_id"):
        q += " AND customer_id=?"
        args.append(int(request.query["customer_id"]))
    if request.query.get("status") in INVOICE_STATUSES:
        q += " AND status=?"
        args.append(request.query["status"])
    rows = db().execute(q + " ORDER BY COALESCE(issued, '9999') DESC, id DESC LIMIT 500", args)
    return web.json_response([invoice_out(r, with_lines=False) for r in rows])


async def a_invoice_new(request):
    admin_only(request)
    b = await body_of(request)
    cid = int(b.get("customer_id", 0))
    if not db().execute("SELECT 1 FROM customers WHERE id=?", (cid,)).fetchone():
        raise fail(400, "no such customer")
    iid = new_draft(cid, read_lines(b), str(b.get("notes", ""))[:1000], request["user"]["username"])
    audit(request["user"]["username"], "drafted invoice", f"#{iid}", cid)
    return web.json_response(invoice_out(db().execute("SELECT * FROM invoices WHERE id=?", (iid,)).fetchone()))


async def a_invoice_plan(request):
    """Draft an invoice for the customer's next plan period and move their renewal date on."""
    admin_only(request)
    c = get_customer(request)
    plan = c["plan_id"] and db().execute("SELECT * FROM plans WHERE id=?", (c["plan_id"],)).fetchone()
    if not plan:
        raise fail(400, "give this customer a plan first")
    start = c["renews"] or c["plan_start"] or today()
    end = add_period(start, plan["period"])
    line = (f"{plan['name']} - {start} to {add_days(end, -1)}", 1.0, plan["price_cents"])
    iid = new_draft(c["id"], [line], "", request["user"]["username"])
    db().execute("UPDATE customers SET renews=?, plan_start=COALESCE(plan_start, ?) WHERE id=?", (end, start, c["id"]))
    audit(request["user"]["username"], "drafted plan invoice", f"#{iid} {start}..{end}", c["id"])
    return web.json_response(invoice_out(db().execute("SELECT * FROM invoices WHERE id=?", (iid,)).fetchone()))


def get_invoice(iid, customer_id=None):
    inv = db().execute("SELECT * FROM invoices WHERE id=?", (iid,)).fetchone()
    if not inv or (customer_id is not None and (inv["customer_id"] != customer_id or inv["status"] == "draft")):
        raise fail(404, "no such invoice")
    return inv


async def a_invoice(request):
    admin_only(request)
    inv = get_invoice(int(request.match_info["id"]))
    me = request["user"]["username"]
    if request.method == "GET":
        return web.json_response(invoice_out(inv))
    if request.method == "DELETE":
        if inv["status"] != "draft":
            raise fail(409, "only drafts can be deleted; void a sent invoice instead")
        db().execute("DELETE FROM invoice_lines WHERE invoice_id=?", (inv["id"],))
        db().execute("DELETE FROM invoices WHERE id=?", (inv["id"],))
        audit(me, "deleted draft invoice", f"#{inv['id']}", inv["customer_id"])
        return web.json_response({"ok": True})
    b = await body_of(request)
    if "lines" in b or "notes" in b:
        if inv["status"] != "draft":
            raise fail(409, "a sent invoice cannot change; void it and make a new one")
        if "lines" in b:
            save_lines(inv["id"], read_lines(b))
        if "notes" in b:
            db().execute("UPDATE invoices SET notes=? WHERE id=?", (str(b["notes"])[:1000], inv["id"]))
    action = b.get("action")
    if action == "send":
        if inv["status"] != "draft":
            raise fail(409, "already sent")
        issued = date_or_none(b.get("issued")) or today()
        due = date_or_none(b.get("due")) or add_days(issued, int(setting("due_days") or 30))
        year = issued[:4]
        prefix = setting("invoice_prefix") or "INV"
        last = db().execute("SELECT number FROM invoices WHERE number LIKE ? ORDER BY number DESC LIMIT 1",
                            (f"{prefix}-{year}-%",)).fetchone()
        seq = int(last["number"].rsplit("-", 1)[1]) + 1 if last else 1
        number = f"{prefix}-{year}-{seq:04d}"
        db().execute("UPDATE invoices SET status='sent', number=?, issued=?, due=? WHERE id=?",
                     (number, issued, due, inv["id"]))
        audit(me, "issued invoice", number, inv["customer_id"])
    elif action == "paid":
        if inv["status"] not in ("sent", "paid"):
            raise fail(409, "send the invoice first")
        db().execute("UPDATE invoices SET status='paid', paid_at=?, paid_note=? WHERE id=?",
                     (date_or_none(b.get("paid_at")) or today(), str(b.get("paid_note", ""))[:200], inv["id"]))
        audit(me, "recorded payment", inv["number"], inv["customer_id"])
    elif action == "unpaid":
        if inv["status"] != "paid":
            raise fail(409, "not paid")
        db().execute("UPDATE invoices SET status='sent', paid_at=NULL, paid_note=NULL WHERE id=?", (inv["id"],))
        audit(me, "cancelled payment record", inv["number"], inv["customer_id"])
    elif action == "void":
        if inv["status"] == "draft":
            raise fail(409, "delete the draft instead")
        db().execute("UPDATE invoices SET status='void' WHERE id=?", (inv["id"],))
        audit(me, "voided invoice", inv["number"], inv["customer_id"])
    elif action:
        raise fail(400, "action: send, paid, unpaid or void")
    return web.json_response(invoice_out(get_invoice(inv["id"])))


# --------------------------------------------------------------- app
def asset_version():
    h = hashlib.sha256()
    for f in ("app.js", "style.css", "dash-editor.js"):
        h.update((STATIC / f).read_bytes())
    return h.hexdigest()[:12]


INDEX_HTML = None


async def index(request):
    # The asset links carry a content hash, so Cloudflare and browsers fetch new files after a deploy.
    global INDEX_HTML
    if INDEX_HTML is None:
        INDEX_HTML = (STATIC / "index.html").read_text().replace("__V__", asset_version())
    return web.Response(text=INDEX_HTML, content_type="text/html", headers={"Cache-Control": "no-cache"})


@web.middleware
async def headers(request, handler):
    resp = await handler(request)
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable" if request.query.get("v") else "no-cache"
    resp.headers.setdefault("Content-Security-Policy",
                            "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:")
    return resp


async def on_startup(app):
    NB.http = ClientSession()
    first_admin()
    try:
        changes = await NB.ensure()
        print("NetBird config:", "; ".join(changes) or "already in place")
    except web.HTTPException as e:
        print("NetBird config not applied:", e.text)
    if PHONE_DOMAIN:
        TASKS["phone_loop"] = asyncio.create_task(phone_loop())


async def on_cleanup(app):
    if TASKS.get("phone_loop"):
        TASKS["phone_loop"].cancel()
    await NB.http.close()


def make_app():
    app = web.Application(middlewares=[headers, guard], client_max_size=512 * 1024)
    r = app.router
    r.add_post("/api/login", a_login)
    r.add_post("/api/logout", a_logout)
    r.add_get("/api/me", a_me)
    r.add_post("/api/me/password", a_me_password)
    r.add_get("/api/users", a_users)
    r.add_post("/api/users", a_user_add)
    r.add_post("/api/users/{id:\\d+}", a_user_edit)
    r.add_delete("/api/users/{id:\\d+}", a_user_delete)
    r.add_get("/api/customers", a_customers)
    r.add_post("/api/customers", a_customer_add)
    r.add_post("/api/customers/{id:\\d+}", a_customer_edit)
    r.add_post("/api/customers/{id:\\d+}/code", a_customer_code)
    r.add_post("/api/customers/{id:\\d+}/phones", a_phone_set)
    r.add_post("/api/customers/{id:\\d+}/phones/code", a_phone_code)
    r.add_delete("/api/customers/{id:\\d+}", a_customer_delete)
    r.add_route("*", "/api/customers/{id:\\d+}/agent/{path:.+}", a_agent)
    r.add_get("/api/netbird", a_netbird)
    r.add_post("/api/netbird/apply", a_netbird_apply)
    r.add_post("/api/netbird/policies/{id}", a_netbird_policy)
    r.add_get("/api/audit", a_audit)
    r.add_route("*", "/api/settings", a_settings)
    r.add_route("*", "/api/plans", a_plans)
    r.add_post("/api/plans/{id:\\d+}", a_plan_edit)
    r.add_get("/api/invoices", a_invoices)
    r.add_post("/api/invoices", a_invoice_new)
    r.add_route("*", "/api/invoices/{id:\\d+}", a_invoice)
    r.add_post("/api/customers/{id:\\d+}/invoice-plan", a_invoice_plan)
    r.add_get("/api/box/phones", b_phones)
    r.add_post("/api/box/phones", b_phone_add)
    r.add_post("/api/box/phones/{pid}/remove", b_phone_remove)
    r.add_post("/api/box/join", b_join)
    r.add_post("/api/box/join/{id:\\d+}", b_join_poll)
    r.add_get("/api/join-requests", a_join_requests)
    r.add_post("/api/join-requests/{id:\\d+}/approve", a_join_approve)
    r.add_post("/api/join-requests/{id:\\d+}/decline", a_join_decline)
    r.add_get("/join/{token}", join_page)
    r.add_get("/", index)
    r.add_static("/static", STATIC)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


if __name__ == "__main__":
    web.run_app(make_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), access_log=None)
