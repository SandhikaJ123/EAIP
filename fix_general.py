import sqlite3
c = sqlite3.connect("data/eaip.db")
n = c.execute("UPDATE documents SET department = 'HR' WHERE department = 'GENERAL'").rowcount
c.commit()
print("moved from GENERAL to HR:", n)
for r in c.execute("SELECT department, COUNT(*) FROM documents GROUP BY department ORDER BY COUNT(*) DESC"):
    print(f"  {r[0]:10} {r[1]}")
