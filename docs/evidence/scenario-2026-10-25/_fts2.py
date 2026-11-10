import os, sqlite3

db = os.path.join(os.environ["USERPROFILE"], ".engram", "engram.db")
c = sqlite3.connect("file:" + db.replace("\\", "/") + "?mode=ro", uri=True)
c.row_factory = sqlite3.Row

for nid in ("experience_e4353d882909479b", "persona_e937f80679564ee3", "experience_c4f1e0c46c644e10"):
    n = c.execute("select id, title, body, updated_at from node where id = ?", (nid,)).fetchone()
    f = c.execute("select text from node_fts where node_id = ?", (nid,)).fetchone()
    if not n or not f:
        print(nid, "missing")
        continue
    body = n["body"] or ""
    title = n["title"] or ""
    text = f["text"] or ""
    print("=" * 60)
    print("id        ", nid)
    print("title len ", len(title), "body len", len(body), "fts len", len(text))
    print("fts==title", text == title, "| fts startswith title", text.startswith(title))
    print("fts head  ", repr(text[:60]))
    print("body has engram", "engram" in body.lower(), "| fts has engram", "engram" in text.lower())
    print("body head ", repr(body[:60]))
