r"""
patch_vector_indexer.py - stop re-indexing from ADDING duplicate pieces to Qdrant.

Root cause in index_single_document_to_qdrant() (agent/src/eaip/services/vector_indexer.py):
  - every piece gets a random id (uuid.uuid4()), so upsert never replaces, it always adds;
  - delete_document_vectors() exists but is never called.

Changes (only in vector_indexer.py):
  1. A fixed namespace constant _POINT_NAMESPACE after the logger.
  2. Piece ids are fixed: uuid5(namespace, "<doc_id>:<piece number>"), so
     re-indexing the same document REPLACES its pieces.
  3. The ids written in this run are remembered.
  4. AFTER every piece was stored successfully, the document's other pieces
     (old random-id copies, or leftovers when the new version is shorter) are
     deleted. If indexing failed part-way, old pieces are KEPT (nothing is lost)
     and a warning is logged.

Safety: backup first (*.backup_indexer), stops without writing if anything looks
unexpected, syntax check before saving, safe to run twice.

Run from the project root:
    .\.venv\Scripts\python.exe patch_vector_indexer.py
"""

import shutil
import sys
from pathlib import Path

PATH = Path("agent/src/eaip/services/vector_indexer.py")

ANCHOR_LOGGER = "logger = structlog.get_logger(__name__)"
NAMESPACE_BLOCK = [
    "",
    "# Fixed namespace for piece ids: the same document + piece number always gives",
    "# the same id, so re-indexing REPLACES pieces instead of adding duplicates.",
    "# Never change this value (it would make every piece look new again).",
    '_POINT_NAMESPACE = uuid.UUID("6f1c2b7e-3d4a-5e8f-9a0b-1c2d3e4f5a6b")',
]

OLD_ID = "                    point_id = str(uuid.uuid4())"
NEW_ID = [
    "                    # Fixed id (was uuid4, which made every re-index ADD a new copy)",
    "                    point_id = str(uuid.uuid5(_POINT_NAMESPACE, f\"{document.doc_id}:{chunk_idx}\"))",
]

OLD_INIT = "        points_created = 0"
NEW_INIT = [
    "        points_created = 0",
    "        indexed_ids = []  # ids written in this run (used to remove old pieces afterwards)",
]

OLD_COUNT = "                points_created += len(points)"
NEW_COUNT = [
    "                points_created += len(points)",
    "                indexed_ids.extend(str(p.id) for p in points)",
]

ANCHOR_STEP5 = "        # Step 5: Update document status"
CLEANUP_BLOCK = [
    "        # Step 4.5: Remove this document's OLD pieces - only after EVERY piece was",
    "        # stored. If indexing stopped part-way, the old pieces are kept so the",
    "        # document stays searchable (a later successful re-index cleans up).",
    "        if indexed_ids and points_created == len(chunks):",
    "            try:",
    "                from qdrant_client.models import Filter, FieldCondition, MatchValue, HasIdCondition",
    "                client.delete(",
    "                    collection_name=collection_name,",
    "                    points_selector=Filter(",
    "                        must=[FieldCondition(key=\"doc_id\", match=MatchValue(value=document.doc_id))],",
    "                        must_not=[HasIdCondition(has_id=indexed_ids)],",
    "                    ),",
    "                )",
    "                log.info(\"old_vectors_removed\", kept=len(indexed_ids))",
    "            except Exception as e:",
    "                log.warning(\"old_vector_cleanup_failed\", error=str(e))",
    "        elif points_created:",
    "            log.warning(\"old_vector_cleanup_skipped_partial_index\",",
    "                        created=points_created, expected=len(chunks))",
    "",
]


def fail(msg):
    print(f"STOPPED - nothing was changed.\n  Reason: {msg}")
    sys.exit(1)


def find_once(stripped, target, label):
    hits = [i for i, l in enumerate(stripped) if l == target]
    if len(hits) != 1:
        fail(f"expected {label} exactly once, found {len(hits)}")
    return hits[0]


def main():
    if not PATH.exists():
        fail(f"{PATH} not found. Run this from the project root folder.")
    try:
        with open(PATH, encoding="utf-8", newline="") as f:
            text = f.read()
    except UnicodeDecodeError:
        fail(f"{PATH} is not a UTF-8 text file, so it was not touched.")

    if "_POINT_NAMESPACE" in text:
        print("Nothing to do - vector_indexer.py is already patched.")
        return

    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(eol)
    stripped = [l.rstrip() for l in lines]

    if "import uuid" not in stripped:
        fail("expected 'import uuid' at the top of the file")
    i_log = find_once(stripped, ANCHOR_LOGGER, "the logger line")
    i_id = find_once(stripped, OLD_ID.rstrip(), "'point_id = str(uuid.uuid4())'")
    i_init = find_once(stripped, OLD_INIT, "'points_created = 0'")
    i_cnt = find_once(stripped, OLD_COUNT, "'points_created += len(points)'")
    i_s5 = find_once(stripped, ANCHOR_STEP5, "'# Step 5: Update document status'")
    if not (i_log < i_init < i_id < i_cnt < i_s5):
        fail("the expected lines are not in the expected order")

    # Edit from the bottom up so earlier indexes stay valid
    lines[i_s5:i_s5] = CLEANUP_BLOCK
    lines[i_cnt:i_cnt + 1] = NEW_COUNT
    lines[i_id:i_id + 1] = NEW_ID
    lines[i_init:i_init + 1] = NEW_INIT
    lines[i_log + 1:i_log + 1] = NAMESPACE_BLOCK

    new_text = eol.join(lines)
    try:
        compile(new_text, str(PATH), "exec")
    except SyntaxError as e:
        fail(f"vector_indexer.py would have a syntax error after patching: {e}")

    backup = PATH.with_name(PATH.name + ".backup_indexer")
    if not backup.exists():
        shutil.copy2(PATH, backup)
    with open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)

    where = lambda needle: ", ".join(str(i + 1) for i, l in enumerate(new_text.split(eol)) if needle in l)
    print("DONE - re-indexing now replaces pieces instead of adding duplicates.")
    print(f"  - fixed id namespace added (line {where('_POINT_NAMESPACE = uuid.UUID(')})")
    print(f"  - piece ids are now fixed (line {where('uuid.uuid5(_POINT_NAMESPACE')})")
    print(f"  - old pieces removed after a complete re-index (line {where('# Step 4.5:')})")
    print(f"  Backup of the original: {backup}")


if __name__ == "__main__":
    main()
