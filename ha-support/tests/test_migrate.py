"""An old 0.1 database (roles admin/tech) is migrated in place and keeps its rows."""
import os, sqlite3, sys, tempfile
from pathlib import Path
d = Path(tempfile.mkdtemp())
old = sqlite3.connect(d / "portal.db")
old.executescript("""
CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL COLLATE NOCASE, pw TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','tech')), must_change INTEGER NOT NULL DEFAULT 1,
  disabled INTEGER NOT NULL DEFAULT 0, created INTEGER, last_login INTEGER);
CREATE TABLE sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires INTEGER NOT NULL, ip TEXT);
CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT NOT NULL, contact TEXT, notes TEXT,
  peer_name TEXT UNIQUE NOT NULL, agent_token TEXT NOT NULL, setup_key_id TEXT, code_issued INTEGER, created INTEGER);
CREATE TABLE audit(id INTEGER PRIMARY KEY, at INTEGER, user TEXT, action TEXT, detail TEXT);
INSERT INTO users VALUES(1,'admin','scrypt$x$y','admin',1,0,1,NULL);
INSERT INTO users VALUES(2,'bob','scrypt$x$y','tech',0,0,1,NULL);
INSERT INTO sessions VALUES('t',1,9999999999,'x');
INSERT INTO customers VALUES(1,'A',NULL,NULL,'ha-a','tok',NULL,NULL,1);
""")
old.commit(); old.close()
os.environ["PORTAL_DATA"] = str(d)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "portal/app"))
import portal  # noqa: E402
db = portal.db()
users = [tuple(r) for r in db.execute("SELECT id, username, role, must_change FROM users ORDER BY id")]
ok = users == [(1, "admin", "admin", 1), (2, "bob", "support2", 0)]
ok &= db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
ok &= "renews" in {r[1] for r in db.execute("PRAGMA table_info(customers)")}
ok &= db.execute("SELECT peer_name FROM customers").fetchone()[0] == "ha-a"
portal.DB = None; portal.db()  # second start is a no-op
print("PASS migration keeps users, sessions, customers" if ok else f"FAIL migration {users}")
sys.exit(0 if ok else 1)
