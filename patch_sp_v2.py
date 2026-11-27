import shutil, sys
from pathlib import Path
P = Path("agent/src/eaip/api/routes/sharepoint.py")
def fail(m):
    print("STOPPED - nothing was changed.\n  Reason: " + m); sys.exit(1)
if not P.exists():
    fail(str(P) + " not found. Run this from the project root folder.")
with open(P, encoding="utf-8", newline="") as f:
    s = f.read()
if "_eaip_frontend_url" in s:
    print("Nothing to do - sharepoint.py already uses the .env addresses."); sys.exit(0)
eol = "\r\n" if "\r\n" in s else "\n"
L = s.split(eol)
n_api = n_front = 0
for i, l in enumerate(L):
    if "http://localhost:8000/api/v1/sharepoint/callback" in l:
        new = l.replace('f"http://localhost:8000', 'f"{_eaip_public_api_url()}')
        if new == l:
            new = l.replace('"http://localhost:8000', 'f"{_eaip_public_api_url()}')
        n_api += new != l; L[i] = new
    elif "http://localhost:5900" in l:
        new = l.replace('f"http://localhost:5900', 'f"{_eaip_frontend_url()}')
        if new == l:
            new = l.replace('"http://localhost:5900', 'f"{_eaip_frontend_url()}')
        n_front += new != l; L[i] = new
if n_api != 2 or n_front != 4:
    fail("expected 2 callback and 4 return addresses, found %d and %d" % (n_api, n_front))
while L and L[-1].strip() == "":
    L.pop()
L += ["", "",
      "def _eaip_public_api_url():",
      '    """Base address for SharePoint callbacks (EAIP_PUBLIC_API_URL in .env)."""',
      "    import os",
      '    return os.getenv("EAIP_PUBLIC_API_URL", "http://localhost:8000").rstrip("/")',
      "", "",
      "def _eaip_frontend_url():",
      '    """Where users return after SharePoint sign-in (EAIP_FRONTEND_URL in .env)."""',
      "    import os",
      '    return os.getenv("EAIP_FRONTEND_URL", "http://localhost:5900").rstrip("/")',
      ""]
new = eol.join(L)
compile(new, str(P), "exec")
b = P.with_name(P.name + ".backup_sp")
if not b.exists():
    shutil.copy2(P, b)
with open(P, "w", encoding="utf-8", newline="") as f:
    f.write(new)
print("DONE - sharepoint.py now uses EAIP_PUBLIC_API_URL / EAIP_FRONTEND_URL (2 callback + 4 return addresses).")
print("  Backup of the original: " + str(b))
