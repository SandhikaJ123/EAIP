import sqlite3
c = sqlite3.connect("data/eaip.db")
print("--- configs ---")
for r in c.execute("SELECT name, site_url, is_connected FROM sharepoint_config"):
    print(" ", r)
print()
print("--- folders ---")
for r in c.execute("SELECT folder_name, department FROM sharepoint_folders"):
    print(" ", r)
print()
print("  documents total:", c.execute("SELECT COUNT(*) FROM documents").fetchone()[0])
