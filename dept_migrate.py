import sqlite3
c = sqlite3.connect("/app/data/eaip.db")
cur = c.execute("""
    UPDATE documents
    SET department = 'OTHERS'
    WHERE department NOT IN ('MGMT','HR','IT','FIN','OTHERS','ADMIN')
""")
c.commit()
print("rows updated:", cur.rowcount)
print("--- after ---")
for r in c.execute("SELECT department, COUNT(*) FROM documents GROUP BY department"):
    print(r)
