import hashlib, os
EXT = (".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".html", ".json", ".toml")
SKIP = ("node_modules", "__pycache__", ".venv", ".git", "dist", "data")
server = {}
for top in ("agent", "frontend"):
    for d, dirs, files in os.walk(top):
        dirs[:] = [x for x in dirs if x not in SKIP]
        for f in files:
            if f.endswith(EXT) and ".backup" not in f:
                p = os.path.join(d, f)
                server[p.replace("\\", "/")] = hashlib.sha256(open(p, "rb").read()).hexdigest()
if os.path.exists("run_eaip.py"):
    server["run_eaip.py"] = hashlib.sha256(open("run_eaip.py", "rb").read()).hexdigest()
laptop = dict(l.split("\t") for l in open(r"C:\manifest_laptop.txt").read().splitlines() if "\t" in l)
diff = sorted(p for p in laptop if p in server and laptop[p] != server[p])
only_laptop = sorted(p for p in laptop if p not in server)
only_server = sorted(p for p in server if p not in laptop)
same = len(laptop) - len(diff) - len(only_laptop)
report = ["SAME on both: %d" % same, "", "DIFFERENT (%d):" % len(diff)] + ["  " + p for p in diff] + ["", "ONLY on your computer (%d):" % len(only_laptop)] + ["  " + p for p in only_laptop] + ["", "ONLY on the server (%d):" % len(only_server)] + ["  " + p for p in only_server]
open(r"C:\manifest_compare.txt", "w").write("\n".join(report))
print("SAME on both:", same, "| DIFFERENT:", len(diff), "| ONLY on your computer:", len(only_laptop), "| ONLY on the server:", len(only_server))
print("\nDIFFERENT files:")
for p in diff[:60]:
    print("  " + p)
print("\nONLY on your computer:")
for p in only_laptop[:40]:
    print("  " + p)
print("\nFull list saved to C:\\manifest_compare.txt")
