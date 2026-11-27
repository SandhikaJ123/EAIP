r"""
patch_multi_doc_summary.py - summaries and comparisons cover EVERY selected file.

Problem in agent/src/eaip/engines/document_engine.py:
  - generate_with_context() gives Claude at most 12 pieces for summaries and
    comparisons. All pieces of the selected files arrive file by file, so the
    first file fills (almost) all 12 slots and the others are cut off.
  - The intent name "compare" is accepted by the summary path but missing from
    that list, so it would get only 5 pieces.

Changes (only in document_engine.py):
  1. New helper _interleave_by_document() just above generate_with_context():
     takes pieces from each document in turn (A1, B1, A2, B2, ...), keeping each
     document's own order.
  2. In document_query(), the summary/comparison-of-selected-files path uses it
     right after fetching all pieces of the selected files.
  3. In generate_with_context(): limit for summary/comparison intents 12 -> 30,
     and "compare" added to that list. Normal questions keep their limit of 5.

Safety: backup first (*.backup_multidoc), stops without writing if anything looks
unexpected, syntax check before saving, safe to run twice.

Run from the project root:
    .\.venv\Scripts\python.exe patch_multi_doc_summary.py
"""

import shutil
import sys
from pathlib import Path

PATH = Path("agent/src/eaip/engines/document_engine.py")

OLD_CAP = '    _max_chunks = 12 if intent in ("comparison", "doc_compare", "summary", "doc_summarise", "doc_extract") else 5'
NEW_CAP = [
    "    # Summaries / comparisons need the whole of each selected file: 30 pieces fit two or",
    "    # three policies completely (was 12, which cut off the second file). Normal",
    "    # questions keep 5 - more would only add unrelated text.",
    '    _max_chunks = 30 if intent in ("comparison", "compare", "doc_compare", "summary", "doc_summarise", "doc_extract") else 5',
]

ANCHOR_FETCH = "                max_chunks_per_doc=50,  # Limit to avoid context overflow"
INTERLEAVE_CALL = [
    "            # Take pieces from each selected file in turn, so the first file cannot",
    "            # fill every slot and push the other files out of the summary/comparison.",
    "            chunks = _interleave_by_document(chunks)",
]

ANCHOR_GEN = "async def generate_with_context("
HELPER = [
    "def _interleave_by_document(chunks: list[dict]) -> list[dict]:",
    '    """',
    "    Reorder pieces so documents take turns: A1, B1, C1, A2, B2, C2, ...",
    "    Each document keeps its own piece order. Used when ALL pieces of several",
    "    selected files are summarised or compared, so a later limit on the number",
    "    of pieces cuts every file fairly instead of dropping whole files.",
    '    """',
    "    if not chunks:",
    "        return chunks",
    "    by_doc: dict = {}",
    "    for c in chunks:",
    '        by_doc.setdefault(c.get("doc_id"), []).append(c)',
    "    if len(by_doc) < 2:",
    "        return chunks",
    "    out, i = [], 0",
    "    longest = max(len(v) for v in by_doc.values())",
    "    while i < longest:",
    "        for pieces in by_doc.values():",
    "            if i < len(pieces):",
    "                out.append(pieces[i])",
    "        i += 1",
    "    return out",
    "",
    "",
]


def fail(msg):
    print(f"STOPPED - nothing was changed.\n  Reason: {msg}")
    sys.exit(1)


def main():
    if not PATH.exists():
        fail(f"{PATH} not found. Run this from the project root folder.")
    try:
        with open(PATH, encoding="utf-8", newline="") as f:
            text = f.read()
    except UnicodeDecodeError:
        fail(f"{PATH} is not a UTF-8 text file, so it was not touched.")

    if "def _interleave_by_document(" in text:
        print("Nothing to do - document_engine.py is already patched.")
        return

    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(eol)
    stripped = [l.rstrip() for l in lines]

    cap = [i for i, l in enumerate(stripped) if l == OLD_CAP]
    if len(cap) != 1:
        fail(f"expected the 12-piece limit line exactly once, found {len(cap)}")
    fetch = [i for i, l in enumerate(stripped) if l == ANCHOR_FETCH]
    if len(fetch) != 1:
        fail(f"expected the get_all_chunks_for_documents(...) call exactly once, found {len(fetch)}")
    f_close = fetch[0] + 1
    if stripped[f_close] != "            )":
        fail("the get_all_chunks_for_documents(...) call does not end where expected")
    gen = [i for i, l in enumerate(lines) if l.startswith(ANCHOR_GEN)]
    if len(gen) != 1:
        fail(f"expected 'async def generate_with_context(' exactly once, found {len(gen)}")
    if not (f_close < gen[0] < cap[0]):
        fail("the expected lines are not in the expected order")

    # Edit from the bottom up so earlier indexes stay valid
    lines[cap[0]:cap[0] + 1] = NEW_CAP
    lines[gen[0]:gen[0]] = HELPER
    lines[f_close + 1:f_close + 1] = INTERLEAVE_CALL

    new_text = eol.join(lines)
    try:
        compile(new_text, str(PATH), "exec")
    except SyntaxError as e:
        fail(f"document_engine.py would have a syntax error after patching: {e}")

    backup = PATH.with_name(PATH.name + ".backup_multidoc")
    if not backup.exists():
        shutil.copy2(PATH, backup)
    with open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)

    where = lambda needle: ", ".join(str(i + 1) for i, l in enumerate(new_text.split(eol)) if needle in l)
    print("DONE - summaries and comparisons now cover every selected file.")
    print(f"  - pieces taken from each file in turn (line {where('chunks = _interleave_by_document(chunks)')})")
    print(f"  - helper added (line {where('def _interleave_by_document(')})")
    print(f"  - limit for summaries/comparisons 12 -> 30, 'compare' added (line {where('_max_chunks = 30 if intent in')})")
    print(f"  Backup of the original: {backup}")


if __name__ == "__main__":
    main()
