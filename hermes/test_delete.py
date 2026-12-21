"""Tests of delete-user-sessions.py on an invented database. Usage: python test_delete.py

Run by install_patches.py too (which passes a directory that is not needed here).
"""
import pathlib
import sqlite3
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ME, LONGER, OTHER = "972500000001", "9725000000019", "972500000002"
DM = "agent:main:whatsapp:dm:"
SCHEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE sessions (id TEXT PRIMARY KEY, user_id TEXT, session_key TEXT, chat_id TEXT, chat_type TEXT,
                       parent_session_id TEXT);
CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT NOT NULL, content TEXT);
CREATE TABLE gateway_routing (session_key TEXT, entry_json TEXT);
CREATE TABLE session_model_usage (session_id TEXT, model TEXT);
CREATE VIRTUAL TABLE messages_fts USING fts5(content);
CREATE TRIGGER messages_fts_insert AFTER INSERT ON messages BEGIN
  INSERT INTO messages_fts(rowid, content) VALUES (new.id, new.content); END;
CREATE TRIGGER messages_fts_delete AFTER DELETE ON messages BEGIN
  DELETE FROM messages_fts WHERE rowid = old.id; END;
"""


def make(folder):
    db = folder / "state.db"
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    for sid, user, key, chat, kind, parent in [
        ("mine", ME, DM + ME, ME, "dm", None),
        ("old", ME, None, ME + "@s.whatsapp.net", "dm", None),          # from before session_key
        ("longer", LONGER, DM + LONGER, LONGER, "dm", None),            # my number is a piece of this one
        ("other", OTHER, DM + OTHER, OTHER, "dm", "mine"),
        ("group", ME, "agent:main:whatsapp:group:120363@g.us", "120363@g.us", "group", None),
        ("oldgroup", ME, None, "120363@g.us", "group", None),
    ]:
        con.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?)", (sid, user, key, chat, kind, parent))
        con.execute("INSERT INTO messages (session_id, content) VALUES (?, ?)", (sid, f"secret{sid} words"))
        con.execute("INSERT INTO session_model_usage VALUES (?, 'm')", (sid,))
        if key:
            con.execute("INSERT INTO gateway_routing VALUES (?, '{}')", (key,))
    con.commit()
    con.close()
    return db


def run(db, number):
    p = subprocess.run([sys.executable, "-X", "utf8", str(HERE / "delete-user-sessions.py"), str(db), number],
                       capture_output=True, text=True, encoding="utf-8")
    assert ME not in p.stdout + p.stderr and "secret" not in p.stdout + p.stderr
    return p.returncode


def ids(db, sql="SELECT id FROM sessions"):
    con = sqlite3.connect(db)
    try:
        return {r[0] for r in con.execute(sql)}
    finally:
        con.close()


with tempfile.TemporaryDirectory() as tmp:
    db = make(pathlib.Path(tmp))
    everyone = ids(db)
    assert run(db, "972599999999") == 2 and ids(db) == everyone          # nobody's number
    assert run(db, "12") == 1 and run(pathlib.Path(tmp) / "no.db", ME) == 1
    assert not (pathlib.Path(tmp) / "no.db").exists()

    con = sqlite3.connect(db)                                            # a failure in the middle
    con.execute("CREATE TRIGGER stop BEFORE DELETE ON sessions BEGIN SELECT RAISE(ABORT, 'stop'); END")
    con.commit(); con.close()
    assert run(db, ME) == 1
    assert ids(db) == everyone and len(ids(db, "SELECT id FROM messages")) == 6   # nothing half-deleted
    con = sqlite3.connect(db); con.execute("DROP TRIGGER stop"); con.commit(); con.close()

    assert run(db, "+" + ME) == 0
    left = {"longer", "other", "group", "oldgroup"}
    assert ids(db) == left
    assert ids(db, "SELECT session_id FROM messages") == left
    assert ids(db, "SELECT session_id FROM session_model_usage") == left
    assert DM + ME not in ids(db, "SELECT session_key FROM gateway_routing")
    assert ids(db, "SELECT parent_session_id FROM sessions") == {None}
    assert not ids(db, "SELECT rowid FROM messages_fts WHERE messages_fts MATCH 'secretmine'")
    assert run(db, ME) == 2                                              # nothing left to delete
    # no copy stays: neither another file nor bytes inside the database files
    assert {p.name for p in pathlib.Path(tmp).iterdir()} <= {"state.db", "state.db-wal", "state.db-shm"}
    assert not any(b"secretmine" in p.read_bytes() for p in pathlib.Path(tmp).iterdir())
print("    delete test ok")
