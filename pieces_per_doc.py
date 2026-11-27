import json, sqlite3, urllib.request
from collections import Counter
titles = dict(sqlite3.connect("data/eaip.db").execute("select doc_id, title from documents").fetchall())
counts, offset = Counter(), None
while True:
    body = {"limit": 256, "with_payload": True, "with_vector": False}
    if offset is not None:
        body["offset"] = offset
    req = urllib.request.Request("http://127.0.0.1:6333/collections/eaip_documents/points/scroll", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    res = json.loads(urllib.request.urlopen(req, timeout=30).read())["result"]
    for p in res["points"]:
        pl = p.get("payload") or {}
        counts[pl.get("doc_id") or pl.get("document_id") or "?"] += 1
    offset = res.get("next_page_offset")
    if offset is None:
        break
print("pieces on the server, per document:")
for doc_id, title in sorted(titles.items(), key=lambda x: x[1]):
    print("  %4d  %s" % (counts.get(doc_id, 0), title))
print("  ----\n  %4d  total" % sum(counts.values()))
