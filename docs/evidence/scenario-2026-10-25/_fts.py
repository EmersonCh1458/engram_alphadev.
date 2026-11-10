import os, sqlite3

db = os.path.join(os.environ["USERPROFILE"], ".engram", "engram.db")
c = sqlite3.connect("file:" + db.replace("\\", "/") + "?mode=ro", uri=True)
c.row_factory = sqlite3.Row

print("nodes", c.execute("select count(*) from node").fetchone()[0])
print("fts rows", c.execute("select count(*) from node_fts").fetchone()[0])
print("fts text len min/max", c.execute("select min(length(text)), max(length(text)) from node_fts").fetchone())

for q in ("engram", "筛", "人格"):
    like_fts = [r[0] for r in c.execute("select node_id from node_fts where text like ?", ("%" + q + "%",))]
    like_node = [r[0] for r in c.execute("select id from node where title like ? or body like ?", ("%" + q + "%",) * 2)]
    try:
        match = [r[0] for r in c.execute('select node_id from node_fts where node_fts match ?', ('"' + q + '"',))]
    except sqlite3.Error as exc:
        match = "ERR " + str(exc)
    print(f"\nq={q!r} like_fts={len(like_fts)} like_node={len(like_node)} match={len(match) if isinstance(match, list) else match}")
    if isinstance(match, list):
        print("  in node-not-fts:", [n for n in like_node if n not in like_fts][:5])
        print("  in fts-not-node:", [n for n in like_fts if n not in like_node][:5])
    idc = c.execute("select id, title, body from node where body like ? limit 3", ("%engram%",)).fetchall()
    for row in idc:
        print("  sample", row["id"], "|", (row["body"] or "")[:0].replace("\n", " "), row["title"][:40])
