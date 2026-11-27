import os, sqlite3
c = sqlite3.connect("data/eaip.db")
rows = c.execute("select title, department, file_path from documents order by department, title").fetchall()
have = [r for r in rows if r[2] and os.path.exists(r[2])]
print("documents with their FILE on this server: %d of %d" % (len(have), len(rows)))
for t, d, p in have[:30]:
    print("  %-8s %s" % (d, t[:70]))
