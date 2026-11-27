r"""
patch_cache_scope.py - cached answers must respect who is asking.

Problem: in process_query() (agent/src/eaip/engines/__init__.py) the answer cache
is checked BEFORE the permission-filtered search, and it is keyed only on the
department DROPDOWN. So an answer built from a Confidential document for one
user could be returned to another user who is not allowed to see it.

Changes (only in agent/src/eaip/engines/__init__.py):
  1. right after "semantic_cache = get_semantic_cache()" add _cache_scope, built from:
       dropdown department | user id | permitted departments | permitted levels
  2. semantic_cache.get(...): department=context_department or ""  ->  department=_cache_scope
  3. semantic_cache.put(...): department=context_department or ""  ->  department=_cache_scope
Nothing else is touched.

Safety: backup first (*.backup_cachescope), stops without writing if anything
looks unexpected, syntax check before saving, safe to run twice.

Run from the project root:
    .\.venv\Scripts\python.exe patch_cache_scope.py
"""

import shutil
import sys
from pathlib import Path

PATH = Path("agent/src/eaip/engines/__init__.py")
ANCHOR = "    semantic_cache = get_semantic_cache()"
OLD_DEPT = 'department=context_department or "",'
NEW_DEPT = "department=_cache_scope,  # user + permissions + dept filter (was: dropdown dept only)"

SCOPE_BLOCK = [
    "",
    "    # Cache scope: a cached answer is only reused for the SAME user with the SAME",
    "    # permissions and the same department filter. The cache check runs BEFORE the",
    "    # permission-filtered search, so without this an answer built from a",
    "    # Confidential document could be returned to a user who may not see it.",
    '    _cache_user_id = str(getattr(user, "user_id", None) or getattr(user, "id", None) or "")',
    '    _cache_perm_depts = ",".join(sorted(str(d) for d in (getattr(user, "permitted_departments", None) or [])))',
    '    _cache_perm_levels = ",".join(sorted(str(l) for l in (getattr(user, "permitted_levels", None) or [])))',
    "    _cache_scope = (",
    "        f\"{context_department or ''}|user:{_cache_user_id}\"",
    '        f"|depts:{_cache_perm_depts}|levels:{_cache_perm_levels}"',
    "    )",
]


def fail(msg):
    print(f"STOPPED - nothing was changed.\n  Reason: {msg}")
    sys.exit(1)


def replace_dept_in_call(lines, call_marker, label):
    """Inside the call starting at the line containing call_marker, replace OLD_DEPT once."""
    hits = [i for i, l in enumerate(lines) if call_marker in l]
    if len(hits) != 1:
        fail(f"expected '{call_marker}' exactly once, found {len(hits)}")
    start = hits[0]
    for i in range(start + 1, min(start + 12, len(lines))):
        if lines[i].strip() == OLD_DEPT:
            indent = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
            lines[i] = indent + NEW_DEPT
            return f"{label}: department now uses _cache_scope (line {i + 1})"
        if lines[i].strip().startswith(")"):
            break
    fail(f"could not find '{OLD_DEPT}' inside the {label} call")


def main():
    if not PATH.exists():
        fail(f"{PATH} not found. Run this from the project root folder.")
    try:
        with open(PATH, encoding="utf-8", newline="") as f:
            text = f.read()
    except UnicodeDecodeError:
        fail(f"{PATH} is not a UTF-8 text file, so it was not touched.")

    if "_cache_scope = (" in text:
        print("Nothing to do - the cache already uses _cache_scope.")
        return

    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(eol)
    done = []

    # 1. scope block right after the single "semantic_cache = get_semantic_cache()" line
    anchors = [i for i, l in enumerate(lines) if l.rstrip() == ANCHOR]
    if len(anchors) != 1:
        fail(f"expected the line '{ANCHOR.strip()}' exactly once, found {len(anchors)}")
    a = anchors[0]
    lines[a + 1:a + 1] = SCOPE_BLOCK
    done.append(f"added _cache_scope after line {a + 1} (semantic_cache = get_semantic_cache())")

    # 2 and 3. the get() and put() calls
    done.append(replace_dept_in_call(lines, "await semantic_cache.get(", "cache CHECK (get)"))
    done.append(replace_dept_in_call(lines, "await semantic_cache.put(", "cache SAVE (put)"))

    new_text = eol.join(lines)
    try:
        compile(new_text, str(PATH), "exec")
    except SyntaxError as e:
        fail(f"__init__.py would have a syntax error after patching: {e}")

    backup = PATH.with_name(PATH.name + ".backup_cachescope")
    if not backup.exists():
        shutil.copy2(PATH, backup)
    with open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)

    print("DONE - cached answers are now scoped to the user and their permissions.")
    for d in done:
        print("  -", d)
    print(f"  Backup of the original: {backup}")


if __name__ == "__main__":
    main()
