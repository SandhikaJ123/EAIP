import sqlite3, json, urllib.request

c = sqlite3.connect("data/eaip.db")
docs = c.execute("SELECT doc_id, title, file_type, department FROM documents ORDER BY title").fetchall()

def chunk_count(doc_id):
    body = {"limit": 1, "with_payload": False, "with_vector": False,
            "filter": {"must": [{"key": "doc_id", "match": {"value": doc_id}}]}}
    req = urllib.request.Request(
        "http://localhost:6333/collections/eaip_documents/points/scroll",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    r = json.loads(urllib.request.urlopen(req).read())
    return len(r["result"]["points"])

have, missing = [], []
for doc_id, title, ftype, dept in docs:
    (have if chunk_count(doc_id) else missing).append((title, ftype, dept))

print(f"WITH vectors:    {len(have)}")
print(f"WITHOUT vectors: {len(missing)}")
print()
print("--- missing, by file type ---")
from collections import Counter
for t, n in Counter(m[1] for m in missing).most_common():
    print(f"  {t:8} {n}")
print()
print("--- first 20 missing ---")
for t, f, d in missing[:20]:
    print(f"  [{f:5}] {d:8} {t[:55]}")
