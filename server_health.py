import json, sqlite3, urllib.request
print("=== Documents in the database ===")
c = sqlite3.connect("data/eaip.db")
docs = c.execute("select count(*) from documents").fetchone()[0]
print("documents:", docs)
print("=== Search database (Qdrant) ===")
try:
    cols = json.loads(urllib.request.urlopen("http://127.0.0.1:6333/collections", timeout=10).read())["result"]["collections"]
    if not cols:
        print("no collections - the search database is EMPTY")
    for col in cols:
        info = json.loads(urllib.request.urlopen("http://127.0.0.1:6333/collections/" + col["name"], timeout=10).read())["result"]
        vec = info["config"]["params"]["vectors"]
        size = vec.get("size") if isinstance(vec, dict) and "size" in vec else vec
        print("collection:", col["name"], "| pieces:", info.get("points_count"), "| numbers per piece:", size)
except Exception as e:
    print("could not read Qdrant:", e)
