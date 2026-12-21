#!/usr/bin/env python3
"""Delete ONE user's private conversations from the Hermes state.db, by phone number.

Stop the gateway first. What is deleted: every session that belongs to the number
(its session_key has the number as a whole part, e.g.
``agent:main:whatsapp:dm:<number>``), its messages, and the rows other tables
keep about it. The search index follows through the database's own triggers.

What is NOT deleted: messages the person wrote in a shared group session, which
belong to the whole group, and older backups (they are pruned after 14 nights).

It is all or nothing: one transaction, checked before it is committed. No copy of
the deleted conversations is left behind.

Prints counts only: never message content, and the number masked.

Exit code: 0 = deleted, 2 = no session matches the number, 1 = failed. Only 0
means that something was deleted.

Usage:
    python delete-user-sessions.py /path/to/state.db <number>
"""
import os
import re
import sqlite3
import sys


def belongs(key, number):
    """True when the number is a whole part of the key, not a piece of another number."""
    return any(part.split("@")[0].lstrip("+") == number for part in str(key or "").split(":"))


def delete(con, number):
    """Delete inside the open transaction. Returns (sessions, messages)."""
    tables = {t: {c[1] for c in con.execute(f'PRAGMA table_info("{t}")')}
              for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE '%\\_fts%' ESCAPE '\\'")}
    # Old rows have no session_key; there the chat itself says whose they are.
    owner = "COALESCE(session_key, CASE WHEN chat_type = 'dm' THEN COALESCE(chat_id, user_id) END)" \
        if {"chat_type", "chat_id", "user_id"} <= tables["sessions"] else "session_key"
    ids = [i for i, key in con.execute(f"SELECT id, {owner} FROM sessions") if belongs(key, number)]
    if not ids:
        return 0, 0
    keys = {k for (k,) in con.execute("SELECT session_key FROM sessions") if belongs(k, number)}
    con.execute("CREATE TEMP TABLE gone_ids (v PRIMARY KEY)")
    con.execute("CREATE TEMP TABLE gone_keys (v PRIMARY KEY)")
    con.executemany("INSERT INTO gone_ids VALUES (?)", [(i,) for i in ids])
    con.executemany("INSERT INTO gone_keys VALUES (?)", [(k,) for k in keys])
    messages = con.execute("DELETE FROM messages WHERE session_id IN (SELECT v FROM gone_ids)").rowcount
    for table, columns in tables.items():
        if table in ("sessions", "messages"):
            continue
        for column, gone in (("session_id", "gone_ids"), ("session_key", "gone_keys"),
                             ("origin_session", "gone_keys")):
            if column in columns:
                con.execute(f'DELETE FROM "{table}" WHERE "{column}" IN (SELECT v FROM {gone})')
    # A session of someone else that continued from a deleted one keeps living.
    if "parent_session_id" in tables["sessions"]:
        con.execute("UPDATE sessions SET parent_session_id = NULL WHERE parent_session_id IN (SELECT v FROM gone_ids)")
    con.execute("DELETE FROM sessions WHERE id IN (SELECT v FROM gone_ids)")
    left = con.execute("SELECT (SELECT COUNT(*) FROM sessions WHERE id IN (SELECT v FROM gone_ids))"
                       " + (SELECT COUNT(*) FROM messages WHERE session_id IN (SELECT v FROM gone_ids))").fetchone()[0]
    if left:
        raise RuntimeError(f"{left} rows were not deleted")
    return len(ids), messages


def main():
    if len(sys.argv) != 3:
        print("usage: delete-user-sessions.py <state.db> <number>", file=sys.stderr)
        return 1
    db, number = sys.argv[1], re.sub(r"\D", "", sys.argv[2])
    if len(number) < 6:
        print("delete failed: no valid number", file=sys.stderr)
        return 1
    if not os.path.exists(db):
        print(f"delete failed: {db} not found", file=sys.stderr)
        return 1
    masked = "…" + number[-3:]
    con = sqlite3.connect(db, timeout=15, isolation_level=None)
    try:
        con.execute("PRAGMA secure_delete = ON")   # overwrite the freed rows on disk
        con.execute("BEGIN IMMEDIATE")
        try:
            sessions, messages = delete(con, number)
        except BaseException:
            con.execute("ROLLBACK")
            raise
        if not sessions:
            con.execute("ROLLBACK")
            print(f"no session matches number {masked}: nothing was deleted")
            return 2
        con.execute("COMMIT")
        # A search index only marks deleted words; merging it drops them.
        for (fts,) in con.execute("SELECT name FROM sqlite_master WHERE sql LIKE 'CREATE VIRTUAL TABLE%USING fts5%'").fetchall():
            con.execute(f'INSERT INTO "{fts}"("{fts}") VALUES (\'optimize\')')
        # The old pages also live in the write-ahead log until it is emptied.
        con.execute("VACUUM")
        if con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise RuntimeError("the rows are deleted, but the database log is still in use: stop the gateway and run again")
    except Exception as exc:
        print(f"delete failed for number {masked}: {exc}", file=sys.stderr)
        return 1
    finally:
        con.close()
    print(f"deleted {sessions} session(s) and {messages} message(s) for number {masked}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
