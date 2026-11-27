import sqlite3
c = sqlite3.connect("data/eaip.db")
t = [r[0] for r in c.execute("select name from sqlite_master where type='table' and name like '%depart%'")]
print("department tables:", t)
if t:
    for r in c.execute("select * from " + t[0]):
        print(r)
print("departments used by documents:", sorted(set(r[0] for r in c.execute("select department from documents"))))
