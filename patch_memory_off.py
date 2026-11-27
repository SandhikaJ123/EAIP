import ast, shutil, sys
from pathlib import Path
CONV = Path("agent/src/eaip/api/routes/conversations.py")
CHAT = Path("frontend/src/pages/Chat.tsx")
def fail(m):
    print("STOPPED - nothing was changed.\n  Reason: " + m); sys.exit(1)
def read(p):
    if not p.exists(): fail(str(p) + " not found. Run this from the project root folder.")
    with open(p, encoding="utf-8", newline="") as f: t = f.read()
    return t, ("\r\n" if "\r\n" in t else "\n")
conv, ceol = read(CONV); chat, teol = read(CHAT)
changes = {}
if "EAIP_USER_MEMORY" in conv:
    print("NOTE     conversations.py: already switched")
else:
    tree = ast.parse(conv.replace("\r\n", "\n"))
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
            and isinstance(n.value.func, ast.Attribute) and n.value.func.attr == "create_task"
            and n.value.args and isinstance(n.value.args[0], ast.Call)
            and getattr(n.value.args[0].func, "id", "") == "_extract_memories_background"]
    if len(hits) != 1: fail("expected 1 memory task line in conversations.py, found %d" % len(hits))
    s, e = hits[0].lineno - 1, hits[0].end_lineno
    L = conv.split(ceol)
    ind = L[s][: len(L[s]) - len(L[s].lstrip())]
    L[s:e] = [ind + 'if __import__("os").getenv("EAIP_USER_MEMORY", "false").lower() == "true":  # user memory is OFF unless enabled in .env'] + ["    " + l if l.strip() else l for l in L[s:e]]
    new = ceol.join(L); compile(new, str(CONV), "exec")
    changes[CONV] = (new, "memory saving now OFF (set EAIP_USER_MEMORY=true in .env to turn it back on)")
if "Memory Section (hidden" in chat:
    print("NOTE     Chat.tsx: already hidden")
else:
    L = chat.split(teol)
    c = [i for i, l in enumerate(L) if l.strip() == "{/* Memory Section */}"]
    o = [i for i, l in enumerate(L) if l.strip() == "{showMemories && ("]
    if len(c) != 1 or len(o) != 1 or not c[0] < o[0]: fail("Chat.tsx: memory section not found as expected")
    ind_o = L[o[0]][: len(L[o[0]]) - len(L[o[0]].lstrip())]
    close = next((i for i in range(o[0] + 1, len(L)) if L[i] == ind_o + ")}"), None)
    if close is None: fail("Chat.tsx: end of the memory list not found")
    if "What I know about you" not in teol.join(L[c[0]:close]): fail("Chat.tsx: unexpected memory section content")
    ind_c = L[c[0]][: len(L[c[0]]) - len(L[c[0]].lstrip())]
    L.insert(close + 1, ind_c + "</>)}")
    L[c[0]] = ind_c + "{/* Memory Section (hidden: user memory is switched off) */}"
    L.insert(c[0] + 1, ind_c + "{false && (<>")
    changes[CHAT] = (teol.join(L), "'What I know about you' hidden")
for p, (txt, what) in changes.items():
    b = p.with_name(p.name + ".backup_memory")
    if not b.exists(): shutil.copy2(p, b)
    with open(p, "w", encoding="utf-8", newline="") as f: f.write(txt)
    print("CHANGED  %-20s %s" % (p.name, what))
print("DONE")
