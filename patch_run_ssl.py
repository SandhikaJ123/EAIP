import ast, shutil, sys
from pathlib import Path
P = Path("run_eaip.py")
def fail(m):
    print("STOPPED - nothing was changed.\n  Reason: " + m); sys.exit(1)
if not P.exists():
    fail("run_eaip.py not found. Run this from the project root folder.")
with open(P, encoding="utf-8", newline="") as _f:
    src = _f.read()
if "EAIP_SSL_KEYFILE" in src:
    print("Nothing to do - run_eaip.py already supports HTTPS."); sys.exit(0)
tree = ast.parse(src.replace("\r\n", "\n"))
calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
         and n.func.attr == "run" and isinstance(n.func.value, ast.Name) and n.func.value.id == "uvicorn"]
if len(calls) != 1:
    fail("expected exactly one uvicorn.run(...) call, found %d" % len(calls))
call = calls[0]
if any(k.arg in ("ssl_keyfile", "ssl_certfile") for k in call.keywords):
    fail("uvicorn.run(...) already has ssl settings")
stmt = next(n for n in ast.walk(tree) if isinstance(n, ast.stmt) and n.lineno <= call.lineno and n.end_lineno >= call.end_lineno and not hasattr(n, "body"))
lines = src.splitlines(keepends=True)
el, ec = call.end_lineno - 1, call.end_col_offset - 1
before = "".join(lines[:el]) + lines[el][:ec]
needs_comma = not before.rstrip().endswith(("(", ","))
ins = (", " if needs_comma else " ") + "ssl_keyfile=ssl_keyfile, ssl_certfile=ssl_certfile"
lines[el] = lines[el][:ec] + ins + lines[el][ec:]
sl = stmt.lineno - 1
indent = lines[sl][: len(lines[sl]) - len(lines[sl].lstrip())]
eol = "\r\n" if "\r\n" in src else "\n"
block = [
    "# HTTPS (optional): certificate paths from .env, e.g. EAIP_SSL_KEYFILE / EAIP_SSL_CERTFILE",
    "try:",
    "    from dotenv import load_dotenv",
    "    load_dotenv(project_root / \".env\")",
    "except ImportError:",
    "    pass",
    "ssl_keyfile = os.getenv(\"EAIP_SSL_KEYFILE\") or None",
    "ssl_certfile = os.getenv(\"EAIP_SSL_CERTFILE\") or None",
    "print(\"HTTPS certificate:\", ssl_certfile or \"(none - running on http)\")",
]
lines[sl:sl] = [indent + b + eol for b in block]
new = "".join(lines)
compile(new, str(P), "exec")
backup = P.with_name(P.name + ".backup_ssl")
if not backup.exists():
    shutil.copy2(P, backup)
with open(P, "w", encoding="utf-8", newline="") as _f:
    _f.write(new)
print("DONE - run_eaip.py now reads .env and uses EAIP_SSL_KEYFILE / EAIP_SSL_CERTFILE when set.")
print("  Backup of the original: " + str(backup))
