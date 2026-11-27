import sqlite3
c = sqlite3.connect("data/eaip.db")
print("--- CONFIGS ---")
for r in c.execute("SELECT * FROM sharepoint_config"):
    print(r)
print("--- COLUMNS ---")
for r in c.execute("PRAGMA table_info(sharepoint_config)"):
    print(r[1])