import sqlite3
c = sqlite3.connect("data/eaip.db")
print("--- by status ---")
for r in c.execute("SELECT status, COUNT(*) FROM documents GROUP BY status"):
    print(f"  {r[0]:12} {r[1]}")
print()
print("--- by file type ---")
for r in c.execute("SELECT file_type, COUNT(*) FROM documents GROUP BY file_type ORDER BY COUNT(*) DESC"):
    print(f"  {r[0]:8} {r[1]}")
