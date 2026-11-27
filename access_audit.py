import os, re
pat = re.compile(r"permitted_departments|permitted_levels|can_access_document|is_super_admin|access_level|allowed_departments|FieldCondition|MatchAny")
hits = {}
for d, dirs, files in os.walk("agent/src/eaip"):
    dirs[:] = [x for x in dirs if x != "__pycache__"]
    for f in files:
        if f.endswith(".py") and "backup" not in f:
            p = os.path.join(d, f)
            for i, line in enumerate(open(p, encoding="utf-8", errors="replace"), 1):
                if pat.search(line):
                    hits.setdefault(p.replace("\\", "/").replace("agent/src/eaip/", ""), []).append((i, line.strip()[:150]))
out = ["SUMMARY: access-related lines per file"]
for p in sorted(hits, key=lambda k: -len(hits[k])):
    out.append("  %4d  %s" % (len(hits[p]), p))
for p in sorted(hits):
    out.append("\n=== " + p)
    for i, l in hits[p]:
        out.append("  %5d: %s" % (i, l))
open(r"C:\access_audit.txt", "w", encoding="utf-8").write("\n".join(out))
print("\n".join(out[: len(hits) + 1]))
print("\nFull details saved to C:\\access_audit.txt")
