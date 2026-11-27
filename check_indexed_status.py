r"""
check_indexed_status.py - READ-ONLY.

Lists every document in the app's database and how many pieces it REALLY has
in Qdrant, and points out documents whose status says "indexed" but which
have no pieces at all (they show up in [+ Files] but cannot be searched).
Nothing is changed.

Run from the project root:
    .\.venv\Scripts\python.exe check_indexed_status.py
"""

import json
import os
import sys
import urllib.request
from collections import Counter


def fail(msg):
    print(f"STOPPED - {msg}")
    sys.exit(1)


sys.path.insert(0, os.getcwd())
try:
    from agent.src.eaip.config import get_settings
except Exception as e:
    fail(f"could not load the app settings ({e}). Run this from the project root folder.")

settings = get_settings()
QDRANT = str(getattr(settings, "qdrant_url", None) or "http://localhost:6333").rstrip("/")
COLL = getattr(settings, "qdrant_collection_name", None) or "eaip_documents"

# ── Database (read-only) ─────────────────────────────────────────────────────
db_url = next((str(getattr(settings, n)) for n in
               ("database_url", "db_url", "sqlalchemy_database_url", "sqlalchemy_database_uri", "postgres_url")
               if getattr(settings, n, None)), None)
if not db_url:
    fail("could not find the database URL in the app settings.")
from sqlalchemy import create_engine, inspect, text

engine = create_engine(db_url)
insp = inspect(engine)
table = next((t for t in insp.get_table_names()
              if {"doc_id", "department", "access_level", "status"} <= {c["name"] for c in insp.get_columns(t)}), None)
if not table:
    fail("could not find the documents table (doc_id, department, access_level, status).")
cols = {c["name"] for c in insp.get_columns(table)}
title_col = "title" if "title" in cols else "doc_id"
sp_col = "sharepoint_item_id" if "sharepoint_item_id" in cols else None
select = f"SELECT doc_id, {title_col}, department, access_level, status" + (f", {sp_col}" if sp_col else "")
with engine.connect() as conn:
    docs = conn.execute(text(f"{select} FROM {table}")).fetchall()

# ── Qdrant: pieces per document (read-only) ──────────────────────────────────
pieces, offset = Counter(), None
while True:
    body = {"limit": 256, "with_payload": ["doc_id"], "with_vector": False}
    if offset is not None:
        body["offset"] = offset
    req = urllib.request.Request(f"{QDRANT}/collections/{COLL}/points/scroll", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        res = json.loads(resp.read())["result"]
    for p in res["points"]:
        pieces[str(p["payload"].get("doc_id"))] += 1
    offset = res.get("next_page_offset")
    if offset is None:
        break

# ── Report ───────────────────────────────────────────────────────────────────
rows = []
for r in docs:
    doc_id, title, dept, level, status = str(r[0]), str(r[1]), r[2], r[3], r[4]
    in_sp = bool(r[5]) if sp_col else None
    rows.append((dept or "", title, level, status, in_sp, pieces.get(doc_id, 0)))
rows.sort(key=lambda x: (x[0], x[5] == 0, x[1].lower()))

def show(title, subset):
    print(title)
    print(f"  {'Dept':8}  {'Document':52}  {'Level':5}  {'Status':10}  {'SharePoint':10}  {'Pieces':>6}")
    print("  " + "-" * 102)
    for dept, name, level, status, in_sp, n in subset:
        sp = "-" if in_sp is None else ("yes" if in_sp else "no")
        print(f"  {dept[:8]:8}  {name[:52]:52}  {str(level):5}  {str(status)[:10]:10}  {sp:10}  {n:6}")
    print()

searchable = [r for r in rows if r[5] > 0]
ghosts = [r for r in rows if r[5] == 0 and str(r[3]).lower() == "indexed"]
show(f"SEARCHABLE - have pieces in Qdrant ({len(searchable)}):", searchable)
show(f"GHOSTS - status says 'indexed' but 0 pieces ({len(ghosts)}) - these appear in [+ Files] but cannot be searched:", ghosts)
others = len(rows) - len(searchable) - len(ghosts)
print(f"Total documents in the database: {len(rows)}   |   searchable: {len(searchable)}   |   "
      f"ghosts: {len(ghosts)}   |   other (not indexed, 0 pieces): {others}")
print("Status values in use:", dict(Counter(str(r[3]) for r in rows)))
print("\nNothing was changed.")
