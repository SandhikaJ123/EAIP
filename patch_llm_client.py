r"""
patch_llm_client.py - adds two small things to agent/src/eaip/core/llm_client.py

  1. "query_understanding" to the HAIKU_INTENTS list (the Haiku "guest list")
  2. a new helper function call_understanding() after call_sonnet()

Nothing else in the file is changed. Safety checks:
  - makes a backup first (llm_client.py.backup_haiku)
  - stops without writing if it cannot find the expected places
  - checks the new file has no syntax errors before saving it
  - running it twice does nothing the second time

Run from the project root:
    .\.venv\Scripts\python.exe patch_llm_client.py
"""

import shutil
import sys
from pathlib import Path

PATH = Path("agent/src/eaip/core/llm_client.py")

NEW_HELPER = '''

async def call_understanding(
    messages: list[LLMMessage],
    max_tokens: int = 800,
    temperature: float = 0.0,
) -> tuple[str, float]:
    """Call Haiku for the query understanding step only."""
    return await call_llm(messages, intent="query_understanding", max_tokens=max_tokens, temperature=temperature)'''


def fail(msg):
    print(f"STOPPED - nothing was changed.\n  Reason: {msg}")
    sys.exit(1)


def main():
    if not PATH.exists():
        fail(f"{PATH} not found. Run this from the project root folder.")

    with open(PATH, encoding="utf-8", newline="") as f:
        text = f.read()
    eol = "\r\n" if "\r\n" in text else "\n"
    original = text
    done = []

    # 1. Add "query_understanding" to HAIKU_INTENTS
    start = text.find("HAIKU_INTENTS = {")
    if start == -1:
        fail("could not find 'HAIKU_INTENTS = {'")
    close = text.find(eol + "}", start)
    if close == -1:
        fail("could not find the closing '}' of HAIKU_INTENTS")
    if '"query_understanding"' in text[start:close]:
        done.append("guest list already had query_understanding (skipped)")
    else:
        line = eol + '    "query_understanding",  # Query understanding step - Haiku for speed'
        text = text[:close] + line + text[close:]
        done.append('added "query_understanding" to HAIKU_INTENTS')

    # 2. Add call_understanding() right after call_sonnet()
    if "def call_understanding(" in text:
        done.append("call_understanding already existed (skipped)")
    else:
        fn = text.find("async def call_sonnet(")
        if fn == -1:
            fail("could not find 'async def call_sonnet('")
        ret = text.find('return await call_llm(messages, intent="doc_compare"', fn)
        if ret == -1:
            fail("could not find the return line of call_sonnet")
        end = text.find(eol, ret)
        if end == -1:
            end = len(text)
        text = text[:end] + NEW_HELPER.replace("\n", eol) + text[end:]
        done.append("added call_understanding() after call_sonnet()")

    if text == original:
        print("Nothing to do - the file already has both changes.")
        return

    try:
        compile(text, str(PATH), "exec")
    except SyntaxError as e:
        fail(f"the patched file would have a syntax error: {e}")

    backup = PATH.with_name(PATH.name + ".backup_haiku")
    if not backup.exists():
        shutil.copy2(PATH, backup)
    with open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(text)

    print("DONE - llm_client.py updated.")
    for d in done:
        print("  -", d)
    print(f"  Backup of the original: {backup}")


if __name__ == "__main__":
    main()
