import sqlite3
c = sqlite3.connect("data/eaip.db")
for (t,) in c.execute("select name from sqlite_master where type='table' order by name"):
    cols = sorted(r[1] for r in c.execute("pragma table_info('%s')" % t))
    print(t + ": " + ", ".join(cols))
