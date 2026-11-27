import sqlite3
c = sqlite3.connect("data/eaip.db")
for r in c.execute("SELECT email, name, department, access_level, is_active FROM users ORDER BY created_at"):
    print(f"  {r[0]:28} {r[1][:20]:22} {r[2]:8} {r[3]:3} active={r[4]}")
