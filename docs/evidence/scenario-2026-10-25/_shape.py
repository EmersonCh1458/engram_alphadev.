import json, os, sqlite3, urllib.request

db = os.path.join(os.environ["USERPROFILE"], ".engram", "engram.db")
c = sqlite3.connect("file:" + db.replace("\\", "/") + "?mode=ro", uri=True)
nid = c.execute("select id from node where type='lesson' limit 1").fetchone()[0]
r = urllib.request.urlopen("http://127.0.0.1:8766/api/node?id=" + nid, timeout=10)
b = json.loads(r.read())
print("status", r.status, "keys", sorted(b))
print("node keys", sorted(b.get("node", {})))
r2 = json.loads(urllib.request.urlopen("http://127.0.0.1:8766/api/nodes?limit=3&offset=3", timeout=10).read())
print("paged", len(r2["items"]), "has_more", r2.get("has_more"), "offset", r2.get("offset"), "first", r2["items"][0]["id"][:22])
