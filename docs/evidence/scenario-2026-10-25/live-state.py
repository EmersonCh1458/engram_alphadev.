import json, os, sqlite3

db = os.path.join(os.environ["USERPROFILE"], ".engram", "engram.db")
c = sqlite3.connect("file:" + db.replace("\\", "/") + "?mode=ro", uri=True)
c.row_factory = sqlite3.Row

print("== node by type/status ==")
for row in c.execute("select type, status, count(*) n from node group by type, status order by type, status"):
    print(f"  {row['type']:16} {row['status']:12} {row['n']}")
print("total nodes", c.execute("select count(*) from node").fetchone()[0])

print("\n== proposals ==")
for row in c.execute("select kind, status, count(*) n from proposal group by kind, status order by kind"):
    print(f"  {row['kind']:16} {row['status']:16} {row['n']}")
print("total proposals", c.execute("select count(*) from proposal").fetchone()[0])

print("\n== sleep runs ==")
for row in c.execute("select id, status, started_at, finished_at, budget from sleep_run order by started_at desc limit 6"):
    print(" ", dict(row))

print("\n== access log by source ==")
rows = c.execute("select detail from access_log").fetchall()
from collections import Counter
counter = Counter()
for row in rows:
    try:
        counter[json.loads(row["detail"]).get("source", "?")] += 1
    except ValueError:
        counter["unparsed"] += 1
print(" ", dict(counter), "total", len(rows))

print("\n== episodes / evidence ==")
print("  node_evidence", c.execute("select count(*) from node_evidence").fetchone()[0])
print("  distinct episodes in evidence", c.execute("select count(distinct episode_id) from node_evidence").fetchone()[0])
