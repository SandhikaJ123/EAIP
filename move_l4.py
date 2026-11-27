import sqlite3
c = sqlite3.connect("data/eaip.db")
n = c.execute("UPDATE users SET access_level = 'L3' WHERE access_level = 'L4'").rowcount
c.commit()
print("users moved L4 -> L3:", n)
for r in c.execute("SELECT email, access_level FROM users ORDER BY access_level"):
    print(f"  {r[0]:24} {r[1]}")
