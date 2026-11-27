import sqlite3
c = sqlite3.connect("data/eaip.db")
cid = c.execute("SELECT id FROM sharepoint_config WHERE name = 'SysArc-KB'").fetchone()[0]
folders = [r[0] for r in c.execute("SELECT id FROM sharepoint_folders WHERE config_id = ?", (cid,))]

if folders:
    q = ",".join("?" * len(folders))
    n = c.execute(f"DELETE FROM sharepoint_documents WHERE folder_id IN ({q})", folders).rowcount
    print("sync records deleted:", n)

print("folders deleted:", c.execute("DELETE FROM sharepoint_folders WHERE config_id = ?", (cid,)).rowcount)
print("configs deleted:", c.execute("DELETE FROM sharepoint_config WHERE id = ?", (cid,)).rowcount)
c.commit()

print()
print("--- remaining configs ---")
for r in c.execute("SELECT name, is_connected FROM sharepoint_config"):
    print(" ", r)
print("documents still:", c.execute("SELECT COUNT(*) FROM documents").fetchone()[0])
