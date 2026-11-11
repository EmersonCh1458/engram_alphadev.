import json, os, sqlite3

db = os.path.join(os.environ["USERPROFILE"], ".engram", "engram.db")
c = sqlite3.connect("file:" + db.replace("\\", "/") + "?mode=ro", uri=True)
c.row_factory = sqlite3.Row
for nid in ("insight_a43687e0899d475c",):
    n = c.execute("select id, status, body from node where id = ?", (nid,)).fetchone()
    if not n:
        print(nid, "missing")
        continue
    body = json.loads(n["body"])
    print(nid, n["status"])
    print(" keys:", sorted(body))
    print(" source:", repr(body.get("source")))
    print(" supported_by:", body.get("supported_by"))
    ev = c.execute("select episode_id, substr(quote,1,40) from node_evidence where node_id = ?", (nid,)).fetchall()
    print(" evidence:", [(r[0], r[1]) for r in ev])
