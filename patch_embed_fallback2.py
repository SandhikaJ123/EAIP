r"""
patch_embed_fallback2.py - improve the embedding fallback (after patch_embed_fallback.py).

Diagnosis (diagnose_piece.py): piece 1 of Leave policy is the table of contents.
Its long rows of dots ("Earned leave ..........  4") cost many TOKENS, so even
800 characters exceed the model's 512-token limit:
    {"error":"the input length exceeds the context length"}

Change (only the helper in agent/src/eaip/services/vector_indexer.py):
  on a 5xx error from Ollama, before shortening, SQUEEZE the text for the
  embedding: rows of dots -> "...", repeated spaces/underscores/dashes -> one.
  Then, if still needed, shorter versions: 1500 -> 800 -> 400 characters.
  The first attempt is unchanged (normal pieces behave exactly as before),
  connection errors are still raised immediately, and the FULL piece text is
  still stored.

Safety: backup first (*.backup_embedfallback2), stops without writing if anything
looks unexpected, syntax check before saving, safe to run twice.

Run from the project root:
    .\.venv\Scripts\python.exe patch_embed_fallback2.py
"""

import shutil
import sys
from pathlib import Path

PATH = Path("agent/src/eaip/services/vector_indexer.py")

OLD_START = "_EMBED_FALLBACK_LENGTHS = (1500, 800)"
OLD_END = "        raise first_error"

NEW_BLOCK = [
    "_EMBED_FALLBACK_LENGTHS = (1500, 800, 400)",
    "",
    "",
    "def _squeeze_for_embedding(text):",
    "    \"\"\"Shrink token-heavy filler: dot leaders in tables of contents, long runs of",
    "    underscores/dashes/spaces. Only used for the embedding numbers.\"\"\"",
    "    import re",
    "    t = re.sub(r\"(?:\\.\\s*){4,}\", \" ... \", text)      # ........  ->  ...",
    "    t = re.sub(r\"([_\\-=*~])\\1{3,}\", r\"\\1\", t)          # ______    ->  _",
    "    t = re.sub(r\"[ \\t]{2,}\", \" \", t)                  # many spaces -> one",
    "    return t.strip()",
    "",
    "",
    "async def _embed_with_fallback(embed_query, text, log, chunk_idx):",
    "    try:",
    "        return await embed_query(text)",
    "    except Exception as first_error:",
    "        # Only a server error (5xx) means \"this text is too much\". Anything else,",
    "        # e.g. Ollama not running, is raised immediately exactly as before.",
    "        status = getattr(getattr(first_error, \"response\", None), \"status_code\", None)",
    "        if status is None or status < 500:",
    "            raise",
    "        squeezed = _squeeze_for_embedding(text)",
    "        candidates = []",
    "        if squeezed != text:",
    "            candidates.append(squeezed)",
    "        candidates += [squeezed[:n] for n in _EMBED_FALLBACK_LENGTHS if len(squeezed) > n]",
    "        for candidate in candidates:",
    "            try:",
    "                embedding = await embed_query(candidate)",
    "                log.info(\"embedding_used_shortened_text\", chunk_idx=chunk_idx,",
    "                         original_length=len(text), used_length=len(candidate))",
    "                return embedding",
    "            except Exception:",
    "                continue",
    "        raise first_error",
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

    if "def _squeeze_for_embedding(" in text:
        print("Nothing to do - vector_indexer.py already has the improved fallback.")
        return
    if "_embed_with_fallback(" not in text:
        fail("run patch_embed_fallback.py first (the fallback helper is not there yet)")

    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(eol)
    stripped = [l.rstrip() for l in lines]
    starts = [i for i, l in enumerate(stripped) if l == OLD_START]
    if len(starts) != 1:
        fail(f"expected '{OLD_START}' exactly once, found {len(starts)}")
    s = starts[0]
    ends = [i for i in range(s, min(s + 40, len(lines))) if stripped[i] == OLD_END]
    if len(ends) != 1:
        fail("could not find the end of the fallback helper")
    e = ends[0]

    lines[s:e + 1] = NEW_BLOCK
    new_text = eol.join(lines)
    try:
        compile(new_text, str(PATH), "exec")
    except SyntaxError as err:
        fail(f"vector_indexer.py would have a syntax error after patching: {err}")

    backup = PATH.with_name(PATH.name + ".backup_embedfallback2")
    if not backup.exists():
        shutil.copy2(PATH, backup)
    with open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)

    print("DONE - long or dot-heavy pieces (tables of contents) can now be embedded.")
    print(f"  - fallback helper improved (lines {s + 1}-{s + len(NEW_BLOCK)})")
    print(f"  Backup of the previous version: {backup}")


if __name__ == "__main__":
    main()
