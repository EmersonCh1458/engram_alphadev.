import json, os, sqlite3

home = os.path.join(os.environ["USERPROFILE"], ".engram")
conn = sqlite3.connect("file:" + home.replace("\\", "/") + "/engram.db?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
print("nodes", conn.execute("select count(*) from node").fetchone()[0],
      "episodes", len(list((__import__("pathlib").Path(home) / "episodes").rglob("*.jsonl"))))
for row in conn.execute("select id, started_at, finished_at, status, budget, cursor, jobs from sleep_run order by started_at"):
    jobs = json.loads(row["jobs"] or "[]")
    print(f"{row['id']} {row['status']:8} {row['started_at']} -> {row['finished_at']} budget={row['budget']} jobs={[j['name'] for j in jobs]}")
print("proposals", conn.execute("select count(*) from proposal").fetchone()[0])
print("pool", conn.execute("select count(*) from sleep_pool").fetchone()[0],
      "access", conn.execute("select count(*) from access_log").fetchone()[0])
