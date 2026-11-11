"""Remove the phantom sleep_run row written by a pre-fix `--dry-run` (evidence archived)."""

import os
import sqlite3

db = os.path.join(os.environ["USERPROFILE"], ".engram", "engram.db")
c = sqlite3.connect(db)
c.row_factory = sqlite3.Row
row = c.execute("select id, status, started_at from sleep_run where id = ?", ("sleep_79a039d69e3e4359",)).fetchone()
print("before:", dict(row) if row else None)
if row:
    c.execute("delete from sleep_run where id = ?", ("sleep_79a039d69e3e4359",))
    c.commit()
print("after:", [dict(r) for r in c.execute("select id, status from sleep_run").fetchall()])
c.close()
