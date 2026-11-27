r"""
patch_http_client.py - reuse ONE HTTP connection for all Claude calls.

Change (only inside agent/src/eaip/core/llm_client.py):
  1. add a helper _get_shared_http_client() just above _call_anthropic()
  2. in _call_anthropic(): "async with httpx.AsyncClient(timeout=60.0) as client:"
     becomes "client = _get_shared_http_client()" and the lines inside move 4 spaces left.
Safety: backup first, stops if anything looks unexpected, syntax check, safe to run twice.
"""

import shutil
import sys
from pathlib import Path

PATH = Path("agent/src/eaip/core/llm_client.py")
WITH_PREFIX = "    async with httpx.AsyncClient(timeout=60.0) as client:"
NEW_LINE = "    client = _get_shared_http_client()  # reuse one connection (was: new AsyncClient per call)"

HELPER = '''# Shared HTTP client: built once per event loop and reused for every Claude call,
# instead of building a new client (and a new secure connection) each time.
_SHARED_HTTP_CLIENTS = None


def _get_shared_http_client():
    import asyncio
    import weakref
    global _SHARED_HTTP_CLIENTS
    if _SHARED_HTTP_CLIENTS is None:
        _SHARED_HTTP_CLIENTS = weakref.WeakKeyDictionary()
    loop = asyncio.get_running_loop()
    client = _SHARED_HTTP_CLIENTS.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(timeout=60.0)
        _SHARED_HTTP_CLIENTS[loop] = client
    return client


'''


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

    if "def _get_shared_http_client(" in text:
        print("Nothing to do - llm_client.py already uses the shared HTTP client.")
        return

    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(eol)

    try:
        fn_start = next(i for i, l in enumerate(lines) if l.startswith("async def _call_anthropic("))
    except StopIteration:
        fail("could not find 'async def _call_anthropic('")
    fn_end = next(
        (i for i in range(fn_start + 1, len(lines))
         if lines[i].startswith("def ") or lines[i].startswith("async def ")),
        len(lines),
    )

    hits = [i for i in range(fn_start, fn_end) if lines[i].startswith(WITH_PREFIX)]
    if len(hits) != 1:
        fail(f"expected the line '{WITH_PREFIX.strip()}' exactly once in _call_anthropic(), found {len(hits)}")
    w = hits[0]

    j = w + 1
    while j < fn_end and (lines[j].strip() == "" or lines[j].startswith("        ")):
        j += 1
    while j - 1 > w and lines[j - 1].strip() == "":
        j -= 1
    block = lines[w + 1:j]
    if not block or not any(l.strip() for l in block):
        fail("the block after 'async with httpx.AsyncClient' is empty or not indented as expected")
    if not any("client.post(" in l for l in block):
        fail("the block after 'async with httpx.AsyncClient' does not contain client.post(...)")

    new_block = [l[4:] if l.strip() else l for l in block]
    lines[w:j] = [NEW_LINE] + new_block
    lines[fn_start:fn_start] = HELPER.split("\n")[:-1]

    new_text = eol.join(lines)
    try:
        compile(new_text, str(PATH), "exec")
    except SyntaxError as e:
        fail(f"llm_client.py would have a syntax error after patching: {e}")

    backup = PATH.with_name(PATH.name + ".backup_httpclient")
    if not backup.exists():
        shutil.copy2(PATH, backup)
    with open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)

    print("DONE - Claude calls now reuse one shared HTTP connection.")
    print("  - added _get_shared_http_client() above _call_anthropic()")
    print(f"  - replaced the 'async with httpx.AsyncClient' line and moved {len(block)} lines 4 spaces left")
    print(f"  Backup of the original: {backup}")


if __name__ == "__main__":
    main()
