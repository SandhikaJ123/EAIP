import shutil
import sys
from pathlib import Path

AUTH = Path("agent/src/eaip/api/routes/auth_microsoft.py")
SP = Path("agent/src/eaip/api/routes/sharepoint.py")

AUTH_OLD_REDIRECT = 'REDIRECT_URI = "https://localhost:8000/api/v1/auth/microsoft/callback"'
AUTH_NEW_REDIRECT = [
    "import os as _os  # EAIP_PUBLIC_API_URL / EAIP_FRONTEND_URL can be set in .env (server address)",
    'REDIRECT_URI = _os.getenv("EAIP_PUBLIC_API_URL", "https://localhost:8000").rstrip("/") + "/api/v1/auth/microsoft/callback"',
]
AUTH_OLD_FRONTEND = 'FRONTEND_URL = "https://localhost:4554"'
AUTH_NEW_FRONTEND = 'FRONTEND_URL = _os.getenv("EAIP_FRONTEND_URL", "https://localhost:4554").rstrip("/")'

SP_HELPERS = [
    "",
    "",
    "def _eaip_public_api_url():",
    '    """Base address for SharePoint callbacks (EAIP_PUBLIC_API_URL in .env)."""',
    "    import os",
    '    return os.getenv("EAIP_PUBLIC_API_URL", "https://localhost:8000").rstrip("/")',
    "",
    "",
    "def _eaip_frontend_url():",
    '    """Address users return to after SharePoint sign-in (EAIP_FRONTEND_URL in .env)."""',
    "    import os",
    '    return os.getenv("EAIP_FRONTEND_URL", "https://localhost:4554").rstrip("/")',
]


def fail(msg):
    print(f"STOPPED - nothing was changed.\n  Reason: {msg}")
    sys.exit(1)


def read(path):
    if not path.exists():
        fail(f"{path} not found. Run this from the project root folder.")
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    eol = "\r\n" if "\r\n" in text else "\n"
    return text, eol, text.split(eol)


def main():
    a_text, a_eol, a = read(AUTH)
    s_text, s_eol, s = read(SP)
    if "EAIP_FRONTEND_URL" in a_text and "_eaip_frontend_url" in s_text:
        print("Nothing to do - both files are already patched.")
        return
    r = [i for i, l in enumerate(a) if l.strip() == AUTH_OLD_REDIRECT]
    f_ = [i for i, l in enumerate(a) if l.strip() == AUTH_OLD_FRONTEND]
    if len(r) != 1 or len(f_) != 1:
        fail(f"auth_microsoft.py: expected REDIRECT_URI and FRONTEND_URL once each, found {len(r)} and {len(f_)}")
    ind_f = a[f_[0]][: len(a[f_[0]]) - len(a[f_[0]].lstrip())]
    ind_r = a[r[0]][: len(a[r[0]]) - len(a[r[0]].lstrip())]
    a[f_[0]] = ind_f + AUTH_NEW_FRONTEND
    if f_[0] < r[0]:
        fail("auth_microsoft.py: FRONTEND_URL comes before REDIRECT_URI (unexpected)")
    a[r[0]:r[0] + 1] = [ind_r + x for x in AUTH_NEW_REDIRECT]
    a_new = a_eol.join(a)
    n8000 = n4554 = 0
    for i, l in enumerate(s):
        if "https://localhost:8000/api/v1/sharepoint/callback" in l:
            l2 = l.replace('f"https://localhost:8000', 'f"{_eaip_public_api_url()}')
            if l2 == l:
                l2 = l.replace('"https://localhost:8000', 'f"{_eaip_public_api_url()}')
            if l2 != l:
                n8000 += 1
            s[i] = l2
        elif "https://localhost:4554" in l:
            l2 = l.replace('f"https://localhost:4554', 'f"{_eaip_frontend_url()}')
            if l2 == l:
                l2 = l.replace('"https://localhost:4554', 'f"{_eaip_frontend_url()}')
            if l2 != l:
                n4554 += 1
            s[i] = l2
    if n8000 != 2 or n4554 != 4:
        fail(f"sharepoint.py: expected 2 callback and 4 return addresses, found {n8000} and {n4554}")
    while s and s[-1].strip() == "":
        s.pop()
    s += SP_HELPERS + [""]
    s_new = s_eol.join(s)
    for path, txt in ((AUTH, a_new), (SP, s_new)):
        try:
            compile(txt, str(path), "exec")
        except SyntaxError as e:
            fail(f"{path.name} would have a syntax error after patching: {e}")
    for path, txt in ((AUTH, a_new), (SP, s_new)):
        backup = path.with_name(path.name + ".backup_publicurls")
        if not backup.exists():
            shutil.copy2(path, backup)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(txt)
    print("DONE - login and SharePoint addresses now come from .env (defaults unchanged).")
    print("  - auth_microsoft.py: REDIRECT_URI and FRONTEND_URL read EAIP_PUBLIC_API_URL / EAIP_FRONTEND_URL")
    print("  - sharepoint.py: 2 callback + 4 return addresses use the same settings")
    print("  Backups: *.backup_publicurls")


if __name__ == "__main__":
    main()
