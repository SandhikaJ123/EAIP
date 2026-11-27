r"""
patch_answer_question.py - answer what the user ASKED, not the expanded rewrite.

Problem: document_query() receives the enriched question ("User wants to ...
including A, B, C, D") and passes it to the answer writer, so answers list
A, B, C, D and say "not found" for topics the user never asked about.

Changes (only in agent/src/eaip/engines/document_engine.py):
  1. In document_query(): add _answer_question = raw_query (what the user typed),
     falling back to query when raw_query is empty, plus one log line.
  2. In document_query(): the 2 calls generate_with_context(query, ...) use
     _answer_question instead.
  3. In document_query(): the self-correction retry "Question: {query}" uses
     _answer_question.
  4. In generate_with_context(): rule 4 now says to mention missing information
     only for what the user asked about.
Search, reranking and all checks still use the enriched question (unchanged).

Safety: backup first (*.backup_answerq), stops without writing if anything
looks unexpected, syntax check before saving, safe to run twice.

Run from the project root:
    .\.venv\Scripts\python.exe patch_answer_question.py
"""

import shutil
import sys
from pathlib import Path

PATH = Path("agent/src/eaip/engines/document_engine.py")

OLD_GEN = "await generate_with_context(query, chunks, user, intent, compressed_history, db)"
NEW_GEN = "await generate_with_context(_answer_question, chunks, user, intent, compressed_history, db)"
OLD_RETRY = 'f"Question: {query}"'
NEW_RETRY = 'f"Question: {_answer_question}"'
OLD_RULE = "4. If partial information exists, clearly mark what IS and IS NOT found"
NEW_RULE = (
    "4. If partial information exists for what the user asked, clearly mark what IS and IS NOT found. "
    "Only mention missing information for things the user actually asked about - "
    "never list other topics as \"not found\""
)

ANSWER_BLOCK = [
    "    # The question to ANSWER is what the user typed (raw_query), not the enriched",
    "    # version used for searching. The enriched version adds extra topics",
    "    # (\"including X, Y, Z\"), which made answers list unasked topics as \"not found\".",
    "    _answer_question = raw_query.strip() if raw_query and raw_query.strip() else query",
    "    logger.info(\"answer_question_selected\",",
    "                used_original=bool(raw_query and raw_query.strip()),",
    "                answer_question=_answer_question[:80])",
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

    if "_answer_question = " in text:
        print("Nothing to do - document_engine.py already answers the original question.")
        return

    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(eol)

    # Locate document_query() and where it ends (next top-level def)
    try:
        fs = next(i for i, l in enumerate(lines) if l.startswith("async def document_query("))
    except StopIteration:
        fail("could not find 'async def document_query('")
    fe = next((i for i in range(fs + 1, len(lines))
               if lines[i].startswith("def ") or lines[i].startswith("async def ")), len(lines))

    # 1. Insert _answer_question just before the first "    try:" followed by
    #    "        settings = get_settings()" inside document_query()
    tries = [i for i in range(fs, fe - 1)
             if lines[i].rstrip() == "    try:" and lines[i + 1].strip() == "settings = get_settings()"]
    if len(tries) != 1:
        fail(f"expected one 'try: / settings = get_settings()' at the start of document_query(), found {len(tries)}")
    t = tries[0]

    # 2 and 3. Count the lines to change inside document_query()
    gen_idx = [i for i in range(fs, fe) if OLD_GEN in lines[i]]
    if len(gen_idx) != 2:
        fail(f"expected 2 calls '{OLD_GEN}' in document_query(), found {len(gen_idx)}")
    retry_idx = [i for i in range(fs, fe) if OLD_RETRY in lines[i]]
    if len(retry_idx) != 1:
        fail(f"expected 1 line with '{OLD_RETRY}' in document_query(), found {len(retry_idx)}")

    # 4. Rule 4 (in generate_with_context, anywhere in the file)
    rule_idx = [i for i, l in enumerate(lines) if OLD_RULE in l]
    if len(rule_idx) != 1:
        fail(f"expected the rule '{OLD_RULE}' exactly once, found {len(rule_idx)}")

    # Apply line edits (positions above the insertion point are unaffected;
    # do edits first, insertion last, to keep indexes valid)
    for i in gen_idx:
        lines[i] = lines[i].replace(OLD_GEN, NEW_GEN)
    for i in retry_idx:
        lines[i] = lines[i].replace(OLD_RETRY, NEW_RETRY)
    for i in rule_idx:
        lines[i] = lines[i].replace(OLD_RULE, NEW_RULE)
    lines[t:t] = ANSWER_BLOCK

    new_text = eol.join(lines)
    try:
        compile(new_text, str(PATH), "exec")
    except SyntaxError as e:
        fail(f"document_engine.py would have a syntax error after patching: {e}")

    backup = PATH.with_name(PATH.name + ".backup_answerq")
    if not backup.exists():
        shutil.copy2(PATH, backup)
    with open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)

    where = lambda needle: ", ".join(str(i + 1) for i, l in enumerate(lines) if needle in l)
    print("DONE - answers now use the user's original question.")
    print(f"  - added _answer_question at line {where('_answer_question = ')} (start of document_query)")
    print(f"  - 2 answer calls now use _answer_question (lines {where(NEW_GEN)})")
    print(f"  - self-correction retry now uses _answer_question (line {where(NEW_RETRY)})")
    print(f"  - rule 4 now limits 'not found' notes to what was asked (line {where(NEW_RULE)})")
    print(f"  Backup of the original: {backup}")


if __name__ == "__main__":
    main()
