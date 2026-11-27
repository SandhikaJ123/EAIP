import sqlite3
c = sqlite3.connect("data/eaip.db")
tables = [r[0] for r in c.execute("select name from sqlite_master where type='table'")]
users = [t for t in tables if "user" in t.lower()]
print("user tables:", users)
for u in users:
    cols = [r[1] for r in c.execute("pragma table_info(%s)" % u)]
    show = [k for k in ("email", "role", "department", "access_level", "is_active", "is_super_admin") if k in cols]
    if "email" not in show:
        continue
    print("--- %s (%s) ---" % (u, ", ".join(show)))
    for row in c.execute("select %s from %s" % (", ".join(show), u)):
        print(row)
