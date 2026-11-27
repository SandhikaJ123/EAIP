r"""
cleanup_qdrant.py - remove duplicate pieces and fix wrong labels in Qdrant.

For every document it keeps ONE copy of each piece, sets that copy's department
and access level to the TRUE values from the app's database, and deletes the
extra copies. Single pieces with wrong labels are corrected too.

USAGE (run from the project root):
    .\.venv\Scripts\python.exe cleanup_qdrant.py              DRY RUN - shows the plan, changes nothing
    .\.venv\Scripts\python.exe cleanup_qdrant.py --apply      backs up everything, asks for YES, then cleans
    .\.venv\Scripts\python.exe cleanup_qdrant.py --restore qdrant_backup_YYYYMMDD_HHMMSS.json
                                                              puts every backed-up piece back exactly as it was
"""

import json
import os
import sys
import time
import urllib.request
from collections import defaultdict


def fail(msg):
    print(f"STOPPED - {msg}")
    sys.exit(1)


# ── Settings, database truth, Qdrant access ──────────────────────────────────
sys.path.insert(0, os.getcwd())
try:
    from agent.src.eaip.config import get_settings
except Exception as e:
    fail(f"could not load the app settings ({e}). Run this from the project root folder.")

settings = get_settings()
QDRANT = str(getattr(settings, "qdrant_url", None) or "http://localhost:6333").rstrip("/")
COLL = getattr(settings, "qdrant_collection_name", None) or "eaip_documents"


def call(method, path, body=None, timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{QDRANT}{path}", data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def load_truth():
    db_url = None
    for name in ("database_url", "db_url", "sqlalchemy_database_url", "sqlalchemy_database_uri", "postgres_url"):
        if getattr(settings, name, None):
            db_url = str(getattr(settings, name))
            break
    if not db_url:
        fail("could not find the database URL in the app settings.")
    from sqlalchemy import create_engine, inspect, text
    engine = create_engine(db_url)
    insp = inspect(engine)
    table = next((t for t in insp.get_table_names()
                  if {"doc_id", "department", "access_level"} <= {c["name"] for c in insp.get_columns(t)}), None)
    if not table:
        fail("could not find the documents table (doc_id, department, access_level).")
    with engine.connect() as conn:
        rows = conn.execute(text(f"SELECT doc_id, department, access_level FROM {table}")).fetchall()
    return {str(r[0]): {"department": r[1], "access_level": r[2]} for r in rows}


def all_points(with_vectors=False):
    pts, offset = [], None
    while True:
        body = {"limit": 256, "with_payload": True, "with_vector": with_vectors}
        if offset is not None:
            body["offset"] = offset
        res = call("POST", f"/collections/{COLL}/points/scroll", body)["result"]
        pts += res["points"]
        offset = res.get("next_page_offset")
        if offset is None:
            return pts


def labels_ok(payload, truth):
    return (str(payload.get("department")) == str(truth["department"])
            and str(payload.get("access_level")) == str(truth["access_level"]))


def make_plan(points, truth):
    """Return (delete_ids, relabel {doc_id: [ids]}, report rows, orphan_count)."""
    by_doc = defaultdict(list)
    for p in points:
        by_doc[str(p["payload"].get("doc_id"))].append(p)
    delete_ids, relabel, report, orphans = [], defaultdict(list), [], 0
    for doc_id, pts in by_doc.items():
        t = truth.get(doc_id)
        name = str(pts[0]["payload"].get("doc_name"))
        if not t:
            orphans += len(pts)          # left alone: reported only
            continue
        groups = defaultdict(list)
        for p in pts:
            groups[p["payload"].get("text")].append(p)
        n_del = n_fix = 0
        for copies in groups.values():
            # keep a copy whose labels already match, otherwise the first one
            keep = next((c for c in copies if labels_ok(c["payload"], t)), copies[0])
            if not labels_ok(keep["payload"], t):
                relabel[doc_id].append(keep["id"])
                n_fix += 1
            for c in copies:
                if c is not keep:
                    delete_ids.append(c["id"])
                    n_del += 1
        report.append((name, t, len(pts), len(groups), n_del, n_fix))
    return delete_ids, relabel, sorted(report, key=lambda r: r[0]), orphans


def print_plan(report, delete_ids, relabel, orphans, total):
    print(f"{'Document':42}  {'TRUE dept/level':16}  {'pieces':>6}  {'keep':>5}  {'delete':>6}  {'fix labels':>10}")
    print("-" * 96)
    for name, t, n, keep, d, f in report:
        print(f"{name[:42]:42}  {str(t['department']) + ' / ' + str(t['access_level']):16}  {n:6}  {keep:5}  {d:6}  {f:10}")
    print("-" * 96)
    n_fix = sum(len(v) for v in relabel.values())
    print(f"Pieces now: {total}   ->   after cleanup: {total - len(delete_ids)}")
    print(f"Copies to delete: {len(delete_ids)}   |   Labels to correct: {n_fix}"
          + (f"   |   Orphan pieces left untouched: {orphans}" if orphans else ""))


# ── Modes ─────────────────────────────────────────────────────────────────────
def restore(path):
    if not os.path.exists(path):
        fail(f"backup file not found: {path}")
    with open(path, encoding="utf-8") as f:
        backup = json.load(f)
    pts = backup["points"]
    print(f"Restoring {len(pts)} pieces from {path} into '{COLL}' ...")
    for i in range(0, len(pts), 100):
        batch = [{"id": p["id"], "vector": p["vector"], "payload": p["payload"]} for p in pts[i:i + 100]]
        call("PUT", f"/collections/{COLL}/points?wait=true", {"points": batch})
    print(f"DONE - {len(pts)} pieces restored exactly as they were when the backup was made.")
    print("Restart the backend so it does not reuse answers built before the restore.")


def main():
    args = sys.argv[1:]
    if args[:1] == ["--restore"]:
        if len(args) < 2:
            fail("give the backup file name, e.g. --restore qdrant_backup_20261012_120000.json")
        return restore(args[1])
    apply = args[:1] == ["--apply"]

    truth = load_truth()
    points = all_points(with_vectors=False)
    delete_ids, relabel, report, orphans = make_plan(points, truth)
    print(f"Qdrant collection '{COLL}' - {'APPLY' if apply else 'DRY RUN (nothing will be changed)'}\n")
    print_plan(report, delete_ids, relabel, orphans, len(points))

    if not delete_ids and not relabel:
        print("\nNothing to do - no duplicates and no wrong labels.")
        return
    if not apply:
        print("\nDRY RUN - nothing was changed. To clean up, run again with --apply")
        return

    # 1. Full backup (payload AND vectors) before touching anything
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup_path = f"qdrant_backup_{stamp}.json"
    full = all_points(with_vectors=True)
    if len(full) != len(points) or any(p.get("vector") is None for p in full):
        fail("the backup could not read every piece with its search vector - nothing was changed.")
    with open(backup_path, "w", encoding="utf-8") as f:
        json.dump({"collection": COLL, "created": stamp, "points": full}, f)
    size_mb = os.path.getsize(backup_path) / 1_000_000
    print(f"\nBackup written: {backup_path}  ({len(full)} pieces, {size_mb:.1f} MB)")
    try:
        snap = call("POST", f"/collections/{COLL}/snapshots", timeout=300)["result"]["name"]
        print(f"Qdrant snapshot also created: {snap}")
    except Exception as e:
        print(f"(Qdrant snapshot not created: {e} - the backup file above is enough to restore.)")

    answer = input(f"\nType YES to delete {len(delete_ids)} copies and correct "
                   f"{sum(len(v) for v in relabel.values())} labels: ").strip()
    if answer != "YES":
        print("Cancelled - nothing was changed. (The backup file is kept.)")
        return

    # 2. Correct labels on the copies we keep
    for doc_id, ids in relabel.items():
        t = truth[doc_id]
        for i in range(0, len(ids), 100):
            call("POST", f"/collections/{COLL}/points/payload?wait=true",
                 {"payload": {"department": t["department"], "access_level": t["access_level"]},
                  "points": ids[i:i + 100]})
    # 3. Delete the extra copies
    for i in range(0, len(delete_ids), 100):
        call("POST", f"/collections/{COLL}/points/delete?wait=true", {"points": delete_ids[i:i + 100]})

    # 4. Verify
    after = all_points(with_vectors=False)
    d2, r2, _, _ = make_plan(after, truth)
    print(f"\nPieces now: {len(after)}   |   Duplicates left: {len(d2)}   |   Wrong labels left: {sum(len(v) for v in r2.values())}")
    if not d2 and not r2:
        print("DONE - clean. Restart the backend so it does not reuse answers built from the old data.")
    else:
        print("WARNING - not fully clean. Nothing is lost: restore with")
        print(f"   .\\.venv\\Scripts\\python.exe cleanup_qdrant.py --restore {backup_path}")
    print(f"To undo everything:  .\\.venv\\Scripts\\python.exe cleanup_qdrant.py --restore {backup_path}")


if __name__ == "__main__":
    main()
