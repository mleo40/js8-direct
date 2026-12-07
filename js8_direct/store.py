"""Saved state: contacts, groups, messages and settings (SQLite)."""
import os
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
  call TEXT PRIMARY KEY, label TEXT DEFAULT '', grid TEXT,
  grid_typed INTEGER DEFAULT 0, last_heard REAL, snr INTEGER);
CREATE TABLE IF NOT EXISTS groups (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, conv TEXT, direction TEXT, sender TEXT,
  text TEXT, utc REAL, snr INTEGER, status TEXT DEFAULT '', heard_by TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS messages_conv ON messages(conv, utc);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS reads (conv TEXT PRIMARY KEY, utc REAL);
CREATE TABLE IF NOT EXISTS links (
  hearer TEXT, heard TEXT, snr INTEGER, utc REAL, how TEXT,
  PRIMARY KEY (hearer, heard));
"""

DEFAULTS = {"hb_interval": "30", "reply_mode": "contacts", "api_port": "2443"}


class Store:
    def __init__(self, path=None, profile=""):
        if path is None:
            base = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
            folder = os.path.join(base, "js8-direct" + ("-" + profile if profile else ""))
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, "js8-direct.db")
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        cols = [r[1] for r in self.db.execute("PRAGMA table_info(messages)")]
        if "via" not in cols:
            self.db.execute("ALTER TABLE messages ADD COLUMN via TEXT DEFAULT ''")
        if self.get("reads_init") is None:
            # first run with saved read times: count older messages as read
            self.db.execute("INSERT OR IGNORE INTO reads SELECT DISTINCT conv, ? FROM messages",
                            (time.time(),))
            self.put("reads_init", "1")
        self.db.commit()

    # settings
    def get(self, key):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else DEFAULTS.get(key)

    def put(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, str(value)))
        self.db.commit()

    # contacts
    def contacts(self):
        return self.db.execute("SELECT * FROM contacts ORDER BY call").fetchall()

    def contact(self, call):
        return self.db.execute("SELECT * FROM contacts WHERE call=?", (call,)).fetchone()

    def add_contact(self, call, label="", grid=None):
        self.db.execute(
            "INSERT OR IGNORE INTO contacts(call,label,grid,grid_typed) VALUES (?,?,?,?)",
            (call, label, grid, 1 if grid else 0))
        self.db.commit()

    def remove_contact(self, call, delete_history):
        self.db.execute("DELETE FROM contacts WHERE call=?", (call,))
        self.db.execute("DELETE FROM links WHERE hearer=? OR heard=?", (call, call))
        if delete_history:
            self.db.execute("DELETE FROM messages WHERE conv=?", (call,))
        self.db.commit()

    def heard(self, call, snr=None, grid=None, when=None):
        """Update last heard; returns True if anything changed."""
        c = self.contact(call)
        if not c:
            return False
        if snr is not None and snr <= -60:
            snr = None  # JS8Call's "no reading" placeholder (-64)
        self.db.execute("UPDATE contacts SET last_heard=MAX(COALESCE(last_heard,0),?), "
                        "snr=COALESCE(?,snr) WHERE call=?", (when or time.time(), snr, call))
        if grid and not c["grid_typed"]:
            old = c["grid"] or ""
            # keep the more precise grid unless the square changed
            if not old or len(grid) >= len(old) or not old.startswith(grid[:4]):
                self.db.execute("UPDATE contacts SET grid=? WHERE call=?", (grid, call))
        self.db.commit()
        return True

    # who hears whom (latest report per pair and direction)
    def links(self):
        return self.db.execute("SELECT * FROM links").fetchall()

    def put_link(self, hearer, heard, snr, utc, how):
        self.db.execute("INSERT OR REPLACE INTO links VALUES (?,?,?,?,?)",
                        (hearer, heard, snr, utc, how))
        self.db.commit()

    # groups
    def groups(self):
        return [r["name"] for r in self.db.execute("SELECT name FROM groups ORDER BY name")]

    def add_group(self, name):
        self.db.execute("INSERT OR IGNORE INTO groups VALUES (?)", (name,))
        self.db.commit()

    def remove_group(self, name, delete_history):
        self.db.execute("DELETE FROM groups WHERE name=?", (name,))
        if delete_history:
            self.db.execute("DELETE FROM messages WHERE conv=?", (name,))
        self.db.commit()

    # messages
    def add_message(self, conv, direction, sender, text, snr=None, status="", utc=None, via=""):
        cur = self.db.execute(
            "INSERT INTO messages(conv,direction,sender,text,utc,snr,status,via) VALUES (?,?,?,?,?,?,?,?)",
            (conv, direction, sender, text, utc or time.time(), snr, status, via))
        self.db.commit()
        return cur.lastrowid

    def messages(self, conv, limit=500):
        rows = self.db.execute(
            "SELECT * FROM messages WHERE conv=? ORDER BY utc DESC LIMIT ?", (conv, limit)).fetchall()
        return list(reversed(rows))

    def set_status(self, mid, status):
        self.db.execute("UPDATE messages SET status=? WHERE id=?", (status, mid))
        self.db.commit()

    def find_left(self, conv, via, text):
        """Newest mail I left for conv at a mailbox, not yet picked up."""
        row = self.db.execute(
            "SELECT id FROM messages WHERE conv=? AND direction='out' AND via=? AND text=? "
            "AND status != 'picked up' ORDER BY utc DESC LIMIT 1", (conv, via, text)).fetchone()
        return row["id"] if row else None

    def mark_heard_by(self, conv, call, since):
        """Add call to heard_by on my latest outgoing message in conv."""
        row = self.db.execute(
            "SELECT id, heard_by FROM messages WHERE conv=? AND direction='out' AND utc>=? "
            "ORDER BY utc DESC LIMIT 1", (conv, since)).fetchone()
        if not row:
            return None
        names = [n for n in row["heard_by"].split(",") if n]
        if call not in names:
            names.append(call)
            self.db.execute("UPDATE messages SET heard_by=? WHERE id=?", (",".join(names), row["id"]))
            self.db.commit()
        return row["id"]

    def last_read(self, conv):
        row = self.db.execute("SELECT utc FROM reads WHERE conv=?", (conv,)).fetchone()
        return row["utc"] if row else 0

    def mark_read(self, conv, when=None):
        self.db.execute("INSERT OR REPLACE INTO reads VALUES (?,?)", (conv, when or time.time()))
        self.db.commit()

    def unread_since(self, conv, since):
        return self.db.execute(
            "SELECT COUNT(*) FROM messages WHERE conv=? AND direction='in' AND utc>?",
            (conv, since)).fetchone()[0]

    def search(self, text):
        return self.db.execute(
            "SELECT * FROM messages WHERE text LIKE ? OR sender LIKE ? ORDER BY utc DESC LIMIT 200",
            ("%" + text + "%", "%" + text + "%")).fetchall()
