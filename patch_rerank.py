r"""
patch_rerank.py - make reranking faster: Haiku instead of Sonnet, one round instead of three.

Changes (nothing else is touched):
  1. agent/src/eaip/core/llm_client.py
       add "rerank_scoring" to HAIKU_INTENTS (the Haiku "guest list")
  2. agent/src/eaip/core/cross_encoder_rerank.py
       a) import line also loads call_llm
       b) _score_relevance(): call_haiku(...) -> call_llm(..., intent="rerank_scoring")
       c) rerank_with_llm(): batch_size = 3 -> 10 (score up to 10 chunks at once)

Safety checks:
  - backups first (*.backup_rerank), never overwriting an existing backup
  - stops without writing ANY file if an expected line is not found
  - checks both files for syntax errors before saving
  - running it twice does nothing the second time

Run from the project root:
    .\.venv\Scripts\python.exe patch_rerank.py
"""

import shutil
import sys
from pathlib import Path

LLM_CLIENT = Path("agent/src/eaip/core/llm_client.py")
RERANK = Path("agent/src/eaip/core/cross_encoder_rerank.py")
LABEL = "rerank_scoring"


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


def function_body(text, header):
    """Return (start, end) of a top-level function, from its header to the next top-level def."""
    start = text.find(header)
    if start == -1:
        return -1, -1
    ends = [i for i in (text.find("\ndef ", start + 1), text.find("\nasync def ", start + 1)) if i != -1]
    return start, (min(ends) if ends else len(text))


def patch_llm_client(text, done):
    eol = "\r\n" if "\r\n" in text else "\n"
    start = text.find("HAIKU_INTENTS = {")
    if start == -1:
        fail("llm_client.py: could not find 'HAIKU_INTENTS = {'")
    close = text.find(eol + "}", start)
    if close == -1:
        fail("llm_client.py: could not find the closing '}' of HAIKU_INTENTS")
    if f'"{LABEL}"' in text[start:close]:
        done.append(f"llm_client.py: guest list already had {LABEL} (skipped)")
        return text
    line = eol + f'    "{LABEL}",  # Reranking relevance scores (0-10) - Haiku for speed'
    done.append(f'llm_client.py: added "{LABEL}" to HAIKU_INTENTS')
    return text[:close] + line + text[close:]


def patch_rerank(text, done):
    eol = "\r\n" if "\r\n" in text else "\n"

    # a) import line
    old_imp = "from .llm_client import call_haiku, LLMMessage"
    new_imp = "from .llm_client import call_haiku, call_llm, LLMMessage"
    if new_imp in text:
        done.append("cross_encoder_rerank.py: import already loads call_llm (skipped)")
    elif text.count(old_imp) == 1:
        text = text.replace(old_imp, new_imp)
        done.append("cross_encoder_rerank.py: import line now also loads call_llm")
    else:
        fail(f"cross_encoder_rerank.py: expected the line '{old_imp}' exactly once")

    # b) the scoring call inside _score_relevance()
    s, e = function_body(text, "async def _score_relevance(")
    if s == -1:
        fail("cross_encoder_rerank.py: could not find _score_relevance()")
    body = text[s:e]
    old_call = eol.join([
        "        response, cost = await call_haiku(",
        "            messages=messages,",
        "            max_tokens=10,",
    ])
    new_call = eol.join([
        "        response, cost = await call_llm(",
        "            messages,",
        f'            intent="{LABEL}",',
        "            max_tokens=10,",
    ])
    if new_call in body:
        done.append("cross_encoder_rerank.py: scoring already uses rerank_scoring (skipped)")
    elif body.count(old_call) == 1:
        text = text[:s] + body.replace(old_call, new_call) + text[e:]
        done.append(f'cross_encoder_rerank.py: scoring now calls call_llm(..., intent="{LABEL}")')
    else:
        fail("cross_encoder_rerank.py: could not find the call_haiku(...) block in _score_relevance()")

    # c) batch size inside rerank_with_llm()
    s, e = function_body(text, "async def rerank_with_llm(")
    if s == -1:
        fail("cross_encoder_rerank.py: could not find rerank_with_llm()")
    body = text[s:e]
    old_b = "    batch_size = 3" + eol
    new_b = "    batch_size = 10  # score up to 10 chunks at once (was 3, for local models)" + eol
    if new_b in body:
        done.append("cross_encoder_rerank.py: batch_size already 10 (skipped)")
    elif body.count(old_b) == 1:
        text = text[:s] + body.replace(old_b, new_b) + text[e:]
        done.append("cross_encoder_rerank.py: batch_size 3 -> 10 (one round instead of three)")
    else:
        fail("cross_encoder_rerank.py: could not find 'batch_size = 3' in rerank_with_llm()")

    return text


def main():
    done = []
    llm_old, rr_old = read(LLM_CLIENT), read(RERANK)
    llm_new = patch_llm_client(llm_old, done)
    rr_new = patch_rerank(rr_old, done)

    if llm_new == llm_old and rr_new == rr_old:
        print("Nothing to do - both files already have the changes.")
        for d in done:
            print("  -", d)
        return

    for path, text in ((LLM_CLIENT, llm_new), (RERANK, rr_new)):
        try:
            compile(text, str(path), "exec")
        except SyntaxError as e:
            fail(f"{path} would have a syntax error after patching: {e}")

    for path, old, new in ((LLM_CLIENT, llm_old, llm_new), (RERANK, rr_old, rr_new)):
        if new == old:
            continue
        backup = path.with_name(path.name + ".backup_rerank")
        if not backup.exists():
            shutil.copy2(path, backup)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new)

    print("DONE - reranking now uses Haiku, all chunks in one round.")
    for d in done:
        print("  -", d)
    print("  Backups: *.backup_rerank next to each changed file")


if __name__ == "__main__":
    main()
