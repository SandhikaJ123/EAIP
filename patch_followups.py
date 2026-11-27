r"""
patch_followups.py - make the suggested follow-up questions use Haiku.

Changes (nothing else in either file is touched):
  1. agent/src/eaip/core/llm_client.py
       add "followup_suggestions" to HAIKU_INTENTS (the Haiku "guest list")
  2. agent/src/eaip/engines/__init__.py, inside _generate_followups_llm() only
       a) the import line also loads call_llm
       b) call_haiku(...) becomes call_llm(..., intent="followup_suggestions", ...)

Safety checks:
  - backups first (*.backup_followups), never overwriting an existing backup
  - stops without writing ANY file if an expected line is not found
  - checks both files for syntax errors before saving
  - running it twice does nothing the second time

Run from the project root:
    .\.venv\Scripts\python.exe patch_followups.py
"""

import shutil
import sys
from pathlib import Path

LLM_CLIENT = Path("agent/src/eaip/core/llm_client.py")
ENGINES = Path("agent/src/eaip/engines/__init__.py")

OLD_IMPORT = "from ..core.llm_client import call_haiku, LLMMessage"
NEW_IMPORT = "from ..core.llm_client import call_haiku, call_llm, LLMMessage"
OLD_CALL = "await call_haiku(messages, max_tokens=150, temperature=0.4)"
NEW_CALL = 'await call_llm(messages, intent="followup_suggestions", max_tokens=150, temperature=0.4)'


def fail(msg):
    print(f"STOPPED - nothing was changed.\n  Reason: {msg}")
    sys.exit(1)


def read(path):
    if not path.exists():
        fail(f"{path} not found. Run this from the project root folder.")
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()
    except UnicodeDecodeError:
        fail(f"{path} is not a UTF-8 text file, so it was not touched.")


def patch_llm_client(text, done):
    eol = "\r\n" if "\r\n" in text else "\n"
    start = text.find("HAIKU_INTENTS = {")
    if start == -1:
        fail("llm_client.py: could not find 'HAIKU_INTENTS = {'")
    close = text.find(eol + "}", start)
    if close == -1:
        fail("llm_client.py: could not find the closing '}' of HAIKU_INTENTS")
    if '"followup_suggestions"' in text[start:close]:
        done.append("llm_client.py: guest list already had followup_suggestions (skipped)")
        return text
    line = eol + '    "followup_suggestions",  # Suggested follow-up questions - Haiku for speed'
    done.append('llm_client.py: added "followup_suggestions" to HAIKU_INTENTS')
    return text[:close] + line + text[close:]


def patch_engines(text, done):
    start = text.find("async def _generate_followups_llm(")
    if start == -1:
        fail("engines/__init__.py: could not find _generate_followups_llm()")
    # The function ends where the next top-level def starts
    ends = [i for i in (text.find("\ndef ", start + 1), text.find("\nasync def ", start + 1)) if i != -1]
    end = min(ends) if ends else len(text)
    body = text[start:end]

    if NEW_CALL in body:
        done.append("engines/__init__.py: suggestions already use followup_suggestions (skipped)")
        return text

    if body.count(OLD_IMPORT) != 1:
        fail(f"engines/__init__.py: expected the line '{OLD_IMPORT}' once inside _generate_followups_llm()")
    if body.count(OLD_CALL) != 1:
        fail(f"engines/__init__.py: expected '{OLD_CALL}' once inside _generate_followups_llm()")

    body = body.replace(OLD_IMPORT, NEW_IMPORT).replace(OLD_CALL, NEW_CALL)
    done.append("engines/__init__.py: import line now also loads call_llm")
    done.append('engines/__init__.py: suggestions now call call_llm(..., intent="followup_suggestions")')
    return text[:start] + body + text[end:]


def main():
    done = []
    llm_old = read(LLM_CLIENT)
    eng_old = read(ENGINES)

    llm_new = patch_llm_client(llm_old, done)
    eng_new = patch_engines(eng_old, done)

    if llm_new == llm_old and eng_new == eng_old:
        print("Nothing to do - both files already have the changes.")
        for d in done:
            print("  -", d)
        return

    for path, text in ((LLM_CLIENT, llm_new), (ENGINES, eng_new)):
        try:
            compile(text, str(path), "exec")
        except SyntaxError as e:
            fail(f"{path} would have a syntax error after patching: {e}")

    for path, old, new in ((LLM_CLIENT, llm_old, llm_new), (ENGINES, eng_old, eng_new)):
        if new == old:
            continue
        backup = path.with_name(path.name + ".backup_followups")
        if not backup.exists():
            shutil.copy2(path, backup)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new)

    print("DONE - suggested questions will now use Haiku.")
    for d in done:
        print("  -", d)
    print("  Backups: *.backup_followups next to each changed file")


if __name__ == "__main__":
    main()
