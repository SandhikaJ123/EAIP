r"""
remove_ghost_documents.py - remove documents that have NO pieces in Qdrant.

Does the same as the Documents page "Delete" button (document record, its
SharePoint sync records, its local file copy), with extra safety:
  - only documents with 0 pieces in Qdrant RIGHT NOW are removed
  - every removed database row is saved to a backup JSON file
  - local files are MOVED to a backup folder, not deleted
  - ALL SharePoint sync records of a document are removed (the button removes only one)
  - links from other tables (e.g. a conversation's selected document) are cleared,
    not deleted; the conversations themselves are kept
  - nothing in SharePoint itself is touched

USAGE (run from the project root):
    .\.venv\Scripts\python.exe remove_ghost_documents.py                 DRY RUN - lists them, changes nothing
    "YES" | .\.venv\Scripts\python.exe remove_ghost_documents.py --apply  backs up, then removes
    .\.venv\Scripts\python.exe remove_ghost_documents.py --restore ghost_docs_backup_YYYYMMDD_HHMMSS.json
"""

import json
import os
import shutil
import sys
import time
import urllib.request
from collections import Counter
from datetime import date, datetime


def fail(msg):
    print(f"STOPPED - nothing was changed.\n  Reason: {msg}")
    sys.exit(1)


sys.path.insert(0, os.getcwd())
try:
    from agent.src.eaip.config import get_settings
except Exception as e:
    fail(f"could not load the app settings ({e}). Run this from the project root folder.")
from sqlalchemy import create_engine, inspect, MetaData, Table, select, delete, DateTime, Date

settings = get_settings()
QDRANT = str(getattr(settings, "qdrant_url", None) or "http://localhost:6333").rstrip("/")
COLL = getattr(settings, "qdrant_collection_name", None) or "eaip_documents"
db_url = next((str(getattr(settings, n)) for n in
               ("database_url", "db_url", "sqlalchemy_database_url", "sqlalchemy_database_uri", "postgres_url")
               if getattr(settings, n, None)), None)
if not db_url:
    fail("could not find the database URL in the app settings.")
engine = create_engine(db_url)
insp = inspect(engine)
meta = MetaData()


def find_table(required):
    for t in insp.get_table_names():
        if set(required) <= {c["name"] for c in insp.get_columns(t)}:
            return Table(t, meta, autoload_with=engine)
    return None


DOCS = find_table({"doc_id", "department", "access_level", "status", "file_path"})
if DOCS is None:
    fail("could not find the documents table.")
SPDOCS = find_table({"document_id", "sp_item_id"})   # SharePoint sync records (may be None)


def qdrant_piece_counts():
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
            return pieces


def other_references(doc_ids):
    """Rows in OTHER tables that point to these documents through a foreign key.

    Returns a list of dicts: table, column, rows (primary key + old value),
    and whether the link can safely be cleared (column allows empty values
    and the table has a single-column primary key).
    """
    found = []
    for t in insp.get_table_names():
        if t in (DOCS.name, SPDOCS.name if SPDOCS is not None else None):
            continue
        for fk in insp.get_foreign_keys(t):
            if fk.get("referred_table") == DOCS.name and fk.get("referred_columns") == ["doc_id"]:
                col = fk["constrained_columns"][0]
                tbl = Table(t, meta, autoload_with=engine)
                pk = insp.get_pk_constraint(t).get("constrained_columns") or []
                nullable = next((c["nullable"] for c in insp.get_columns(t) if c["name"] == col), False)
                with engine.connect() as c:
                    if len(pk) == 1:
                        rows = [{"pk": r[0], "old": r[1]} for r in
                                c.execute(select(tbl.c[pk[0]], tbl.c[col]).where(tbl.c[col].in_(doc_ids)))]
                    else:
                        rows = [{"pk": None, "old": r[0]} for r in
                                c.execute(select(tbl.c[col]).where(tbl.c[col].in_(doc_ids)))]
                if rows:
                    found.append({"table": t, "column": col, "pk": pk[0] if len(pk) == 1 else None,
                                  "rows": rows, "can_clear": bool(nullable and len(pk) == 1)})
    return found


def jsonable(row):
    out = {}
    for k, v in row.items():
        out[k] = v.isoformat() if isinstance(v, (datetime, date)) else v
    return out


def unjson(table, row):
    out = dict(row)
    for col in table.columns:
        v = out.get(col.name)
        if isinstance(v, str) and isinstance(col.type, (DateTime, Date)):
            try:
                out[col.name] = datetime.fromisoformat(v) if isinstance(col.type, DateTime) else date.fromisoformat(v)
            except ValueError:
                pass
    return out


def restore(path):
    if not os.path.exists(path):
        fail(f"backup file not found: {path}")
    with open(path, encoding="utf-8") as f:
        b = json.load(f)
    with engine.begin() as c:
        for r in b["documents"]:
            c.execute(DOCS.insert().values(**unjson(DOCS, r)))
        if SPDOCS is not None:
            for r in b["sharepoint_records"]:
                c.execute(SPDOCS.insert().values(**unjson(SPDOCS, r)))
        for link in b.get("cleared_links", []):
            tbl = Table(link["table"], meta, autoload_with=engine)
            for row in link["rows"]:
                c.execute(tbl.update().where(tbl.c[link["pk"]] == row["pk"]).values({link["column"]: row["old"]}))
    moved_back = 0
    for m in b["moved_files"]:
        if os.path.exists(m["backup"]):
            os.makedirs(os.path.dirname(m["original"]) or ".", exist_ok=True)
            shutil.move(m["backup"], m["original"])
            moved_back += 1
    print(f"DONE - restored {len(b['documents'])} documents, {len(b['sharepoint_records'])} SharePoint "
          f"records and {moved_back} files. Restart the backend.")


def main():
    args = sys.argv[1:]
    if args[:1] == ["--restore"]:
        if len(args) < 2:
            fail("give the backup file name, e.g. --restore ghost_docs_backup_20261013_150000.json")
        return restore(args[1])
    apply = args[:1] == ["--apply"]

    pieces = qdrant_piece_counts()
    with engine.connect() as c:
        docs = [dict(r._mapping) for r in c.execute(select(DOCS))]
    ghosts = [d for d in docs if pieces.get(str(d["doc_id"]), 0) == 0]
    keep = [d for d in docs if pieces.get(str(d["doc_id"]), 0) > 0]
    ghost_ids = [d["doc_id"] for d in ghosts]

    sp_rows = []
    if SPDOCS is not None and ghost_ids:
        with engine.connect() as c:
            sp_rows = [dict(r._mapping) for r in c.execute(select(SPDOCS).where(SPDOCS.c.document_id.in_(ghost_ids)))]
    files = [d["file_path"] for d in ghosts if d.get("file_path") and os.path.exists(d["file_path"])]

    print(f"{'APPLY' if apply else 'DRY RUN (nothing will be changed)'}\n")
    print(f"KEEP - documents with pieces ({len(keep)}):")
    for d in sorted(keep, key=lambda d: str(d.get("title", d["doc_id"])).lower()):
        print(f"   {str(d.get('department')):8} {str(d.get('title', d['doc_id']))[:60]}  ({pieces[str(d['doc_id'])]} pieces)")
    print(f"\nREMOVE - documents with 0 pieces ({len(ghosts)}):")
    for d in sorted(ghosts, key=lambda d: (str(d.get("department")), str(d.get("title", d["doc_id"])).lower())):
        print(f"   {str(d.get('department')):8} {str(d.get('title', d['doc_id']))[:60]}")
    print(f"\nAlso removed: {len(sp_rows)} SharePoint sync records, {len(files)} local file copies "
          f"(moved to a backup folder, not deleted). Files in SharePoint itself are NOT touched.")

    if not ghosts:
        print("\nNothing to do.")
        return
    refs = other_references(ghost_ids)
    if refs:
        print("\nOther tables point to some of these documents - those links will be CLEARED (rows are kept):")
        for r in refs:
            print(f"   {r['table']}.{r['column']}: {len(r['rows'])} rows"
                  + ("" if r["can_clear"] else "   <== cannot be cleared safely"))
        if not all(r["can_clear"] for r in refs):
            fail("some links cannot be cleared safely. Send this output to get a safe plan.")
    if not apply:
        print("\nDRY RUN - nothing was changed. To remove them, run:")
        print('   "YES" | .\\.venv\\Scripts\\python.exe remove_ghost_documents.py --apply')
        return

    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup_json = f"ghost_docs_backup_{stamp}.json"
    backup_dir = f"ghost_docs_files_{stamp}"
    backup = {"created": stamp, "documents": [jsonable(d) for d in ghosts],
              "sharepoint_records": [jsonable(r) for r in sp_rows], "moved_files": [],
              "cleared_links": [{"table": r["table"], "column": r["column"], "pk": r["pk"],
                                 "rows": r["rows"]} for r in refs]}
    with open(backup_json, "w", encoding="utf-8") as f:
        json.dump(backup, f, indent=1, default=str)
    print(f"\nBackup of the database rows written: {backup_json}")

    if input(f"Type YES to remove {len(ghosts)} documents: ").strip() != "YES":
        print("Cancelled - nothing was changed. (The backup file is kept.)")
        return

    # 1. Database rows (one transaction: all or nothing)
    with engine.begin() as c:
        for r in refs:
            tbl = Table(r["table"], meta, autoload_with=engine)
            c.execute(tbl.update().where(tbl.c[r["column"]].in_(ghost_ids)).values({r["column"]: None}))
        if SPDOCS is not None:
            c.execute(delete(SPDOCS).where(SPDOCS.c.document_id.in_(ghost_ids)))
        c.execute(delete(DOCS).where(DOCS.c.doc_id.in_(ghost_ids)))
    # 2. Local file copies -> backup folder
    os.makedirs(backup_dir, exist_ok=True)
    for i, path in enumerate(files):
        target = os.path.join(backup_dir, f"{i:03d}_{os.path.basename(path)}")
        shutil.move(path, target)
        backup["moved_files"].append({"original": path, "backup": target})
    with open(backup_json, "w", encoding="utf-8") as f:
        json.dump(backup, f, indent=1, default=str)

    with engine.connect() as c:
        left = len(c.execute(select(DOCS.c.doc_id)).fetchall())
    if refs:
        print("Links cleared: " + ", ".join(f"{r['table']}.{r['column']} ({len(r['rows'])})" for r in refs))
    print(f"DONE - removed {len(ghosts)} documents and {len(sp_rows)} SharePoint records; "
          f"moved {len(files)} files to {backup_dir}\\. Documents left: {left}.")
    print("Restart the backend, then check [+ Files] and the Documents page.")
    print(f"To undo:  .\\.venv\\Scripts\\python.exe remove_ghost_documents.py --restore {backup_json}")


if __name__ == "__main__":
    main()
