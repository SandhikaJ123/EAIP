import difflib, os
base = r"C:\laptop_diff"
rows = []
for d, _, fs in os.walk(base):
    for f in fs:
        lp = os.path.join(d, f)
        rel = os.path.relpath(lp, base)
        sp = os.path.join(".", rel)
        a = open(lp, encoding="utf-8", errors="replace").read()
        b = open(sp, encoding="utf-8", errors="replace").read() if os.path.exists(sp) else ""
        if a.replace("\r\n", "\n") == b.replace("\r\n", "\n"):
            rows.append((rel, 0, 0, "only line endings differ (same content)"))
            continue
        al, bl = a.replace("\r\n", "\n").splitlines(), b.replace("\r\n", "\n").splitlines()
        added = removed = 0
        for line in difflib.unified_diff(bl, al, lineterm="", n=0):
            if line.startswith("+") and not line.startswith("+++"): added += 1
            elif line.startswith("-") and not line.startswith("---"): removed += 1
        rows.append((rel, added, removed, "laptop %d lines / server %d lines" % (len(al), len(bl))))
print("%-58s %8s %8s  %s" % ("FILE", "+laptop", "-server", "NOTE"))
for r in sorted(rows):
    print("%-58s %8d %8d  %s" % r)
