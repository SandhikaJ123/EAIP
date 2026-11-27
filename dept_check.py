import sqlite3
c = sqlite3.connect("/app/data/eaip.db")
allowed = ("MGMT","HR","IT","FIN","OTHERS","ADMIN")
print("--- current departments ---")
for r in c.execute("SELECT department, COUNT(*) FROM documents GROUP BY department"):
    mark = "KEEP" if r[0] in allowed else "-> OTHERS"
    print(f"{r[0]:12} {r[1]:4}  {mark}")
