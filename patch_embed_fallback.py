r"""
patch_embed_fallback.py - long pieces no longer get left out of search.

Problem: Ollama's embedding model (mxbai-embed-large) reads about 512 tokens.
A longer piece (e.g. a big table) makes Ollama answer "500 Internal Server
Error", and index_single_document_to_qdrant() skips that piece, so its content
can never be found (Leave policy - 2026: piece 1).

Change (only in agent/src/eaip/services/vector_indexer.py):
  1. New helper _embed_with_fallback() just above index_single_document_to_qdrant():
       - normal case: exactly the same call as before
       - ONLY if Ollama answers with a 5xx error: try again with the first 1500,
         then 800 characters of the piece (for the embedding numbers only)
       - connection errors (Ollama not running) are raised immediately, as before
       - if every attempt fails, the ORIGINAL error is raised, as before
  2. The one line "embedding = await embed_query(chunk_text)" in the indexing
     loop calls the helper instead. The FULL piece text is still stored.

Safety: backup first (*.backup_embedfallback), stops without writing if anything
looks unexpected, syntax check before saving, safe to run twice.

Run from the project root:
    .\.venv\Scripts\python.exe patch_embed_fallback.py
"""

import shutil
import sys
from pathlib import Path

PATH = Path("agent/src/eaip/services/vector_indexer.py")

OLD_CALL = "                    embedding = await embed_query(chunk_text)"
NEW_CALL = "                    embedding = await _embed_with_fallback(embed_query, chunk_text, log, chunk_idx)"

ANCHOR = "async def index_single_document_to_qdrant("
HELPER = [
    "# Ollama's embedding model (mxbai-embed-large) reads about 512 tokens. A longer piece",
    "# (e.g. a big table) makes it answer \"500 Internal Server Error\", and the piece was",
    "# left out of search. On such an error, embed a shorter version instead; the FULL",
    "# piece text is still stored for Claude to read.",
    "_EMBED_FALLBACK_LENGTHS = (1500, 800)",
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
    "        for limit in _EMBED_FALLBACK_LENGTHS:",
    "            if len(text) > limit:",
    "                try:",
    "                    embedding = await embed_query(text[:limit])",
    "                    log.info(\"embedding_used_shortened_text\", chunk_idx=chunk_idx,",
    "                             original_length=len(text), used_length=limit)",
    "                    return embedding",
    "                except Exception:",
    "                    continue",
    "        raise first_error",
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

    if "_embed_with_fallback(" in text:
        print("Nothing to do - vector_indexer.py already has the fallback.")
        return

    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(eol)
    stripped = [l.rstrip() for l in lines]

    call = [i for i, l in enumerate(stripped) if l == OLD_CALL]
    if len(call) != 1:
        fail(f"expected the line '{OLD_CALL.strip()}' exactly once, found {len(call)}")
    anchor = [i for i, l in enumerate(lines) if l.startswith(ANCHOR)]
    if len(anchor) != 1:
        fail(f"expected '{ANCHOR}' exactly once, found {len(anchor)}")
    if not anchor[0] < call[0]:
        fail("the expected lines are not in the expected order")

    # Edit from the bottom up so earlier indexes stay valid
    lines[call[0]] = NEW_CALL
    lines[anchor[0]:anchor[0]] = HELPER

    new_text = eol.join(lines)
    try:
        compile(new_text, str(PATH), "exec")
    except SyntaxError as e:
        fail(f"vector_indexer.py would have a syntax error after patching: {e}")

    backup = PATH.with_name(PATH.name + ".backup_embedfallback")
    if not backup.exists():
        shutil.copy2(PATH, backup)
    with open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)

    where = lambda needle: ", ".join(str(i + 1) for i, l in enumerate(new_text.split(eol)) if needle in l)
    print("DONE - long pieces now get a shortened embedding instead of being skipped.")
    print(f"  - helper added (line {where('async def _embed_with_fallback(')})")
    print(f"  - indexing loop uses it (line {where('await _embed_with_fallback(embed_query')})")
    print(f"  Backup of the original: {backup}")


if __name__ == "__main__":
    main()
