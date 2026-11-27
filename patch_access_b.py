import ast, re, shutil, sys
from pathlib import Path
AUTH = Path("agent/src/eaip/api/routes/auth.py")
ENG = Path("agent/src/eaip/engines/document_engine.py")
DOCS = Path("agent/src/eaip/api/routes/documents.py")
def fail(m):
    print("STOPPED - nothing was changed.\n  Reason: " + m); sys.exit(1)
def read(p):
    if not p.exists(): fail(str(p) + " not found. Run this from the project root folder.")
    with open(p, encoding="utf-8", newline="") as f: t = f.read()
    return t, ("\r\n" if "\r\n" in t else "\n")
def func(src, name):
    n = [x for x in ast.walk(ast.parse(src.replace("\r\n", "\n"))) if isinstance(x, ast.FunctionDef) and x.name == name]
    if len(n) != 1: fail("function %s not found" % name)
    return n[0]
changes = {}
a, ae = read(AUTH)
if "COMPANY_WIDE_DEPARTMENT" in a:
    print("NOTE     auth.py: already done")
else:
    fn = func(a, "_get_permitted_departments")
    L = a.split(ae)
    asg = [n for n in ast.walk(fn) if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "cross_dept_map" for t in n.targets)]
    perm = [n for n in ast.walk(fn) if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "permitted" for t in n.targets)]
    if len(asg) != 1 or len(perm) != 1: fail("auth.py: cross_dept_map / permitted not found as expected")
    s, e = asg[0].lineno - 1, asg[0].end_lineno
    ind = L[s][: len(L[s]) - len(L[s].lstrip())]
    p = perm[0].lineno - 1
    if L[p].strip() != "permitted = [department]": fail("auth.py: unexpected 'permitted' line: " + L[p].strip())
    already_strict = "STRICT DEPARTMENT ACCESS" in a
    if not already_strict:
        old = [ind + "# " + l.strip() for l in L[s:e]]
        L[s:e] = [ind + "# STRICT DEPARTMENT ACCESS: each department reads ONLY its own documents.",
                  ind + "# Super admins still see everything (handled above). Previous cross-department map kept below for reference:"] + old + [ind + "cross_dept_map = {}"]
    L[p] = ind + 'permitted = [department, "ALL"]  # COMPANY_WIDE_DEPARTMENT: documents in "ALL" are readable by everyone (level still applies)'
    new = ae.join(L); compile(new, str(AUTH), "exec")
    nn = new.replace("\r\n", "\n"); ns = {}
    exec(ast.get_source_segment(nn, func(nn, "_get_permitted_departments")), ns)
    f = ns["_get_permitted_departments"]
    assert sorted(f("HR", 2)) == ["ALL", "HR"] and sorted(f("FIN", 2)) == ["ALL", "FIN"] and f("MGMT", 5, True) == ["*"], "self-test failed"
    changes[AUTH] = (new, "strict departments + ALL  (test: HR=%s FIN=%s superadmin=%s)" % (sorted(f("HR", 2)), sorted(f("FIN", 2)), f("MGMT", 5, True)))
g, ge = read(ENG)
if "_allowed_context_department" in g:
    print("NOTE     document_engine.py: already done")
else:
    L = g.split(ge)
    i1 = [i for i, l in enumerate(L) if l.strip() == "_dept_filter = [context_department] if context_department else user.permitted_departments"]
    i2 = [i for i, l in enumerate(L) if l.strip() == "if context_department:" and i + 1 < len(L) and L[i + 1].strip() == "department_filter = [context_department]"]
    if len(i1) != 1 or len(i2) != 1: fail("document_engine.py: department selector lines not found as expected (%d, %d)" % (len(i1), len(i2)))
    L[i1[0]] = L[i1[0]].replace("if context_department else", "if _allowed_context_department(context_department, user) else")
    L[i2[0]] = L[i2[0]].replace("if context_department:", "if _allowed_context_department(context_department, user):")
    while L and L[-1].strip() == "": L.pop()
    L += ["", "",
          "def _allowed_context_department(department, user):",
          '    """True only if the user may read the department picked in the UI selector."""',
          "    if not department:",
          "        return False",
          '    permitted = getattr(user, "permitted_departments", None) or []',
          '    return bool(getattr(user, "is_super_admin", False) or "*" in permitted or department in permitted)',
          ""]
    new = ge.join(L); compile(new, str(ENG), "exec")
    changes[ENG] = (new, "department selector now checked against the user's allowed departments")
d, de = read(DOCS)
old_list = 'ALLOWED_DEPARTMENTS = ["MGMT", "HR", "IT", "FIN", "OTHERS", "ADMIN"]'
if '"ALL"' in d and "ALLOWED_DEPARTMENTS" in d:
    print("NOTE     documents.py: already done")
elif d.count(old_list) == 1:
    new = d.replace(old_list, 'ALLOWED_DEPARTMENTS = ["MGMT", "HR", "IT", "FIN", "OTHERS", "ADMIN", "ALL"]  # ALL = company-wide')
    compile(new, str(DOCS), "exec")
    changes[DOCS] = (new, 'department list now includes "ALL" (company-wide)')
else:
    fail("documents.py: ALLOWED_DEPARTMENTS line not found as expected")
for p, (txt, what) in changes.items():
    b = p.with_name(p.name + ".backup_accessB")
    if not b.exists(): shutil.copy2(p, b)
    with open(p, "w", encoding="utf-8", newline="") as fh: fh.write(txt)
    print("CHANGED  %-20s %s" % (p.name, what))
print("DONE")
