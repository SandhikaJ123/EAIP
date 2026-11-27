import re, shutil, sys
from pathlib import Path

PUBLIC = "https://eaip.tpfsoftware.com"
AUTH_MS = Path("agent/src/eaip/api/routes/auth_microsoft.py")
AUTH = Path("agent/src/eaip/api/routes/auth.py")
CONFIG = Path("agent/src/eaip/config.py")
MAIN = Path("agent/src/eaip/api/main.py")
LOGIN = Path("frontend/src/pages/Login.tsx")
ENV = Path(".env")


def fail(m):
    print("STOPPED - nothing was changed.\n  Reason: " + m)
    sys.exit(1)


def read(p):
    if not p.exists():
        fail(str(p) + " not found. Run this from the project root folder.")
    with open(p, encoding="utf-8", newline="") as f:
        t = f.read()
    return t, ("\r\n" if "\r\n" in t else "\n")


def indent_of(line):
    return line[: len(line) - len(line.lstrip())]


ms, ms_eol = read(AUTH_MS)
au, _ = read(AUTH)
cf, cf_eol = read(CONFIG)
mn, mn_eol = read(MAIN)
lg, lg_eol = read(LOGIN)
ev, ev_eol = read(ENV)

for fn in ("create_access_token", "create_refresh_token"):
    if "def " + fn not in au:
        fail("V2's auth.py has no '%s', which auth_microsoft.py needs" % fn)

changes = {}
notes = []

L = ms.split(ms_eol)
r = [i for i, l in enumerate(L) if l.strip() == 'REDIRECT_URI = "https://localhost:8000/api/v1/auth/microsoft/callback"']
f = [i for i, l in enumerate(L) if l.strip() == 'FRONTEND_URL = "https://localhost:4554"']
if "EAIP_FRONTEND_URL" in ms:
    notes.append("auth_microsoft.py: addresses already configurable")
elif len(r) == 1 and len(f) == 1 and r[0] < f[0]:
    L[f[0]] = indent_of(L[f[0]]) + 'FRONTEND_URL = _os.getenv("EAIP_FRONTEND_URL", "https://localhost:4554").rstrip("/")'
    L[r[0]:r[0] + 1] = [indent_of(L[r[0]]) + "import os as _os",
                        indent_of(L[r[0]]) + 'REDIRECT_URI = _os.getenv("EAIP_PUBLIC_API_URL", "https://localhost:8000").rstrip("/") + "/api/v1/auth/microsoft/callback"']
    changes[AUTH_MS] = (ms_eol.join(L), "addresses now read EAIP_PUBLIC_API_URL / EAIP_FRONTEND_URL")
else:
    fail("auth_microsoft.py: REDIRECT_URI / FRONTEND_URL lines not found as expected")

if "sso_tenant_id" in cf:
    notes.append("config.py: SSO settings already present")
else:
    L = cf.split(cf_eol)
    j = [i for i, l in enumerate(L) if l.lstrip().startswith("jwt_secret_key:")]
    if len(j) != 1:
        fail("config.py: expected one 'jwt_secret_key:' line, found %d" % len(j))
    ind = indent_of(L[j[0]])
    L[j[0]:j[0]] = [ind + "# --- MICROSOFT SSO LOGIN (optional; password login works without these) --",
                    ind + 'sso_tenant_id: str = Field(default="", description="Entra tenant ID for SSO")',
                    ind + 'sso_client_id: str = Field(default="", description="Entra app client ID for SSO")',
                    ind + 'sso_client_secret: str = Field(default="", description="Entra client secret for SSO")']
    changes[CONFIG] = (cf_eol.join(L), "3 SSO settings added above jwt_secret_key")

if "auth_microsoft" in mn:
    notes.append("main.py: SSO routes already switched on")
else:
    L = mn.split(mn_eol)
    imp = [i for i, l in enumerate(L) if re.match(r"\s*from \.routes import auth,", l)]
    inc = [i for i, l in enumerate(L) if "app.include_router(auth.router" in l]
    if len(imp) != 1 or len(inc) != 1:
        fail("main.py: expected one 'from .routes import auth,' and one 'app.include_router(auth.router' line")
    L[imp[0]] = L[imp[0]].replace("import auth,", "import auth, auth_microsoft,", 1)
    L.insert(inc[0] + 1, indent_of(L[inc[0]]) + 'app.include_router(auth_microsoft.router, prefix="/api/v1", tags=["Auth - Microsoft SSO"])')
    changes[MAIN] = (mn_eol.join(L), "SSO routes imported and switched on")

old_btn = "https://localhost:8000/api/v1/auth/microsoft/login"
if "/api/v1/auth/microsoft/login" not in lg:
    notes.append("Login.tsx: NO Microsoft button found - paste V1's Login.tsx first, then run this again")
elif old_btn in lg:
    changes[LOGIN] = (lg.replace(old_btn, "/api/v1/auth/microsoft/login"), "Microsoft button uses a relative address")
else:
    notes.append("Login.tsx: Microsoft button already uses a relative address")

add = []
for k, v in (("EAIP_PUBLIC_API_URL", PUBLIC), ("EAIP_FRONTEND_URL", PUBLIC),
             ("SSO_TENANT_ID", ""), ("SSO_CLIENT_ID", ""), ("SSO_CLIENT_SECRET", "")):
    if not re.search(r"(?m)^" + k + "=", ev):
        add.append(k + "=" + v)
if add:
    tail = "" if ev.endswith(("\n", "\r\n")) else ev_eol
    changes[ENV] = (ev + tail + ev_eol.join(["", "# --- Microsoft SSO (server) ---"] + add) + ev_eol,
                    "added: " + ", ".join(a.split("=")[0] for a in add))
else:
    notes.append(".env: SSO settings already present")

for p, (txt, _) in changes.items():
    if p.suffix == ".py":
        try:
            compile(txt, str(p), "exec")
        except SyntaxError as e:
            fail("%s would have a syntax error: %s" % (p.name, e))
for p, (txt, what) in changes.items():
    b = p.with_name(p.name + ".backup_sso")
    if not b.exists():
        shutil.copy2(p, b)
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(txt)
    print("CHANGED  %-28s %s" % (p.name, what))
for n in notes:
    print("NOTE     " + n)
print("DONE - backups saved as *.backup_sso")
