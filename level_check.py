import sqlite3
c = sqlite3.connect("data/eaip.db")
print("--- users by access level ---")
for r in c.execute("SELECT access_level, COUNT(*) FROM users GROUP BY access_level ORDER BY access_level"):
    print(f"  {r[0]}  {r[1]}")
print()
print("--- L4 users ---")
for r in c.execute("SELECT email, name, access_level FROM users WHERE access_level = 'L4'"):
    print("  ", r)
print()
print("--- documents by access level ---")
for r in c.execute("SELECT access_level, COUNT(*) FROM documents GROUP BY access_level ORDER BY access_level"):
    print(f"  {r[0]}  {r[1]}")
