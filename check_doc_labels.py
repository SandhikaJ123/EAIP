r"""
check_doc_labels.py - READ-ONLY health check of the search data.

For every document it compares:
  - the TRUE department and access level (from the app's database)
  - the labels on every piece stored in Qdrant
and counts duplicate pieces. Nothing is changed.

Run from the project root (backend does not need to be stopped):
    .\.venv\Scripts\python.exe check_doc_labels.py
"""

import json
import os
import sys
import urllib.request
from collections import defaultdict

QDRANT = "http://localhost:6333"


def fail(msg):
    print(f"STOPPED - {msg}")
    sys.exit(1)


# ── 1. Settings and database URL ─────────────────────────────────────────────
sys.path.insert(0, os.getcwd())  # so 'agent' can be imported from the project root
try:
    from agent.src.eaip.config import get_settings
except Exception as e:
    fail(f"could not load the app settings ({e}). Run this from the project root folder.")

settings = get_settings()
db_url = None
for name in ("database_url", "db_url", "sqlalchemy_database_url", "sqlalchemy_database_uri", "postgres_url"):
    if getattr(settings, name, None):
        db_url = str(getattr(settings, name))
        print(f"Database setting used: settings.{name}")
        break
if not db_url:
    candidates = [a for a in dir(settings) if "data" in a.lower() or "db" in a.lower()]
    fail(f"could not find the database URL in settings. Setting names that might be it: {candidates}")

collection = getattr(settings, "qdrant_collection_name", None) or "eaip_documents"
qdrant_url = str(getattr(settings, "qdrant_url", None) or QDRANT).rstrip("/")

# ── 2. True labels from the database (read-only) ─────────────────────────────
try:
    from sqlalchemy import create_engine, inspect, text
except Exception as e:
    fail(f"SQLAlchemy is not available ({e}).")

engine = create_engine(db_url)
insp = inspect(engine)
table = None
for t in insp.get_table_names():
    cols = {c["name"] for c in insp.get_columns(t)}
    if {"doc_id", "department", "access_level"} <= cols:
        table = t
        break
if not table:
    fail("could not find a table with doc_id, department and access_level columns.")

with engine.connect() as conn:
    title_col = "title" if "title" in {c["name"] for c in insp.get_columns(table)} else "doc_id"
    rows = conn.execute(text(f"SELECT doc_id, {title_col}, department, access_level FROM {table}")).fetchall()
truth = {str(r[0]): {"title": str(r[1]), "department": r[2], "access_level": r[3]} for r in rows}
print(f"Documents in the database table '{table}': {len(truth)}")


# ── 3. Every piece in Qdrant (read-only) ─────────────────────────────────────
def post(path, body):
    req = urllib.request.Request(f"{qdrant_url}{path}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())


points, offset = [], None
while True:
    body = {"limit": 256, "with_payload": ["doc_id", "doc_name", "text", "department", "access_level"],
            "with_vector": False}
    if offset is not None:
        body["offset"] = offset
    res = post(f"/collections/{collection}/points/scroll", body)["result"]
    points += res["points"]
    offset = res.get("next_page_offset")
    if offset is None:
        break
print(f"Pieces in Qdrant collection '{collection}': {len(points)}")
print()

# ── 4. Compare ───────────────────────────────────────────────────────────────
by_doc = defaultdict(list)
for p in points:
    by_doc[str(p["payload"].get("doc_id"))].append(p)

total_extra = total_wrong = 0
orphans = []
print(f"{'Document':42}  {'TRUE dept/level':16}  {'pieces':>6}  {'different':>9}  {'extra copies':>12}  {'wrong labels':>12}")
print("-" * 108)
for doc_id, pts in sorted(by_doc.items(), key=lambda kv: str(kv[1][0]["payload"].get("doc_name"))):
    name = str(pts[0]["payload"].get("doc_name"))[:42]
    t = truth.get(doc_id)
    if not t:
        orphans.append((name, doc_id, len(pts)))
        continue
    unique = len({p["payload"].get("text") for p in pts})
    wrong = sum(1 for p in pts
                if str(p["payload"].get("department")) != str(t["department"])
                or str(p["payload"].get("access_level")) != str(t["access_level"]))
    total_extra += len(pts) - unique
    total_wrong += wrong
    flag = "  <== CHECK" if (len(pts) != unique or wrong) else ""
    print(f"{name:42}  {str(t['department']) + ' / ' + str(t['access_level']):16}  {len(pts):6}  {unique:9}  "
          f"{len(pts) - unique:12}  {wrong:12}{flag}")

print("-" * 108)
print(f"Extra copies in total: {total_extra}")
print(f"Pieces whose labels do NOT match the database: {total_wrong}")
if orphans:
    print()
    print("Pieces whose document is NOT in the database (orphans):")
    for name, doc_id, n in orphans:
        print(f"  {name:42}  doc_id={doc_id}  pieces={n}")
print()
print("Nothing was changed.")
