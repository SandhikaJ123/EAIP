import difflib, os
files = [r"agent\src\eaip\api\routes\__init__.py", r"agent\src\eaip\api\routes\auth.py", r"agent\src\eaip\config.py", r"agent\src\eaip\core\hybrid_search.py", r"agent\src\eaip\api\routes\documents.py", r"agent\src\eaip\services\sharepoint_service.py", r"frontend\src\pages\Admin.tsx", r"frontend\src\pages\Documents.tsx", r"frontend\src\components\DatabaseSourcesPanel.tsx"]
out = []
for f in files:
    a = open(os.path.join(r"C:\laptop_diff", f), encoding="utf-8", errors="replace").read().replace("\r\n", "\n").splitlines()
    b = open(f, encoding="utf-8", errors="replace").read().replace("\r\n", "\n").splitlines()
    out.append("=" * 90)
    out.append("FILE: " + f + "      ( - = server only,  + = your computer only )")
    for line in difflib.unified_diff(b, a, "server", "laptop", lineterm="", n=1):
        if not line.startswith(("---", "+++")):
            out.append(line[:160])
open(r"C:\diff_details.txt", "w", encoding="utf-8").write("\n".join(out))
print("\n".join(out))
