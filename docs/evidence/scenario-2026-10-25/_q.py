import json
import os
import sqlite3

db = os.path.join(os.environ["USERPROFILE"], ".engram", "engram.db")
c = sqlite3.connect("file:" + db.replace(os.sep, "/") + "?mode=ro", uri=True)
c.row_factory = sqlite3.Row
rows = c.execute(
    "select id, title, created_at from node where type='experience' and status='draft'"
    " order by created_at desc limit 5"
).fetchall()
for r in rows:
    print(r["id"], "|", r["created_at"], "|", (r["title"] or "")[:44])
