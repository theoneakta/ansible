"""Small web GUI for running the install playbooks against Windows and Linux hosts.

Runs entirely inside the `gui` container (see docker-compose.yml) alongside
the same Ansible stack used by run.sh - nothing here executes on the host.
"""
import asyncio
import functools
import hashlib
import hmac
import html
import json
import os
import pathlib
import re
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Optional

import requests
import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

BASE = pathlib.Path("/ansible")
INVENTORY_DIR = BASE / "inventory"
HOSTS_FILE = INVENTORY_DIR / "hosts.yml"
GROUP_VAULT = INVENTORY_DIR / "group_vars" / "windows" / "vault.yml"
HOST_VARS_DIR = INVENTORY_DIR / "host_vars"
PLAYBOOK = "playbooks/install_software.yml"  # holds choco_packages, read/edited below
# What the Install buttons run: install_software.yml (Windows) + linux_software.yml (Linux).
INSTALL_PLAYBOOK = "playbooks/install.yml"
DATA_DIR = pathlib.Path("/ansible/gui-data")
DB_PATH = DATA_DIR / "history.db"
VAULT_PASS_FILE = pathlib.Path("/run/secrets/vault_pass")
STATIC_DIR = pathlib.Path(__file__).parent / "static"
CALLBACK_PLUGINS_DIR = pathlib.Path(__file__).parent / "callback_plugins"

TASK_KIND = {
    "Install / upgrade packages to latest": "loop",
    "Install selected WSL distros": "loop",
    "Finish any WSL distro installs after reboot": "loop",
    "Create per-user logon tasks to install WSL distro(s) for requested users": "loop",
    "Install Wazuh agent (needs manager address)": "single",
    "Ensure Tailscale is installed (machine-wide service)": "single",
    "Join Tailscale tailnet as the machine (unattended, always on)": "single",
    "Configure Git global user.name": "single",
    "Configure Git global user.email": "single",
    "Run Win11Debloat (basic defaults, silent)": "single",
    "Install all RSAT (Remote Server Administration Tools) capabilities": "single",
    # Windows image (image_build.yml / image_capture.yml, run against localhost)
    "Build the image (Windows install + updates + sysprep - 1-2 hours)": "single",
    "Extract boot.wim, BCD and boot.sdi (case-insensitive; names normalized to lower case)": "single",
    "Wait for WinPE to capture and power off (up to 2 hours)": "single",
}

DATA_DIR.mkdir(parents=True, exist_ok=True)
run_lock = threading.Lock()
# The GUI run in progress (its own process group, so a kill takes ansible's
# forks, ssh and packer with it) and whether it was killed from the GUI.
current_run = {"proc": None, "run_id": None, "killed": False}

app = FastAPI()

# ---------------------------------------------------------------------------
# Login gate. This GUI can trigger real installs and CIS hardening using
# stored vault credentials, so nothing below is served to anyone not signed in.
#
# Two ways to sign in, chosen on first run at /setup (see README.md):
#   - local: one username + password (scrypt hash in gui/data/auth.json)
#   - github: GitHub OAuth App + an allow-list of GitHub usernames
# GITHUB_OAUTH_* environment variables (.env), when all set, take precedence
# over auth.json - existing installs configured that way keep working.
# Until one is configured every page redirects to /setup, which needs the
# one-time setup code printed in the container log (docker logs ansible-gui-1),
# so whoever reaches a fresh runner first can't claim it.
# ---------------------------------------------------------------------------
AUTH_FILE = DATA_DIR / "auth.json"
SESSION_KEY_FILE = DATA_DIR / "session.key"
MIN_PASSWORD_LEN = 12


def _env_github_auth() -> Optional[dict]:
    cfg = {
        "method": "github", "source": "env",
        "client_id": os.environ.get("GITHUB_OAUTH_CLIENT_ID", ""),
        "client_secret": os.environ.get("GITHUB_OAUTH_CLIENT_SECRET", ""),
        "redirect_uri": os.environ.get("GITHUB_OAUTH_REDIRECT_URI", ""),
        "allowed_users": [u.strip().lower() for u in os.environ.get("GITHUB_ALLOWED_USERS", "").split(",") if u.strip()],
    }
    return cfg if all(cfg[k] for k in ("client_id", "client_secret", "redirect_uri", "allowed_users")) else None


def load_auth() -> Optional[dict]:
    env = _env_github_auth()
    if env:
        return env
    try:
        cfg = json.loads(AUTH_FILE.read_text())
    except (OSError, ValueError):
        return None
    if cfg.get("method") == "local" and cfg.get("username") and cfg.get("password_hash"):
        return cfg
    if cfg.get("method") == "github" and all(cfg.get(k) for k in ("client_id", "client_secret", "redirect_uri", "allowed_users")):
        return cfg
    return None


def _write_private(path: pathlib.Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(path, 0o600)


def _session_key() -> str:
    # SESSION_SECRET_KEY wins; otherwise a key kept in gui/data, so sign-ins
    # survive restarts and redeploys without another secret to manage.
    if os.environ.get("SESSION_SECRET_KEY"):
        return os.environ["SESSION_SECRET_KEY"]
    try:
        key = SESSION_KEY_FILE.read_text().strip()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_urlsafe(48)
    _write_private(SESSION_KEY_FILE, key)
    return key


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024)
    return f"scrypt$32768$8$1${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        test = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                              maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(test.hex(), digest)
    except (ValueError, TypeError):
        return False


AUTH = load_auth()
SETUP_CODE = secrets.token_hex(4).upper()  # only used while AUTH is None

# Site files: never in git (the repo is public). On a fresh clone they are
# created from the templates next to them, then edited on this runner only.
SITE_TEMPLATES = {
    INVENTORY_DIR / "hosts.yml": INVENTORY_DIR / "hosts.template.yml",
    INVENTORY_DIR / "image.yml": INVENTORY_DIR / "image.template.yml",
    INVENTORY_DIR / "group_vars" / "all" / "site.yml": INVENTORY_DIR / "site.template.yml",
}


@app.on_event("startup")
def first_start():
    # Startup hook, not import-time code: scripts/ import this module too.
    for dst, src in SITE_TEMPLATES.items():
        if not dst.exists() and src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            print(f"first start: created {dst.relative_to(BASE)} from {src.name}", flush=True)
    if AUTH is None:
        print(f"*** ansible-runner first-run setup: open /setup and enter the setup code {SETUP_CODE} ***", flush=True)

_AUTH_PUBLIC_PATHS = {"/login", "/auth/start", "/auth/callback", "/setup", "/logout", "/favicon.svg", "/favicon.ico"}
_failed_logins: dict[str, list[float]] = {}  # client ip -> recent failure times (brute-force brake)


def _auth_page(title: str, message: str, body: str = "", status: int = 200) -> HTMLResponse:
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)} - Ansible Runner</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
  :root {{ color-scheme: dark; }}
  body {{
    margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 1rem;
    background: #0b0f16; color: #e6edf3; font-family: -apple-system,"Segoe UI",system-ui,Roboto,sans-serif;
  }}
  .card {{
    background: #131a24; border: 1px solid #262f3d; border-radius: 14px; padding: 2.2rem 2.4rem;
    width: 100%; max-width: 28rem; text-align: center; box-shadow: 0 8px 32px #0008; box-sizing: border-box;
  }}
  .logo {{
    display: block; width: 44px; height: 44px; margin: 0 auto 1rem;
  }}
  h1 {{ font-size: 1.15rem; margin: 0 0 .5rem; }}
  h2 {{ font-size: .95rem; margin: 1.2rem 0 .4rem; text-align: left; }}
  p, .hint {{ color: #8b96a5; font-size: .88rem; line-height: 1.5; }}
  .hint {{ font-size: .78rem; text-align: left; margin: .2rem 0 .6rem; }}
  form {{ text-align: left; }}
  label {{ display: block; font-size: .8rem; color: #c3ccd8; margin: .7rem 0 .25rem; }}
  input[type=text], input[type=password] {{
    width: 100%; box-sizing: border-box; padding: .5rem .6rem; border-radius: 6px;
    border: 1px solid #2d3747; background: #0b0f16; color: #e6edf3; font-size: .88rem;
  }}
  .choice {{ display: flex; gap: .5rem; margin: .6rem 0; }}
  .choice label {{
    flex: 1; margin: 0; padding: .55rem; border: 1px solid #2d3747; border-radius: 7px; cursor: pointer; text-align: center;
  }}
  .choice input {{ margin-right: .35rem; }}
  .err {{ color: #ff8a80; font-size: .85rem; }}
  .btn, button {{
    display: inline-block; margin-top: 1.1rem; padding: .6rem 1.3rem; border-radius: 7px; text-decoration: none;
    font-weight: 700; font-size: .85rem; color: #1a0d0d; border: 0; cursor: pointer;
    background: linear-gradient(120deg, #ff5c4d, #ffb454);
  }}
  fieldset {{ border: 0; padding: 0; margin: 0; }}
</style></head><body>
<div class="card">
  <img class="logo" src="/favicon.svg" alt="">
  <h1>{html.escape(title)}</h1>
  <p>{message}</p>
  {body}
</div>
</body></html>""", status_code=status)


def _session_user(request: Request) -> Optional[str]:
    if AUTH is None:
        return None
    user, method = request.session.get("user"), request.session.get("auth")
    if not user or method != AUTH["method"]:
        return None
    if method == "github":
        return user if user.lower() in AUTH["allowed_users"] else None
    return user if user == AUTH["username"] else None


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if path in _AUTH_PUBLIC_PATHS:
        return await call_next(request)
    if AUTH is None:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "First-run setup needed - open /setup."}, status_code=503)
        return RedirectResponse("/setup")
    if not _session_user(request):
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Not authenticated"}, status_code=401)
        return RedirectResponse("/login")
    return await call_next(request)


# Registered after require_login on purpose: Starlette's middleware stack
# makes whichever is added last the outermost layer, and request.session must
# exist before require_login runs.
app.add_middleware(SessionMiddleware, secret_key=_session_key(), same_site="lax", max_age=14 * 24 * 3600)


async def _form(request: Request) -> dict:
    # Parsed by hand: urlencoded forms only, no python-multipart dependency.
    raw = (await request.body())[:16384].decode("utf-8", "replace")
    return {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}


def _setup_page(request: Request, error: str = "", values: Optional[dict] = None) -> HTMLResponse:
    v = {k: html.escape(s) for k, s in (values or {}).items()}
    method = v.get("method", "local")
    redirect = v.get("redirect_uri") or html.escape(str(request.base_url).rstrip("/") + "/auth/callback")
    err = f'<p class="err">{html.escape(error)}</p>' if error else ""
    body = f"""{err}
<form method="post" action="/setup" autocomplete="off">
  <label for="code">Setup code</label>
  <input type="text" id="code" name="code" required>
  <div class="hint">Printed in the container log: <code>docker logs ansible-gui-1</code></div>
  <div class="choice">
    <label><input type="radio" name="method" value="local" {'checked' if method == 'local' else ''}>Username + password</label>
    <label><input type="radio" name="method" value="github" {'checked' if method == 'github' else ''}>GitHub sign-in</label>
  </div>
  <fieldset id="local">
    <label for="username">Username</label>
    <input type="text" id="username" name="username" value="{v.get('username', '')}" autocomplete="username">
    <label for="password">Password (at least {MIN_PASSWORD_LEN} characters)</label>
    <input type="password" id="password" name="password" autocomplete="new-password">
    <label for="password2">Password again</label>
    <input type="password" id="password2" name="password2" autocomplete="new-password">
  </fieldset>
  <fieldset id="github">
    <div class="hint">GitHub - Settings - Developer settings - OAuth Apps - New OAuth App. Its callback URL must be exactly the one below.</div>
    <label for="client_id">Client ID</label>
    <input type="text" id="client_id" name="client_id" value="{v.get('client_id', '')}">
    <label for="client_secret">Client secret</label>
    <input type="password" id="client_secret" name="client_secret" autocomplete="off">
    <label for="redirect_uri">Callback URL</label>
    <input type="text" id="redirect_uri" name="redirect_uri" value="{redirect}">
    <label for="allowed_users">Allowed GitHub usernames (comma-separated)</label>
    <input type="text" id="allowed_users" name="allowed_users" value="{v.get('allowed_users', '')}">
  </fieldset>
  <button type="submit">Save and continue</button>
</form>
<script>
  const sync = () => {{
    const m = document.querySelector('input[name=method]:checked').value;
    document.getElementById('local').hidden = m !== 'local';
    document.getElementById('github').hidden = m !== 'github';
  }};
  document.querySelectorAll('input[name=method]').forEach(r => r.addEventListener('change', sync));
  sync();
</script>"""
    return _auth_page("First-run setup", "Choose how people sign in to this runner.", body, 400 if error else 200)


@app.get("/setup")
def setup_get(request: Request):
    if AUTH is not None:
        return RedirectResponse("/login")
    return _setup_page(request)


@app.post("/setup")
async def setup_post(request: Request):
    global AUTH
    if AUTH is not None:
        return RedirectResponse("/login", status_code=303)
    f = await _form(request)
    if not hmac.compare_digest(f.get("code", "").strip().upper(), SETUP_CODE):
        await asyncio.sleep(1)
        return _setup_page(request, "Wrong setup code - see docker logs ansible-gui-1.", f)
    if f.get("method") == "local":
        user, pw = f.get("username", "").strip(), f.get("password", "")
        if not re.match(r"^[A-Za-z0-9._@-]{2,64}$", user):
            return _setup_page(request, "Username: 2-64 letters, digits, '.', '_', '@' or '-'.", f)
        if len(pw) < MIN_PASSWORD_LEN or pw != f.get("password2", ""):
            return _setup_page(request, f"Passwords must match and be at least {MIN_PASSWORD_LEN} characters.", f)
        cfg = {"method": "local", "username": user, "password_hash": hash_password(pw)}
    elif f.get("method") == "github":
        allowed = [u.strip().lower() for u in f.get("allowed_users", "").split(",") if u.strip()]
        cfg = {"method": "github", "client_id": f.get("client_id", "").strip(),
               "client_secret": f.get("client_secret", "").strip(), "redirect_uri": f.get("redirect_uri", "").strip(),
               "allowed_users": allowed}
        if not all(cfg[k] for k in ("client_id", "client_secret", "redirect_uri", "allowed_users")) \
                or not re.match(r"^https?://[^\s]+/auth/callback$", cfg["redirect_uri"]):
            return _setup_page(request, "Fill in every GitHub field; the callback URL must end in /auth/callback.", f)
    else:
        return _setup_page(request, "Choose a sign-in method.", f)
    cfg["created"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _write_private(AUTH_FILE, json.dumps(cfg, indent=2))
    AUTH = load_auth()
    request.session.clear()
    if AUTH and AUTH["method"] == "local":
        request.session.update({"user": AUTH["username"], "auth": "local"})
        return RedirectResponse("/", status_code=303)
    return RedirectResponse("/login", status_code=303)


def _login_page(error: str = "", status: int = 200) -> HTMLResponse:
    err = f'<p class="err">{html.escape(error)}</p>' if error else ""
    intro = ("This tool can trigger real installs and CIS hardening on the configured hosts, "
             "so access is limited to specific accounts.")
    if AUTH["method"] == "github":
        return _auth_page("Ansible Runner", "Sign in with GitHub to continue. " + intro,
                          err + '<a class="btn" href="/auth/start">Sign in with GitHub</a>', status)
    form = f"""{err}
<form method="post" action="/login">
  <label for="username">Username</label>
  <input type="text" id="username" name="username" autocomplete="username" required autofocus>
  <label for="password">Password</label>
  <input type="password" id="password" name="password" autocomplete="current-password" required>
  <button type="submit">Sign in</button>
</form>"""
    return _auth_page("Ansible Runner", "Sign in to continue. " + intro, form, status)


@app.get("/login")
def login():
    if AUTH is None:
        return RedirectResponse("/setup")
    return _login_page()


@app.post("/login")
async def login_post(request: Request):
    if AUTH is None:
        return RedirectResponse("/setup", status_code=303)
    if AUTH["method"] != "local":
        return RedirectResponse("/login", status_code=303)
    ip = request.client.host if request.client else "?"
    now = time.time()
    recent = [t for t in _failed_logins.get(ip, []) if now - t < 300]
    if len(recent) >= 5:
        return _login_page("Too many failed sign-ins - wait 5 minutes.", 429)
    f = await _form(request)
    ok = hmac.compare_digest(f.get("username", "").strip(), AUTH["username"]) \
        & verify_password(f.get("password", ""), AUTH["password_hash"])
    if not ok:
        _failed_logins[ip] = recent + [now]
        await asyncio.sleep(1)
        return _login_page("Wrong username or password.", 401)
    _failed_logins.pop(ip, None)
    request.session.clear()
    request.session.update({"user": AUTH["username"], "auth": "local"})
    return RedirectResponse("/", status_code=303)


@app.get("/auth/start")
def auth_start(request: Request):
    if AUTH is None or AUTH["method"] != "github":
        return RedirectResponse("/login")
    state = secrets.token_urlsafe(24)
    request.session["oauth_state"] = state
    params = urllib.parse.urlencode({
        "client_id": AUTH["client_id"],
        "redirect_uri": AUTH["redirect_uri"],
        "scope": "read:user",
        "state": state,
        "allow_signup": "false",
    })
    return RedirectResponse(f"https://github.com/login/oauth/authorize?{params}")


@app.get("/auth/callback")
def auth_callback(request: Request, code: str = "", state: str = ""):
    if AUTH is None or AUTH["method"] != "github":
        return RedirectResponse("/login")
    if not code or not state or state != request.session.pop("oauth_state", None):
        return _login_page("Invalid or expired login attempt (state mismatch). This can happen if the login "
                           "link was reused or took too long. Please try again.", 400)
    try:
        token_resp = requests.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": AUTH["client_id"],
                "client_secret": AUTH["client_secret"],
                "code": code,
                "redirect_uri": AUTH["redirect_uri"],
            },
            timeout=15,
        )
        token_resp.raise_for_status()
        access_token = token_resp.json().get("access_token")
        if not access_token:
            raise ValueError(token_resp.text)
        user_resp = requests.get(
            "https://api.github.com/user",
            headers={"Authorization": f"token {access_token}", "Accept": "application/vnd.github+json"},
            timeout=15,
        )
        user_resp.raise_for_status()
        login_name = (user_resp.json().get("login") or "").strip()
    except Exception as e:
        return _login_page(f"Could not complete GitHub sign-in: {e}", 502)

    if not login_name or login_name.lower() not in AUTH["allowed_users"]:
        request.session.clear()
        return _auth_page(
            "Not authorized",
            f"Signed in to GitHub as '{html.escape(login_name)}', but this account is not on the allowed "
            "list for this tool. Ask whoever runs it to add you.",
            '<a class="btn" href="/login">Back</a>', 403,
        )

    request.session.clear()
    request.session.update({"user": login_name, "auth": "github"})
    return RedirectResponse("/")


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login")


@app.get("/api/whoami")
def api_whoami(request: Request):
    return {"user": _session_user(request)}


def has_vault_pass() -> bool:
    return VAULT_PASS_FILE.exists()


def vault_password_args() -> list[str]:
    return ["--vault-password-file", str(VAULT_PASS_FILE)] if has_vault_pass() else []


def db_connect() -> sqlite3.Connection:
    # WAL lets the frequent live-log polling reads proceed while a run's
    # background thread is writing results; busy_timeout retries instead of
    # raising "database is locked" on the rare overlap.
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def init_db():
    conn = db_connect()
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT, finished_at TEXT,
            hosts TEXT, params TEXT, status TEXT, error TEXT
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS run_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER, host TEXT, package TEXT, status TEXT
        )"""
    )
    conn.commit()
    conn.close()


init_db()


@app.on_event("startup")
def reconcile_interrupted_runs():
    # A run's background thread lives only as long as this process - if the
    # container restarts (redeploy, crash, `docker compose up` for an
    # unrelated change) while one is mid-run, its DB row is orphaned at
    # status='running' forever, since nothing ever runs the code that would
    # mark it finished. A fresh server starting up means nothing from a
    # prior process could still genuinely be running, so any such row here
    # is unconditionally stale - reconcile it to a terminal state now,
    # rather than leaving the GUI showing a run that will never complete.
    # This must be a server-startup hook, not import-time code: scripts
    # (scripts/firefly_*.py) `from gui.app import read_vault` via docker
    # exec while the server is live, and an import-time reconcile marked the
    # server's genuinely in-progress runs failed.
    conn = db_connect()
    conn.execute(
        """UPDATE runs SET status = 'failed', finished_at = ?,
           error = 'Interrupted: the GUI restarted while this run was in progress (its own process, not the target host, was interrupted). Re-run if needed.'
           WHERE status = 'running'""",
        (datetime.now(timezone.utc).isoformat(),),
    )
    conn.commit()
    conn.close()


# Inventory groups the GUI manages, and the OS each one means. "ssh" is for
# machines reached over SSH that no install playbook may touch (a NAS, an
# appliance): connection tests and read-only checks only.
# "web" is a web application's login (e.g. emby.example.com): the
# vault keeps the URL's credentials for read-only checks through its API;
# nothing connects to it over SSH or WinRM and no playbook targets it.
HOST_GROUPS = ("windows", "linux", "ssh", "web")


def list_hosts() -> list[dict]:
    data = yaml.safe_load(HOSTS_FILE.read_text()) or {}
    hosts = []
    for group in HOST_GROUPS:
        try:
            names = list((data["all"]["children"][group]["hosts"] or {}).keys())
        except (KeyError, TypeError, AttributeError):
            names = []
        hosts += [
            {"name": str(h), "os": group,
             "has_credential_override": (HOST_VARS_DIR / str(h) / "vault.yml").exists()}
            for h in names
        ]
    return hosts


def host_os(name: str) -> Optional[str]:
    return next((h["os"] for h in list_hosts() if h["name"] == name), None)


HOST_NAME_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-]*[A-Za-z0-9])?$")


def add_host_to_inventory(name: str, os_group: str = "windows") -> None:
    if not HOST_NAME_RE.match(name):
        raise HTTPException(400, "Invalid host name/IP - use letters, numbers, dots, and hyphens only.")
    if os_group not in HOST_GROUPS:
        raise HTTPException(400, f"Unknown OS '{os_group}' - expected one of {', '.join(HOST_GROUPS)}.")
    if name in {h["name"] for h in list_hosts()}:
        raise HTTPException(400, f"Host '{name}' is already in the inventory.")

    # Text edit rather than a YAML round-trip, so comments in hosts.yml survive:
    # insert under the group's own "hosts:" line, adding the group if missing.
    text = HOSTS_FILE.read_text()
    group = re.search(rf"^([ \t]*){os_group}:[ \t]*\r?\n([ \t]*)hosts:[ \t]*\r?\n", text, flags=re.MULTILINE)
    if group:
        entry_indent = group.group(2) + "  "
        insert_at = group.end()
        new_text = text[:insert_at] + f"{entry_indent}{name}:\n" + text[insert_at:]
    else:
        if not re.search(r"^  children:[ \t]*\r?$", text, flags=re.MULTILINE):
            raise HTTPException(500, "Could not find 'all: children:' in inventory/hosts.yml.")
        new_text = text.rstrip("\n") + f"\n    {os_group}:\n      hosts:\n        {name}:\n"
    HOSTS_FILE.write_text(new_text)


def get_winrm_port() -> int:
    vars_path = INVENTORY_DIR / "group_vars" / "windows" / "vars.yml"
    try:
        data = yaml.safe_load(vars_path.read_text()) or {}
        return int(data.get("ansible_port", 5986))
    except (OSError, ValueError, TypeError):
        return 5986


def check_ping(host: str) -> dict:
    try:
        proc = subprocess.run(
            ["ping", "-c", "1", "-W", "2", host], capture_output=True, text=True, timeout=5,
        )
        if proc.returncode == 0:
            return {"ok": True, "detail": "Host replied to ICMP ping."}
        return {"ok": False, "detail": "No ICMP reply (often blocked by Windows Firewall by default - not necessarily a problem on its own)."}
    except FileNotFoundError:
        return {"ok": None, "detail": "ping is not available in this container."}
    except subprocess.TimeoutExpired:
        return {"ok": False, "detail": "Ping timed out."}


def check_tcp_port(host: str, port: int, timeout: float = 3.0) -> dict:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"ok": True, "detail": f"Connected to port {port}."}
    except socket.timeout:
        return {"ok": False, "detail": f"Timed out connecting to port {port}."}
    except ConnectionRefusedError:
        return {"ok": False, "detail": f"Port {port} is closed (connection refused)."}
    except OSError as e:
        return {"ok": False, "detail": f"Could not reach port {port}: {e}"}


def check_winrm(host: str) -> dict:
    if not has_vault_pass():
        return {"ok": False, "detail": "No vault password file on the server - cannot authenticate."}
    cmd = ["ansible", host, "-m", "ansible.windows.win_ping"] + vault_password_args()
    env = os.environ.copy()
    env.setdefault("HOME", "/tmp")
    env.setdefault("ANSIBLE_LOCAL_TEMP", "/tmp/.ansible/tmp")
    try:
        proc = subprocess.run(cmd, cwd=str(BASE), env=env, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return {"ok": False, "detail": "WinRM check timed out after 30 seconds."}
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return {"ok": proc.returncode == 0, "detail": output[-1500:] or "(no output)"}


def check_ssh(host: str) -> dict:
    if not has_vault_pass():
        return {"ok": False, "detail": "No vault password file on the server - cannot authenticate."}
    # Linux/ssh hosts log in with vault_win_user/vault_win_password: their own
    # host_vars/<host>/vault.yml if they have one (inventory loads that by
    # itself), otherwise the group default in group_vars/windows/vault.yml -
    # which only the windows group loads, so pass it then. Never pass it when a
    # host has its own: extra vars outrank host vars.
    # Without become: on Ubuntu 25.10+ sudo is sudo-rs, whose prompt ad-hoc
    # Ansible never sees (timeout, confirmed live). linux_software.yml switches
    # to the classic sudo.ws by itself; this only checks SSH and the login.
    cmd = ["ansible", host, "-m", "ansible.builtin.ping", "-e", "ansible_become=false"]
    if not (HOST_VARS_DIR / host / "vault.yml").exists():
        cmd += ["-e", f"@{GROUP_VAULT.relative_to(BASE)}"]
    cmd += vault_password_args()
    env = os.environ.copy()
    env.setdefault("HOME", "/tmp")
    env.setdefault("ANSIBLE_LOCAL_TEMP", "/tmp/.ansible/tmp")
    try:
        proc = subprocess.run(cmd, cwd=str(BASE), env=env, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return {"ok": False, "detail": "SSH check timed out after 30 seconds."}
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return {"ok": proc.returncode == 0, "detail": output[-1500:] or "(no output)"}


def test_linux_host(host: str) -> dict:
    ping = check_ping(host)
    tcp = check_tcp_port(host, 22)
    ssh = check_ssh(host)
    if ssh["ok"]:
        summary = "Connected successfully - SSH and credentials are working."
    elif not tcp["ok"]:
        summary = ("Host looks unreachable on the network (no ping reply, SSH port closed)." if ping["ok"] is False
                   else "Network reachable but SSH (port 22) is closed - check sshd and the firewall.")
    else:
        summary = "SSH port is open but the login failed - likely the credentials. See details below."
    # Same keys as the Windows test ("winrm" = the connection check), plus its label.
    return {"host": host, "ping": ping, "port": {**tcp, "port": 22}, "winrm": ssh,
            "check_label": "SSH / credentials", "summary": summary}


_LOGIN_PAGE_RE = re.compile(r"login|signin|sign_in|auth", re.IGNORECASE)


def test_web_host(host: str) -> dict:
    """DNS + HTTPS reachability, then the stored login: a valid one gets the
    page (2xx), a bad or missing one is redirected to the app's login page or
    refused (401/403) - e.g. 200 vs 302 to the login page."""
    url = f"https://{host}/"
    try:
        addrs = sorted({a[4][0] for a in socket.getaddrinfo(host, 443)})
        dns = {"ok": True, "detail": "Resolves to " + ", ".join(addrs[:3])}
    except OSError as e:
        dns = {"ok": False, "detail": f"Does not resolve: {e}"}
    try:
        plain = requests.get(url, timeout=10, allow_redirects=False)
        reach = {"ok": True, "detail": f"HTTPS answered {plain.status_code}.", "port": 443}
    except requests.RequestException as e:
        reach = {"ok": False, "detail": f"No HTTPS answer: {e}", "port": 443}
    creds = read_vault(HOST_VARS_DIR / host / "vault.yml") if (HOST_VARS_DIR / host / "vault.yml").exists() else {}
    if not creds.get("vault_win_user"):
        login = {"ok": False, "detail": "No login stored - set a per-host override on the Credentials tab."}
    elif not reach["ok"]:
        login = {"ok": None, "detail": "Not tried - the site isn't reachable."}
    else:
        r = requests.get(url, auth=(creds["vault_win_user"], creds.get("vault_win_password", "")),
                         timeout=10, allow_redirects=False)
        location = r.headers.get("location", "")
        ok = 200 <= r.status_code < 300 or (300 <= r.status_code < 400 and not _LOGIN_PAGE_RE.search(location))
        login = {"ok": ok, "detail": f"With the stored login ({creds['vault_win_user']}): {r.status_code}"
                                     + (f" -> {location}" if location else "")}
    summary = ("Reachable and the stored login works." if login["ok"]
               else "Login failed - check the user/password on the Credentials tab." if reach["ok"] and creds.get("vault_win_user")
               else dns["detail"] if not dns["ok"] else reach["detail"] if not reach["ok"] else login["detail"])
    return {"host": host, "ping": dns, "ping_label": "DNS", "port": reach, "winrm": login,
            "check_label": "Web login", "summary": summary}


def test_host(host: str) -> dict:
    if host_os(host) == "web":
        return test_web_host(host)
    if host_os(host) in ("linux", "ssh"):
        return test_linux_host(host)
    port = get_winrm_port()
    ping = check_ping(host)
    tcp = check_tcp_port(host, port)
    winrm = check_winrm(host)

    if winrm["ok"]:
        summary = "Connected successfully - credentials and WinRM are working."
    elif not tcp["ok"]:
        if ping["ok"] is False:
            summary = (
                f"Host looks unreachable on the network (no ping reply, port {port} closed). "
                "Check the IP/VLAN and that the PC is powered on and networked."
            )
        else:
            summary = (
                f"Network reachable but WinRM port {port} is closed. "
                "Check WinRM is enabled (`winrm quickconfig`) and the firewall allows that port."
            )
    else:
        summary = "WinRM port is open but the connection failed - likely a credentials or WinRM configuration issue. See details below."

    return {
        "host": host,
        "ping": ping,
        "port": {**tcp, "port": port},
        "winrm": winrm,
        "summary": summary,
    }


def list_packages() -> list[dict]:
    docs = yaml.safe_load((BASE / PLAYBOOK).read_text())
    return docs[0]["vars"]["choco_packages"]


PACKAGE_ID_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-]*[A-Za-z0-9])?$")

CHOCO_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
    "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
}


def search_chocolatey(term: str, limit: int = 20) -> list[dict]:
    query = {
        "$filter": "IsLatestVersion",
        "$skip": "0",
        "$top": str(limit),
        "searchTerm": "'" + term.replace("'", "''") + "'",
        "targetFramework": "''",
        "includePrerelease": "false",
    }
    url = "https://community.chocolatey.org/api/v2/Search()?" + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={"User-Agent": "ansible-runner-gui/1.0", "Accept": "application/atom+xml"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = resp.read()
        root = ET.fromstring(data)
    except Exception as e:
        raise HTTPException(502, f"Could not search the Chocolatey package index: {e}")

    results = []
    for entry in root.findall("atom:entry", CHOCO_NS):
        pkg_id = (entry.findtext("atom:title", default="", namespaces=CHOCO_NS) or "").strip()
        if not pkg_id:
            continue
        props = entry.find("m:properties", CHOCO_NS)
        title = ((props.findtext("d:Title", default="", namespaces=CHOCO_NS) if props is not None else "") or pkg_id).strip()
        version = ((props.findtext("d:Version", default="", namespaces=CHOCO_NS) if props is not None else "") or "").strip()
        summary = " ".join((entry.findtext("atom:summary", default="", namespaces=CHOCO_NS) or "").split())
        if len(summary) > 220:
            summary = summary[:220].rsplit(" ", 1)[0] + "..."
        results.append({"id": pkg_id, "title": title, "version": version, "summary": summary})
    return results


def add_package_to_playbook(name: str, label: str) -> None:
    if name in {p["name"] for p in list_packages()}:
        raise HTTPException(400, f"Package '{name}' is already in the list.")

    path = BASE / PLAYBOOK
    text = path.read_text()
    match = re.search(r"^(\s*)tasks:[ \t]*\r?\n", text, flags=re.MULTILINE)
    if not match:
        raise HTTPException(500, "Could not find the 'tasks:' section in the playbook.")

    label_escaped = label.replace("\\", "\\\\").replace('"', '\\"')
    new_line = f'      - {{ name: {name}, label: "{label_escaped}", category: tools }}\n'
    insert_at = match.start()
    path.write_text(text[:insert_at] + new_line + text[insert_at:])


def list_wsl_distros() -> list[dict]:
    docs = yaml.safe_load((BASE / PLAYBOOK).read_text())
    return docs[0]["vars"].get("wsl_distros_available", [])


def vault_file_for_target(target: str) -> pathlib.Path:
    return GROUP_VAULT if target == "group" else HOST_VARS_DIR / target / "vault.yml"


def redact(extra_vars: dict) -> dict:
    redacted = dict(extra_vars)
    for k in ("wazuh_registration_password", "tailscale_authkey", "drive_password"):
        if k in redacted:
            redacted[k] = "***"
    return redacted


def start_run_record(started, hosts, extra_vars) -> int:
    conn = db_connect()
    cur = conn.execute(
        "INSERT INTO runs (started_at, finished_at, hosts, params, status, error) VALUES (?,?,?,?,?,?)",
        (started, None, json.dumps(hosts or ["<all>"]), json.dumps(redact(extra_vars)), "running", None),
    )
    run_id = cur.lastrowid
    conn.commit()
    conn.close()
    return run_id


def finalize_run(run_id, finished, status, error, stats, per_host) -> None:
    conn = db_connect()
    conn.execute(
        "UPDATE runs SET finished_at = ?, status = ?, error = ? WHERE id = ?",
        (finished, status, error, run_id),
    )
    if per_host:
        for host, items in per_host.items():
            for it in items:
                conn.execute(
                    "INSERT INTO run_results (run_id, host, package, status) VALUES (?,?,?,?)",
                    (run_id, host, it["package"], it["status"]),
                )
    elif stats:
        for host, s in stats.items():
            st = "failed" if (s.get("failures", 0) > 0 or s.get("unreachable", 0) > 0) else "success"
            conn.execute(
                "INSERT INTO run_results (run_id, host, package, status) VALUES (?,?,?,?)",
                (run_id, host, "(overall)", st),
            )
    conn.commit()
    conn.close()


def build_per_host(host_events: dict, stats: dict) -> dict:
    """Turns the callback's flat per-host event list into the same
    {host: [{"package": label, "status": ...}]} shape the GUI renders."""
    per_host: dict[str, list] = {}
    for host, events in host_events.items():
        bucket = per_host.setdefault(host, [])
        for e in events:
            kind = TASK_KIND.get(e["task"])
            if not kind:
                continue
            label = (e["item"] or "?") if kind == "loop" else e["task"]
            if e.get("unreachable"):
                status = "unreachable"
            elif e.get("failed"):
                status = "failed"
            elif e.get("skipped"):
                status = "skipped"
            elif e.get("changed"):
                status = "installed/upgraded" if kind == "loop" else "done"
            else:
                status = "already up to date" if kind == "loop" else "no change"
            bucket.append({"package": label, "status": status})

    for host, s in stats.items():
        bucket = per_host.setdefault(host, [])
        if not bucket and (s.get("unreachable") or s.get("failures")):
            bucket.append({
                "package": "(connection)",
                "status": "unreachable" if s.get("unreachable") else "failed",
            })

    return per_host


@app.get("/api/hosts")
def api_hosts():
    return list_hosts()


class HostIn(BaseModel):
    name: str
    os: str = "windows"  # inventory group: "windows" or "linux"


@app.post("/api/hosts")
def api_add_host(body: HostIn):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Host name/IP is required.")
    add_host_to_inventory(name, body.os)
    return {"ok": True, "name": name, "os": body.os}


@app.post("/api/hosts/{name}/test")
def api_test_host(name: str):
    if name not in {h["name"] for h in list_hosts()}:
        raise HTTPException(404, f"Host '{name}' not found in inventory.")
    return test_host(name)


@app.get("/api/packages")
def api_packages():
    return list_packages()


class PackageIn(BaseModel):
    name: str
    label: Optional[str] = None


@app.post("/api/packages")
def api_add_package(body: PackageIn):
    name = body.name.strip()
    if not PACKAGE_ID_RE.match(name):
        raise HTTPException(400, "Invalid package id - use letters, numbers, dots, and hyphens only.")
    label = (body.label or name).strip()[:120] or name
    add_package_to_playbook(name, label)
    return {"ok": True, "name": name, "label": label}


@app.get("/api/chocolatey/search")
def api_chocolatey_search(q: str = ""):
    q = q.strip()
    if len(q) < 2:
        raise HTTPException(400, "Search term must be at least 2 characters.")
    return search_chocolatey(q)


@app.get("/api/wsl-distros")
def api_wsl_distros():
    return list_wsl_distros()


@app.get("/api/credentials/status")
def api_credentials_status():
    return {
        "vault_pass_configured": has_vault_pass(),
        "group": {"file": str(GROUP_VAULT.relative_to(BASE)), "exists": GROUP_VAULT.exists()},
        "hosts": list_hosts(),
    }


class CredentialsIn(BaseModel):
    target: str  # "group" or a host name from inventory
    username: Optional[str] = None
    password: Optional[str] = None
    tailscale_authkey: Optional[str] = None
    api_token: Optional[str] = None  # web apps with an API/setup token (vault_api_token)


@app.post("/api/credentials")
def api_set_credentials(body: CredentialsIn):
    if not has_vault_pass():
        raise HTTPException(400, "No vault password file on the server. Run ./run.sh --vault-init on the host first.")

    path = vault_file_for_target(body.target)
    existing = read_vault(path)

    if body.username:
        existing["vault_win_user"] = body.username
    if body.password:
        existing["vault_win_password"] = body.password
    if body.tailscale_authkey:
        existing["vault_tailscale_authkey"] = body.tailscale_authkey
    if body.api_token:
        existing["vault_api_token"] = body.api_token.strip()

    if not existing:
        raise HTTPException(400, "Nothing to save - provide at least one field.")

    write_vault(path, existing)
    return {"ok": True, "file": str(path.relative_to(BASE))}


def read_vault(path: pathlib.Path) -> dict:
    if not path.exists():
        return {}
    proc = subprocess.run(
        ["ansible-vault", "view", str(path)] + vault_password_args(),
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise HTTPException(500, f"Failed to decrypt existing vault file: {proc.stderr.strip()}")
    return yaml.safe_load(proc.stdout) or {}


def write_vault(path: pathlib.Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(suffix=".yml", dir=str(DATA_DIR))
    try:
        with os.fdopen(fd, "w") as tmp:
            yaml.safe_dump(data, tmp)
        # --output writes fresh; overwrite the real file only if encryption succeeds.
        proc = subprocess.run(
            ["ansible-vault", "encrypt", tmp_path, "--output", str(path)] + vault_password_args(),
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            raise HTTPException(500, f"Failed to encrypt vault file: {proc.stderr.strip()}")
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


class WazuhParams(BaseModel):
    manager: str
    port: Optional[str] = None
    protocol: Optional[str] = None
    group: Optional[str] = None
    agent_name: Optional[str] = None
    registration_password: Optional[str] = None


class GitParams(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None


class DriveParams(BaseModel):
    letter: str
    path: Optional[str] = None  # \\server\share or \\server\share\folder (required to map)
    username: Optional[str] = None  # empty = the signed-in user's own credentials
    password: Optional[str] = None
    persistent: bool = True  # reconnect at every logon + save the credentials (Credential Manager)
    label: Optional[str] = None
    remove: bool = False  # unmap the letter and forget the saved credentials


class RunIn(BaseModel):
    hosts: list[str] = []  # empty = all hosts in the windows group
    packages: list[str] = []  # empty = install every package in choco_packages (see install_packages)
    install_packages: bool = True  # false = skip the Chocolatey step entirely (e.g. a WSL/Wazuh-only run)
    wazuh: Optional[WazuhParams] = None
    tailscale_join: bool = False  # explicit opt-in - a stored vault key alone must never be enough to join
    tailscale_authkey: Optional[str] = None  # optional override of the vault-stored key
    git: Optional[GitParams] = None
    wsl_distros: list[str] = []  # empty = WSL step skipped entirely
    wsl_allow_reboot: bool = False
    wsl_target_users: list[str] = []  # also provision selected distro(s) for these specific Windows users
    win11debloat: bool = False  # run Win11Debloat with its own default settings, silently
    rsat: bool = False  # install all RSAT (Remote Server Administration Tools) capabilities
    printer: bool = False  # add a network printer (driverless IPP)
    printer_name: Optional[str] = None  # default in the playbook: HP OfficeJet 8010
    printer_address: Optional[str] = None  # default: site_printer (server site.yml)
    hp_smart: bool = False  # HP Smart from the Microsoft Store (winget, as the signed-in user)
    drive: Optional["DriveParams"] = None  # map / remove a network drive for the signed-in user
    docker: bool = False  # Linux hosts: Docker Engine + Compose plugin
    docker_users: list[str] = []  # Linux hosts: users for the docker + sudo groups (empty = playbook default)
    softflowd: bool = False  # Linux hosts: softflowd NetFlow exporter
    softflowd_collector: Optional[str] = None  # host:port, default site_netflow_collector (server site.yml)


# Settings the GUI remembers between runs (gui/data/defaults.json on the
# server) - e.g. the Wazuh manager: set once, pre-filled after that. Never
# secrets (no registration password) and nothing per-host (no agent name).
DEFAULTS_PATH = DATA_DIR / "defaults.json"
# "site" pre-fills the form fields (printer, collector, capture, VPN). Its values exist
# only in defaults.json on the runner - git never holds addresses.
DEFAULTS = {"wazuh": {"manager": "", "port": "1514", "protocol": "", "group": ""},
            "site": {"printer": "", "sniff_vmid": "", "softflowd_collector": "", "sniff_vm_host": "", "sniff_exclude": "",
                     "vpn_firewall": "", "vpn_hosts": ""}}


def load_defaults() -> dict:
    saved = {}
    try:
        saved = json.loads(DEFAULTS_PATH.read_text())
    except (OSError, ValueError):
        pass
    return {k: {**v, **saved.get(k, {})} for k, v in DEFAULTS.items()}


def save_defaults(section: str, values: dict) -> None:
    current = load_defaults()
    current[section] = {k: str(values.get(k, current[section].get(k, ""))) for k in DEFAULTS[section]}
    DEFAULTS_PATH.write_text(json.dumps(current, indent=2))


@app.get("/api/defaults")
def api_defaults():
    return load_defaults()


@app.post("/api/defaults/{section}")
def api_defaults_save(section: str, values: dict):
    if section not in DEFAULTS or section == "site":  # site: edited on the server only
        raise HTTPException(404, f"No remembered settings called '{section}'.")
    manager = str(values.get("manager", ""))
    if section == "wazuh" and not (_IP_RE.match(manager) or HOST_NAME_RE.match(manager)):
        raise HTTPException(400, "Manager must be an IP address or a host name.")
    save_defaults(section, values)
    return load_defaults()


def build_extra_vars(body: RunIn) -> dict:
    # Native Python types (bool/list/str), not pre-stringified - api_run sends
    # this whole dict as a single `-e <json>` argument, which is the only
    # extra-vars form ansible-playbook reliably parses complex types from.
    # `-e key=[...]` shorthand does NOT auto-parse as JSON in this ansible-core
    # version - the value stays a literal string, which silently breaks any
    # `loop:` over it ("must resolve to a 'list', not 'str'").
    extra_vars: dict = {}
    if not body.install_packages:
        extra_vars["install_packages"] = False
    elif body.packages:
        extra_vars["choco_packages_selected"] = body.packages
    if body.wsl_distros:
        extra_vars["wsl_enabled"] = True
        extra_vars["wsl_distros_selected"] = body.wsl_distros
    if body.wazuh and body.wazuh.manager:
        save_defaults("wazuh", {"manager": body.wazuh.manager, "port": body.wazuh.port or "",
                                "protocol": body.wazuh.protocol or "", "group": body.wazuh.group or ""})
        extra_vars["wazuh_manager"] = body.wazuh.manager
        if body.wazuh.port:
            extra_vars["wazuh_manager_port"] = body.wazuh.port
        if body.wazuh.protocol:
            extra_vars["wazuh_protocol"] = body.wazuh.protocol
        if body.wazuh.group:
            extra_vars["wazuh_group"] = body.wazuh.group
        if body.wazuh.agent_name:
            extra_vars["wazuh_agent_name"] = body.wazuh.agent_name
        if body.wazuh.registration_password:
            extra_vars["wazuh_registration_password"] = body.wazuh.registration_password
    if body.tailscale_join:
        extra_vars["tailscale_join_enabled"] = True
        if body.tailscale_authkey:
            extra_vars["tailscale_authkey"] = body.tailscale_authkey
    if body.git:
        if body.git.name:
            extra_vars["git_user_name"] = body.git.name
        if body.git.email:
            extra_vars["git_user_email"] = body.git.email
    if body.wsl_allow_reboot:
        extra_vars["wsl_allow_reboot"] = True
    if body.wsl_target_users:
        extra_vars["wsl_target_users"] = body.wsl_target_users
    if body.win11debloat:
        extra_vars["win11debloat_enabled"] = True
    if body.rsat:
        extra_vars["rsat_enabled"] = True
    if body.printer:
        extra_vars["printer_enabled"] = True
        if body.printer_address:
            if not (_IP_RE.match(body.printer_address) or HOST_NAME_RE.match(body.printer_address)):
                raise HTTPException(400, "Printer address must be an IP address or a host name.")
            extra_vars["printer_address"] = body.printer_address
        if body.printer_name:
            if not PRINTER_NAME_RE.match(body.printer_name):
                raise HTTPException(400, "Printer name: letters, digits, spaces and - _ . ( ) only.")
            extra_vars["printer_name"] = body.printer_name
    if body.hp_smart:
        extra_vars["hp_smart_enabled"] = True
    if body.drive:
        d = body.drive
        letter = d.letter.strip().rstrip(":").upper()
        if not re.fullmatch(r"[D-Z]", letter):
            raise HTTPException(400, "Drive letter must be a single letter D-Z.")
        extra_vars.update(drive_enabled=True, drive_letter=letter, drive_state="absent" if d.remove else "present",
                          drive_persistent=bool(d.persistent))
        if not d.remove:
            path = (d.path or "").strip().replace("/", "\\")
            if not DRIVE_PATH_RE.match(path):
                raise HTTPException(400, r"Path must look like \\server\share or \\server\share\folder.")
            extra_vars["drive_path"] = path
            if d.username:
                if not DRIVE_USER_RE.match(d.username.strip()):
                    raise HTTPException(400, r"Username: user, DOMAIN\user or user@domain.")
                extra_vars["drive_username"] = d.username.strip()
                extra_vars["drive_password"] = d.password or ""
            if d.label:
                if not PRINTER_NAME_RE.match(d.label.strip()):
                    raise HTTPException(400, "Label: letters, digits, spaces and - _ . ( ) only.")
                extra_vars["drive_label"] = d.label.strip()
        elif d.path:
            extra_vars["drive_path"] = (d.path or "").strip().replace("/", "\\")
    if body.docker:
        extra_vars["docker_enabled"] = True
        users = [u for u in body.docker_users if LINUX_USER_RE.match(u)]
        if len(users) != len(body.docker_users):
            raise HTTPException(400, "Invalid Linux user name - use lower-case letters, digits, '-', '_' and '.'.")
        if users:
            extra_vars["docker_users"] = users
    if body.softflowd:
        extra_vars["softflowd_enabled"] = True
        if body.softflowd_collector:
            if not COLLECTOR_RE.match(body.softflowd_collector):
                raise HTTPException(400, "softflowd collector must be host:port, e.g. 192.0.2.10:2055.")
            extra_vars["softflowd_collector"] = body.softflowd_collector
    return extra_vars


PRINTER_NAME_RE = re.compile(r"^[A-Za-z0-9 ._()-]{1,64}$")
# \\server\share[\folder...] - no quotes, no control characters
DRIVE_PATH_RE = re.compile(r"^\\\\[A-Za-z0-9._-]+(\\[^\\/:*?\"<>|\x00-\x1f]+)+$")
DRIVE_USER_RE = re.compile(r"^([A-Za-z0-9._-]+\\)?[A-Za-z0-9._@-]{1,104}$")
LINUX_USER_RE = re.compile(r"^[a-z_][a-z0-9_.-]{0,31}$")
COLLECTOR_RE = re.compile(r"^[A-Za-z0-9.-]+:[0-9]{1,5}$")


def run_log_path(run_id: int) -> pathlib.Path:
    return DATA_DIR / f"run-{run_id}.log"


def run_result_path(run_id: int) -> pathlib.Path:
    return DATA_DIR / f"run-{run_id}.result.json"


def _execute_run(run_id: int, cmd: list[str], env: dict, timeout: int) -> None:
    try:
        try:
            # gui_stream writes everything useful (log + result JSON) straight
            # to files, so the parent doesn't need piped stdout/stderr - and
            # capturing via pipes from a background thread risks the pipe
            # filling up and backpressuring the child if this thread doesn't
            # get scheduled promptly (e.g. while the main thread is busy
            # serving frequent /api/run/{id}/log polls), which can disrupt
            # the run partway through. Redirect to /dev/null instead.
            proc = subprocess.Popen(
                cmd, cwd=str(BASE), env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            current_run.update(proc=proc, run_id=run_id, killed=False)
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc.pid)
            finished = datetime.now(timezone.utc).isoformat()
            finalize_run(run_id, finished, "timeout", f"Run exceeded {timeout // 60} minute timeout", {}, {})
            return

        finished = datetime.now(timezone.utc).isoformat()
        if current_run["killed"]:
            finalize_run(run_id, finished, "killed", "Killed from the Activity tab (Kill all jobs).", {}, {})
            return
        result_path = run_result_path(run_id)
        if result_path.exists():
            data = json.loads(result_path.read_text())
            stats = data.get("stats", {})
            per_host = build_per_host(data.get("host_events", {}), stats)
            overall_status = "failed" if any(
                s.get("failures", 0) > 0 or s.get("unreachable", 0) > 0 for s in stats.values()
            ) else "success"
            error = None
        else:
            stats, per_host = {}, {}
            overall_status = "error"
            error = run_log_path(run_id).read_text()[-4000:] if run_log_path(run_id).exists() else "No output produced."

        finalize_run(run_id, finished, overall_status, error, stats, per_host)
    finally:
        current_run.update(proc=None, run_id=None)
        run_lock.release()


def _kill_group(pid: int) -> None:
    """SIGTERM a process group, SIGKILL whatever is left after 5 s."""
    try:
        pgid = os.getpgid(pid)
    except ProcessLookupError:
        return
    if pgid == os.getpgid(0):  # never the GUI itself
        os.kill(pid, signal.SIGKILL)
        return
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 0)):
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            return
        for _ in range(wait * 10):
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return
            threading.Event().wait(0.1)


_JOB_RE = re.compile(r"(^|/)(ansible-playbook|ansible|packer)( |$)")


def _stray_jobs() -> list[dict]:
    """ansible / ansible-playbook / packer processes in this container that
    aren't the GUI's run - e.g. started by hand with docker exec. Only the
    top one of each process group (the rest go with it)."""
    me, groups = os.getpgid(0), {}
    gui_run = current_run["proc"].pid if current_run["proc"] else None
    for p in pathlib.Path("/proc").glob("[0-9]*"):
        try:
            args = (p / "cmdline").read_bytes().split(b"\0")
            pid = int(p.name)
            pgid = os.getpgid(pid)
        except (OSError, ValueError):
            continue
        line = " ".join(a.decode(errors="replace") for a in args if a)
        # python3 /usr/local/bin/ansible-playbook ... -> look at the first two words
        if pgid in (me, gui_run) or not any(_JOB_RE.search(a.decode(errors="replace")) for a in args[:2] if a):
            continue
        if pgid not in groups or pid < groups[pgid]["pid"]:
            groups[pgid] = {"pid": pid, "cmd": line[:200]}
    return list(groups.values())


@app.get("/api/jobs")
def api_jobs():
    proc = current_run["proc"]
    return {"gui_run": current_run["run_id"] if proc and proc.poll() is None else None,
            "other": _stray_jobs()}


@app.post("/api/jobs/kill_all")
def api_jobs_kill_all():
    """Stop the GUI run in progress and any other ansible/packer job in the
    container. Packer VMs it was building stay on Proxmox (template ids 9xxx)."""
    killed = []
    proc = current_run["proc"]
    if proc and proc.poll() is None:
        current_run["killed"] = True
        _kill_group(proc.pid)
        killed.append(f"GUI run #{current_run['run_id']}")
    for job in _stray_jobs():
        _kill_group(job["pid"])
        killed.append(job["cmd"])
    return {"killed": killed}


def _start_run(cmd: list[str], hosts: list[str], extra_vars: dict, timeout: int = 1800) -> int:
    """Common run-launching machinery, shared by every playbook the GUI can
    trigger: acquire the single run_lock, record the run, wire up gui_stream,
    and kick it off in a background thread. Releases the lock itself on
    failure to start; _execute_run releases it on completion."""
    if not run_lock.acquire(blocking=False):
        raise HTTPException(409, "A run is already in progress. Wait for it to finish.")

    try:
        started = datetime.now(timezone.utc).isoformat()
        run_id = start_run_record(started, hosts, extra_vars)

        log_path = run_log_path(run_id)
        log_path.write_text("")

        env = os.environ.copy()
        env["ANSIBLE_STDOUT_CALLBACK"] = "gui_stream"
        env["ANSIBLE_CALLBACK_PLUGINS"] = str(CALLBACK_PLUGINS_DIR)
        env["GUI_LOG_PATH"] = str(log_path)
        env["GUI_RESULT_PATH"] = str(run_result_path(run_id))
        env.setdefault("HOME", "/tmp")
        env.setdefault("ANSIBLE_LOCAL_TEMP", "/tmp/.ansible/tmp")

        threading.Thread(target=_execute_run, args=(run_id, cmd, env, timeout), daemon=True).start()
        return run_id
    except Exception:
        run_lock.release()
        raise


@app.post("/api/run")
def api_run(body: RunIn):
    if not has_vault_pass():
        raise HTTPException(400, "No vault password file on the server - cannot authenticate to hosts.")
    extra_vars = build_extra_vars(body)
    cmd = ["ansible-playbook", INSTALL_PLAYBOOK]
    if body.hosts:
        cmd += ["--limit", ",".join(body.hosts)]
    if extra_vars:
        cmd += ["-e", json.dumps(extra_vars)]
    cmd += vault_password_args()
    run_id = _start_run(cmd, body.hosts, extra_vars)
    return {"run_id": run_id, "status": "running"}


CIS_PLAYBOOK = "playbooks/cis_hardening.yml"

# Single source of truth for every CIS profile the GUI (and run.sh --cis-os)
# can target. Verified live against each role's actual installed source
# (tags, section numbers/names, section-var naming and padding, and the
# ansible_remediation/create_gpos mode defaults) - see the commit message
# for how this was derived. section_width is passed to str.zfill() to build
# the right var name for each role (e.g. "1" -> "1" for Windows-11-CIS,
# "1" -> "01" for the rest).
CIS_PROFILES = {
    "windows11": {
        "label": "Windows 11",
        "role": "Windows-11-CIS",
        "var_prefix": "win11cis",
        "section_width": 1,
        "control_glob": "tasks/section_{n}/*.yml",
        "levels": [
            {"id": "1", "label": "Level 1 (corporate/enterprise)",
             "tags": ["level1-corporate-enterprise-environment", "level1-bitlocker"]},
            {"id": "2", "label": "Level 2 (high security)",
             "tags": ["level2-high-security-sensitive-data-environment", "level2-bitlocker"]},
        ],
        "sections": [
            {"id": "1", "label": "Account Policies"},
            {"id": "2", "label": "Local Policies"},
            {"id": "5", "label": "System Services"},
            {"id": "9", "label": "Windows Defender Firewall"},
            {"id": "17", "label": "Advanced Audit Policy Configuration"},
            {"id": "18", "label": "Administrative Templates (Computer)"},
            {"id": "19", "label": "Administrative Templates (User)"},
        ],
    },
}

# Windows 11 Home / personal laptop: same role, Level 1 without the BitLocker controls (no BitLocker
# on Home; on a laptop its startup-authentication settings can stop it booting without a PIN) and
# without the controls that broke the XPS (cis_personal_pc in playbooks/cis_hardening.yml:
# Microsoft-account sign-in, OneDrive/Outlook, NAS access).
CIS_PROFILES["windows11home"] = {
    **CIS_PROFILES["windows11"],
    "label": "Windows 11 Home / personal laptop (like the XPS)",
    "levels": [{"id": "1", "label": "Level 1 - personal PC / laptop", "tags": ["level1-corporate-enterprise-environment"]}],
    "extra_vars": {"cis_personal_pc": True},
}

_SERVER_LEVELS = [
    {"id": "1-dc", "label": "Level 1 - Domain Controller", "tags": ["level1-domaincontroller"]},
    {"id": "1-member", "label": "Level 1 - Domain Member", "tags": ["level1-domainmember"]},
    {"id": "1-standalone", "label": "Level 1 - Member Server", "tags": ["level1-memberserver"]},
    {"id": "2-dc", "label": "Level 2 - Domain Controller", "tags": ["level2-domaincontroller"]},
    {"id": "2-standalone", "label": "Level 2 - Member Server", "tags": ["level2-memberserver"]},
]
_SERVER_SECTIONS = CIS_PROFILES["windows11"]["sections"]  # same 7 section numbers/names on every role

for _key, _label, _role, _prefix, _glob in [
    # 2019/2022: flat, zero-padded files nested under ansible_hardening/
    # (the older, GPO-capable role layout). 2025: same unpadded section_N/
    # folder layout as Windows-11-CIS (the newer, simpler role layout) -
    # despite that, its *variables* are still zero-padded like 2019/2022
    # (section_width below), only the file path differs.
    ("windows2019", "Windows Server 2019", "Windows-2019-CIS", "win19cis", "tasks/ansible_hardening/section{nn}*.yml"),
    ("windows2022", "Windows Server 2022", "Windows-2022-CIS", "win22cis", "tasks/ansible_hardening/section{nn}*.yml"),
    ("windows2025", "Windows Server 2025", "Windows-2025-CIS", "win25cis", "tasks/section_{n}/*.yml"),
]:
    CIS_PROFILES[_key] = {
        "label": _label,
        "role": _role,
        "var_prefix": _prefix,
        "section_width": 2,
        "control_glob": _glob,
        "levels": _SERVER_LEVELS,
        "sections": _SERVER_SECTIONS,
    }


# Linux: ansible-lockdown roles, playbooks/cis_hardening_linux.yml. Verified
# against each role's source (October 2026): the same 7 sections everywhere,
# <prefix>_section1..7 unpadded, controls in tasks/section_N/*.yml, and each
# control tagged with its own level only - so a Level 2 run asks for both.
# Ubuntu 26.04: no role yet (ansible-lockdown/UBUNTU26-CIS was empty).
CIS_LINUX_PLAYBOOK = "playbooks/cis_hardening_linux.yml"
_LINUX_LEVELS = [
    {"id": "1-server", "label": "Level 1 - Server", "tags": ["level1-server"]},
    {"id": "2-server", "label": "Level 2 - Server", "tags": ["level1-server", "level2-server"]},
    {"id": "1-workstation", "label": "Level 1 - Workstation (desktop)", "tags": ["level1-workstation"]},
    {"id": "2-workstation", "label": "Level 2 - Workstation (desktop)",
     "tags": ["level1-workstation", "level2-workstation"]},
]
_LINUX_SECTIONS = [
    {"id": "1", "label": "Initial Setup"},
    {"id": "2", "label": "Services"},
    {"id": "3", "label": "Network"},
    # Off by default in cis_hardening_linux.yml (default-deny inbound would
    # cut off host-networked services); only applied when picked here.
    {"id": "4", "label": "Host Based Firewall (off unless selected)"},
    {"id": "5", "label": "Access Control"},
    {"id": "6", "label": "Logging and Auditing"},
    {"id": "7", "label": "System Maintenance"},
]
for _key, _label, _role, _prefix in [
    ("ubuntu2404", "Ubuntu 24.04", "UBUNTU24-CIS", "ubtu24cis"),
    ("ubuntu2204", "Ubuntu 22.04", "UBUNTU22-CIS", "ubtu22cis"),
    ("rocky10", "Rocky / RHEL / Alma 10", "RHEL10-CIS", "rhel10cis"),
    ("rocky9", "Rocky / RHEL / Alma 9", "RHEL9-CIS", "rhel9cis"),
    ("rocky8", "Rocky / RHEL / Alma 8", "RHEL8-CIS", "rhel8cis"),
    ("debian13", "Debian 13", "DEBIAN13-CIS", "deb13cis"),
    ("debian12", "Debian 12", "DEBIAN12-CIS", "deb12cis"),
    ("debian11", "Debian 11", "DEBIAN11-CIS", "deb11cis"),
]:
    CIS_PROFILES[_key] = {
        "label": _label,
        "role": _role,
        "var_prefix": _prefix,
        "section_width": 1,
        "control_glob": "tasks/section_{n}/*.yml",
        "levels": _LINUX_LEVELS,
        "sections": _LINUX_SECTIONS,
        "playbook": CIS_LINUX_PLAYBOOK,
    }


class CisRunIn(BaseModel):
    hosts: list[str] = []
    os: str = "windows11"  # key into CIS_PROFILES
    cis_level: str = "1"  # a level "id" from that profile's levels list
    mode: str = "all"  # "all" or "sections"
    sections: list[str] = []  # section ids to include when mode == "sections"
    excluded_controls: list[str] = []  # individual control ids (e.g. "2.3.1.1") to turn off
    audit_only: bool = False


@app.get("/api/cis/options")
def api_cis_options():
    return CIS_PROFILES


ROLES_DIR = pathlib.Path("/usr/share/ansible/roles")
# Matches a control's own top-level task name, e.g.
# `name: "2.3.1.1 | PATCH | Ensure ... accounts"` - deliberately requires
# PATCH/AUDIT/MANUAL after the id so it doesn't also match the nested
# `"2.3.1.1 | PATCH | ... | Set Variable."` sub-tasks some controls have
# (those share the same id, so dedup below would collapse them anyway, but
# this keeps the FIRST/outer, cleanly-titled match rather than risking the
# inner one winning first for some entry).
_CONTROL_NAME_RE = re.compile(r'name:\s*"(\d+(?:\.\d+){1,})\s*\|\s*(?:PATCH|AUDIT|MANUAL)\s*\|\s*(.+?)"', re.IGNORECASE)


@functools.lru_cache(maxsize=None)
def _discover_controls(role: str, control_glob: str, section_id: str, section_width: int) -> list[dict]:
    """Individual CIS control IDs/titles for one section, parsed straight out
    of the role's own installed task files (there are ~200+ per role across
    all sections - no hardcoded list here, ever). Cached: these are read-only
    files baked into the image, stable for the process lifetime."""
    pattern = control_glob.format(n=section_id, nn=section_id.zfill(section_width))
    seen: dict[str, str] = {}
    for path in sorted(ROLES_DIR.glob(f"{role}/{pattern}")):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in _CONTROL_NAME_RE.finditer(text):
            control_id, title = m.group(1), m.group(2).strip()
            if control_id.split(".")[0] != section_id:
                continue  # e.g. section_18's files also define 19.x helper tasks in places
            seen.setdefault(control_id, title)
    return [{"id": cid, "label": seen[cid]} for cid in sorted(seen, key=lambda s: [int(p) for p in s.split(".")])]


@app.get("/api/cis/bundles")
def api_cis_bundles():
    """The offline bundles the CIS tab offers: Linux (Ansible role, .tar.gz) and Windows
    (HardeningKitty, .zip)."""
    from gui import cis_bundle_windows
    out = []
    for key, p in CIS_PROFILES.items():
        if p.get("playbook") == CIS_LINUX_PLAYBOOK:
            out.append({"key": key, "label": p["label"], "engine": f"{p['role']} (Ansible)", "file": f"cis-{key}.tar.gz",
                        "levels": [lv["id"] for lv in p["levels"]]})
        elif key in cis_bundle_windows.PROFILES:
            out.append({"key": key, "label": p["label"], "engine": "HardeningKitty (PowerShell)", "file": f"cis-{key}.zip",
                        "levels": list(cis_bundle_windows.PROFILES[key][2])})
    return out


@app.get("/api/cis/bundle/{os_key}")
def api_cis_bundle(os_key: str):
    """Standalone CIS bundle, to run on a machine without this runner. Linux: the Ansible role,
    collections, offline audit, install-ansible.sh, run-cis.sh (gui/cis_bundle.py). Windows:
    HardeningKitty with filtered CIS lists and run-cis.ps1 (gui/cis_bundle_windows.py)."""
    from gui import cis_bundle, cis_bundle_windows
    profile = CIS_PROFILES.get(os_key)
    try:
        if profile and profile.get("playbook") == CIS_LINUX_PLAYBOOK:
            path = cis_bundle.build(os_key, profile, BASE / CIS_LINUX_PLAYBOOK, DATA_DIR / "cis-bundles")
            return FileResponse(path, media_type="application/gzip", filename=path.name)
        if profile and os_key in cis_bundle_windows.PROFILES:
            path = cis_bundle_windows.build(os_key, profile["label"], DATA_DIR / "cis-bundles")
            return FileResponse(path, media_type="application/zip", filename=path.name)
    except Exception as e:
        raise HTTPException(500, f"Could not build the bundle: {e}")
    raise HTTPException(404, f"No offline bundle for '{os_key}'.")


@app.get("/api/cis/controls")
def api_cis_controls(os: str, section: str):
    profile = CIS_PROFILES.get(os)
    if not profile:
        raise HTTPException(400, f"Unknown OS '{os}'.")
    if not any(s["id"] == section for s in profile["sections"]):
        raise HTTPException(400, f"Unknown section '{section}' for {os}.")
    return _discover_controls(profile["role"], profile["control_glob"], section, profile["section_width"])


@app.post("/api/cis/run")
def api_cis_run(body: CisRunIn):
    # cis_hardening.yml applies real security-setting changes (see its own
    # header comment) - a fundamentally different, higher-stakes operation
    # than install_software.yml. Level/section selection is via --tags and
    # per-section booleans on the ansible-lockdown role, not plain vars.
    if not has_vault_pass():
        raise HTTPException(400, "No vault password file on the server - cannot authenticate to hosts.")
    profile = CIS_PROFILES.get(body.os)
    if not profile:
        raise HTTPException(400, f"Unknown OS '{body.os}'.")
    level = next((entry for entry in profile["levels"] if entry["id"] == body.cis_level), None)
    if not level:
        raise HTTPException(400, f"Unknown level '{body.cis_level}' for {body.os}.")

    extra_vars: dict = {"cis_role": profile["role"]}
    extra_vars.update(profile.get("extra_vars", {}))   # e.g. cis_personal_pc for Windows 11 Home
    if body.mode == "sections":
        if not body.sections:
            raise HTTPException(400, "Select at least one section, or switch to 'All'.")
        for section in profile["sections"]:
            var = f"{profile['var_prefix']}_section{section['id'].zfill(profile['section_width'])}"
            extra_vars[var] = section["id"] in body.sections
    for control_id in body.excluded_controls:
        # Only override the ones explicitly unchecked - everything else keeps
        # the role's own default (on), so this stays small regardless of how
        # many hundred controls a section actually has.
        extra_vars[f"{profile['var_prefix']}_rule_{control_id.replace('.', '_')}"] = False
    tags = list(level["tags"])
    if body.audit_only:
        extra_vars.update({"audit_only": True, "setup_audit": True, "run_audit": True})
    if profile.get("playbook") == CIS_LINUX_PLAYBOOK:
        # The Linux roles audit the levels switched on in <prefix>_level_1/_2
        # (both on by default), not the --tags - so match the chosen level.
        extra_vars[f"{profile['var_prefix']}_level_1"] = True
        extra_vars[f"{profile['var_prefix']}_level_2"] = body.cis_level.startswith("2")
        if body.audit_only:
            # Their audit, and the audit_only stop before any remediation,
            # live in tasks tagged only run_audit. Filtered to the level's
            # tags alone, both were skipped and an "audit only" run hardened
            # the host for real (130 changes on a Rocky 10 test host, confirmed).
            tags.append("run_audit")

    cmd = ["ansible-playbook", profile.get("playbook", CIS_PLAYBOOK), "--tags", ",".join(tags)]
    if body.hosts:
        cmd += ["--limit", ",".join(body.hosts)]
    cmd += ["-e", json.dumps(extra_vars)]
    cmd += vault_password_args()
    run_id = _start_run(cmd, body.hosts, {**extra_vars, "cis_level": body.cis_level, "cis_os": body.os})
    return {"run_id": run_id, "status": "running"}


@app.get("/api/run/{run_id}/log")
def api_run_log(run_id: int):
    conn = db_connect()
    row = conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Run not found.")
    log_path = run_log_path(run_id)
    text = log_path.read_text() if log_path.exists() else ""
    return {"log": text, "status": row[0], "done": row[0] != "running"}


@app.get("/api/run/{run_id}")
def api_run_status(run_id: int):
    conn = db_connect()
    conn.row_factory = sqlite3.Row
    r = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if not r:
        conn.close()
        raise HTTPException(404, "Run not found.")
    results = conn.execute(
        "SELECT host, package, status FROM run_results WHERE run_id = ?", (run_id,)
    ).fetchall()
    conn.close()
    by_host: dict[str, list] = {}
    for row in results:
        by_host.setdefault(row["host"], []).append({"package": row["package"], "status": row["status"]})
    return {"run_id": r["id"], "status": r["status"], "error": r["error"], "hosts": by_host}


@app.get("/api/history")
def api_history(limit: int = 20):
    conn = db_connect()
    conn.row_factory = sqlite3.Row
    runs = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in runs:
        results = conn.execute(
            "SELECT host, package, status FROM run_results WHERE run_id = ?", (r["id"],)
        ).fetchall()
        by_host: dict[str, list] = {}
        for row in results:
            by_host.setdefault(row["host"], []).append({"package": row["package"], "status": row["status"]})
        out.append({
            "id": r["id"],
            "started_at": r["started_at"],
            "finished_at": r["finished_at"],
            "hosts": json.loads(r["hosts"]),
            "params": json.loads(r["params"]),
            "status": r["status"],
            "error": r["error"],
            "results": by_host,
        })
    conn.close()
    return out


# ---------------------------------------------------------------------------
# Windows images: Packer build on Proxmox (image_build.yml), capture to WIM
# (image_capture.yml), deployed by the pxe container. Settings live in
# inventory/image.yml - shared Proxmox/PXE keys plus one profile per image
# under `images:` - and vault_proxmox_token_secret (group vault).
# ---------------------------------------------------------------------------
IMAGE_SETTINGS = INVENTORY_DIR / "image.yml"
PXE_DATA = pathlib.Path("/ansible/pxe")
IMAGE_BUILD_PLAYBOOK = "playbooks/image_build.yml"
IMAGE_CAPTURE_PLAYBOOK = "playbooks/image_capture.yml"
IMAGE_PUBLISH_LINUX_PLAYBOOK = "playbooks/image_publish_linux.yml"
IMAGE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,30}$")

# Keys the GUI may edit, with their type. Anything else in image.yml is left
# alone (and editable by hand).
IMAGE_SETTING_TYPES = {
    "proxmox_api_url": str, "proxmox_token_id": str, "proxmox_validate_certs": bool,
    "proxmox_node": str, "proxmox_storage_pool": str, "proxmox_iso_storage": str,
    "proxmox_bridge": str, "image_capture_vmid": int, "image_capture_full_clone": bool,
    "image_cores": int, "image_memory": int, "image_timezone": str, "image_locale": str,
    "pxe_server_ip": str, "pxe_http_port": int,
}
IMAGE_PROFILE_TYPES = {
    "os": str, "label": str, "iso": str, "edition": str, "product_key": str,
    "template_vmid": int, "template_name": str, "disk_size": str,
}
IMAGE_SETTINGS_HEADER = """---
# Windows image build/capture settings (playbooks/image_build.yml,
# playbooks/image_capture.yml). Managed by the GUI's "Windows Image" tab,
# which rewrites this file - comments other than this header aren't kept.
# The Proxmox API token SECRET is not here: it's vault_proxmox_token_secret
# in group_vars/windows/vault.yml (also set from that tab).
#
# Proxmox token ansible@pam!ansible: user "ansible" in the pam realm (a Linux
# user of that name must exist on the node), Administrator role on "/", and
# its token "ansible" with Privilege Separation unchecked so it inherits that.
"""


def _coerce(kind, value):
    if kind is bool:
        return str(value).lower() in ("1", "true", "yes", "on")
    return kind(value)


def load_image_settings() -> dict:
    if not IMAGE_SETTINGS.exists():
        return {}
    return yaml.safe_load(IMAGE_SETTINGS.read_text()) or {}


def save_image_settings(updates: dict, image_id: Optional[str] = None, profile: Optional[dict] = None) -> None:
    data = load_image_settings()
    data.update(updates)
    if image_id:
        data.setdefault("images", {}).setdefault(image_id, {}).update(profile or {})
    images = data.pop("images", {})
    body = yaml.safe_dump(data, default_flow_style=False, sort_keys=False, width=1000)
    body += yaml.safe_dump({"images": images}, default_flow_style=False, sort_keys=False, width=1000)
    IMAGE_SETTINGS.write_text(IMAGE_SETTINGS_HEADER + body)


def proxmox_get(settings: dict, secret: str, path: str):
    resp = requests.get(
        f"{settings['proxmox_api_url'].rstrip('/')}{path}",
        headers={"Authorization": f"PVEAPIToken={settings['proxmox_token_id']}={secret}"},
        verify=bool(settings.get("proxmox_validate_certs", False)),
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()["data"]


def proxmox_secret() -> str:
    return (read_vault(GROUP_VAULT).get("vault_proxmox_token_secret") or "") if has_vault_pass() else ""


def _wim_status(image_id: str) -> dict:
    wim = PXE_DATA / "images" / f"{image_id}.wim"
    if not wim.exists():
        return {"exists": False, "size_gb": None, "modified": None}
    st = wim.stat()
    return {
        "exists": True,
        "size_gb": round(st.st_size / 1073741824, 1),
        "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
    }


@app.get("/api/image/status")
def api_image_status():
    settings = load_image_settings()
    pxe_up = False
    try:
        pxe_up = requests.get(
            f"http://{settings.get('pxe_server_ip')}:{settings.get('pxe_http_port', 8092)}/boot.ipxe", timeout=2
        ).ok
    except requests.RequestException:
        pass
    images = settings.get("images", {})
    return {
        "settings": {k: v for k, v in settings.items() if k != "images"},
        "images": {
            i: {**p, "wim": _wim_status(i)} if p.get("os", "windows") != "linux"
            # image_publish_linux.yml writes the marker last (older Rocky
            # publishes predate it: their kernel + kickstart count too).
            else {**p, "published": (PXE_DATA / "linux" / i / ".published").exists()
                  or ((PXE_DATA / "linux" / i / "images" / "pxeboot" / "vmlinuz").exists()
                      and (PXE_DATA / "ks" / f"{i}.ks").exists())}
            for i, p in images.items()
        },
        "token_set": bool(proxmox_secret()),
        "iso_copies": sorted(p.name for p in (PXE_DATA / "iso").glob("*.[iI][sS][oO]")) if (PXE_DATA / "iso").exists() else [],
        "winpe_ready": (PXE_DATA / "winpe" / "sources" / "boot.wim").exists(),
        "pxe_running": pxe_up,
    }


class ImageSettingsIn(BaseModel):
    settings: dict = {}
    image_id: Optional[str] = None
    profile: dict = {}
    proxmox_token_secret: Optional[str] = None


@app.post("/api/image/settings")
def api_image_settings(body: ImageSettingsIn):
    updates, profile = {}, {}
    try:
        for key, value in body.settings.items():
            if key not in IMAGE_SETTING_TYPES:
                raise HTTPException(400, f"Unknown setting '{key}'.")
            updates[key] = _coerce(IMAGE_SETTING_TYPES[key], value)
        for key, value in body.profile.items():
            if key not in IMAGE_PROFILE_TYPES:
                raise HTTPException(400, f"Unknown image setting '{key}'.")
            profile[key] = _coerce(IMAGE_PROFILE_TYPES[key], value)
    except (TypeError, ValueError):
        raise HTTPException(400, "Invalid value in settings.")
    if body.image_id and not IMAGE_ID_RE.match(body.image_id):
        raise HTTPException(400, "Image id: lower-case letters, digits, '-' and '_' only.")
    if updates or profile:
        save_image_settings(updates, body.image_id, profile)
    if body.proxmox_token_secret:
        if not has_vault_pass():
            raise HTTPException(400, "No vault password file on the server.")
        data = read_vault(GROUP_VAULT)
        data["vault_proxmox_token_secret"] = body.proxmox_token_secret
        write_vault(GROUP_VAULT, data)
    return {"ok": True}


@app.get("/api/image/proxmox")
def api_image_proxmox():
    """Connection test + the choices for the settings form: nodes, and on the
    configured node its storages, bridges and ISOs."""
    settings = load_image_settings()
    secret = proxmox_secret()
    if not secret:
        raise HTTPException(400, "Save the Proxmox API token secret first.")
    try:
        nodes = [n["node"] for n in proxmox_get(settings, secret, "/nodes")]
        node = settings.get("proxmox_node")
        if node not in nodes:
            return {"nodes": nodes, "storages": [], "bridges": [], "isos": [],
                    "warning": f"Node '{node}' not found - pick one and save."}
        storages = proxmox_get(settings, secret, f"/nodes/{node}/storage?enabled=1")
        bridges = [n["iface"] for n in proxmox_get(settings, secret, f"/nodes/{node}/network?type=any_bridge")]
        isos = []
        for s in storages:
            if "iso" in s.get("content", ""):
                isos += [c["volid"] for c in proxmox_get(settings, secret, f"/nodes/{node}/storage/{s['storage']}/content?content=iso")]
        return {
            "nodes": nodes,
            "storages": [{"name": s["storage"], "content": s.get("content", "")} for s in storages],
            "bridges": sorted(bridges),
            "isos": sorted(isos),
        }
    except requests.RequestException as e:
        raise HTTPException(502, f"Proxmox API error: {e}")


class ImageRunIn(BaseModel):
    image_id: str


SNIFF_PLAYBOOK = "playbooks/proxmox_sniff.yml"
_IP_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


class SniffIn(BaseModel):
    vmid: int  # capture VM (gets the extra NIC); pre-filled from defaults.json (site.sniff_vmid)
    vm_host: str = ""  # its address in the inventory (linux group); pre-filled from defaults.json
    source_bridge: str = "vmbr0"  # bridge on its node whose traffic is mirrored
    mode: str = "uplink"  # uplink | ports - see playbooks/proxmox_sniff.yml
    exclude_hosts: list[str] = []  # never mirrored (e.g. the NAS's iSCSI); pre-filled from defaults.json
    state: str = "present"  # present | absent


@app.post("/api/sniff")
def api_sniff(body: SniffIn):
    if not has_vault_pass():
        raise HTTPException(400, "No vault password file on the server.")
    if body.mode not in ("uplink", "ports") or body.state not in ("present", "absent"):
        raise HTTPException(400, "Mode must be uplink or ports, state present or absent.")
    if not (_IP_RE.match(body.vm_host) or HOST_NAME_RE.match(body.vm_host)) \
            or not re.match(r"^[A-Za-z0-9_.-]{1,15}$", body.source_bridge) \
            or not all(_IP_RE.match(h) for h in body.exclude_hosts):
        raise HTTPException(400, "Invalid VM address, bridge name or excluded address.")
    extra_vars = {"sniff_vmid": body.vmid, "sniff_vm_host": body.vm_host, "sniff_source_bridge": body.source_bridge,
                  "sniff_mode": body.mode, "sniff_exclude_hosts": body.exclude_hosts, "sniff_state": body.state}
    cmd = ["ansible-playbook", SNIFF_PLAYBOOK, "-e", json.dumps(extra_vars)] + vault_password_args()
    run_id = _start_run(cmd, ["localhost"], {"sniff": body.state, **extra_vars}, timeout=1800)
    return {"run_id": run_id, "status": "running"}


VPN_PLAYBOOK = "playbooks/opnsense_pia.yml"
_CIDR_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$")


class VpnIn(BaseModel):
    firewall: str = ""  # OPNsense, an "ssh" host with a root login; pre-filled from defaults.json
    login_host: str = "privateinternetaccess.com"  # "web" host holding the PIA login
    region: str = "ca_toronto"
    instance: str = "toronto"
    wg_port: int = 51815
    hosts: list[str] = []
    bypass: list[str] = ["192.168.0.0/16", "172.16.0.0/12", "100.64.0.0/10"]
    killswitch: bool = True
    dns: bool = True
    state: str = "present"  # present | absent


@app.post("/api/vpn")
def api_vpn(body: VpnIn):
    """PIA WireGuard on OPNsense for the chosen hosts - playbooks/opnsense_pia.yml."""
    if not has_vault_pass():
        raise HTTPException(400, "No vault password file on the server.")
    if body.state not in ("present", "absent"):
        raise HTTPException(400, "State must be present or absent.")
    if host_os(body.firewall) != "ssh":
        raise HTTPException(400, f"{body.firewall} isn't an 'SSH only' host - add it on the Hosts tab with its root login.")
    if host_os(body.login_host) != "web":
        raise HTTPException(400, f"{body.login_host} isn't a 'Web login' host - add the PIA login on the Hosts tab.")
    if not re.match(r"^[a-z0-9_]{2,40}$", body.region) or not re.match(r"^[a-z0-9]{1,12}$", body.instance) \
            or not 1024 < body.wg_port < 65536:
        raise HTTPException(400, "Region id (e.g. ca_toronto), tunnel name (short, lowercase) or port is invalid.")
    if (body.state == "present" and not body.hosts) or not all(_IP_RE.match(h) for h in body.hosts) \
            or not all(_CIDR_RE.match(n) for n in body.bypass):
        raise HTTPException(400, "Hosts must be IPv4 addresses (at least one) and bypass networks CIDRs.")
    extra_vars = {"pia_opnsense": body.firewall, "pia_login_host": body.login_host, "pia_region": body.region,
                  "pia_instance": body.instance, "pia_wg_port": body.wg_port, "pia_hosts": body.hosts,
                  "pia_bypass": body.bypass, "pia_killswitch": body.killswitch, "pia_dns": body.dns,
                  "pia_state": body.state}
    cmd = ["ansible-playbook", VPN_PLAYBOOK, "-e", json.dumps(extra_vars)] + vault_password_args()
    run_id = _start_run(cmd, [body.firewall], {"vpn": body.state, **extra_vars}, timeout=1200)
    return {"run_id": run_id, "status": "running"}


def _start_image_run(playbook: str, body: ImageRunIn, action: str, timeout: int) -> dict:
    if not has_vault_pass():
        raise HTTPException(400, "No vault password file on the server.")
    if body.image_id not in load_image_settings().get("images", {}):
        raise HTTPException(400, f"Unknown image '{body.image_id}'.")
    cmd = ["ansible-playbook", playbook, "-e", json.dumps({"image_id": body.image_id})] + vault_password_args()
    run_id = _start_run(cmd, ["localhost"], {"image": action, "image_id": body.image_id}, timeout=timeout)
    return {"run_id": run_id, "status": "running"}


@app.post("/api/image/build")
def api_image_build(body: ImageRunIn):
    return _start_image_run(IMAGE_BUILD_PLAYBOOK, body, "build", 5 * 3600)


@app.post("/api/image/capture")
def api_image_capture(body: ImageRunIn):
    # Linux images aren't captured - "capture" publishes their installer tree
    # and kickstart to the PXE server instead (image_publish_linux.yml).
    if load_image_settings().get("images", {}).get(body.image_id, {}).get("os") == "linux":
        return _start_image_run(IMAGE_PUBLISH_LINUX_PLAYBOOK, body, "publish", 3600)
    return _start_image_run(IMAGE_CAPTURE_PLAYBOOK, body, "capture", 3 * 3600)


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/favicon.svg")
@app.get("/favicon.ico")  # browsers ask for this one on their own
def favicon():
    return FileResponse(str(STATIC_DIR / "favicon.svg"), media_type="image/svg+xml",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/")
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))
