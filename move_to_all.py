import json, sqlite3, urllib.request
titles = [t.strip() for t in open(r"C:\all_docs.txt", encoding="utf-8-sig") if t.strip()]
c = sqlite3.connect("data/eaip.db")
backup, done = [], 0
def qdrant(path, body):
    req = urllib.request.Request("http://127.0.0.1:6333/collections/eaip_documents" + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read())["result"]
for t in titles:
    row = c.execute("select doc_id, department, access_level from documents where title = ?", (t,)).fetchone()
    if not row:
        print("NOT FOUND (check the exact title):", t); continue
    doc_id, dept, lvl = row
    backup.append({"doc_id": doc_id, "title": t, "department": dept, "access_level": lvl})
    c.execute("update documents set department = 'ALL', access_level = 'L1' where doc_id = ?", (doc_id,))
    flt = {"must": [{"key": "doc_id", "match": {"value": doc_id}}]}
    qdrant("/points/payload?wait=true", {"payload": {"department": "ALL", "access_level": "L1"}, "filter": flt})
    n = qdrant("/points/count", {"filter": {"must": flt["must"] + [{"key": "department", "match": {"value": "ALL"}}]}, "exact": True})["count"]
    print("MOVED  %-40s %s/%s -> ALL/L1   (search pieces updated: %d)" % (t[:40], dept, lvl, n))
    done += 1
c.commit()
json.dump(backup, open("data/move_to_all_backup.json", "w"), indent=1)
print("done: %d document(s). Old values saved in data/move_to_all_backup.json" % done)
