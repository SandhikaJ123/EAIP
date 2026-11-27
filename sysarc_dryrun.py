import sqlite3
c = sqlite3.connect("data/eaip.db")
cid = c.execute("SELECT id FROM sharepoint_config WHERE name = 'SysArc-KB'").fetchone()
if not cid:
    print("SysArc-KB not found")
else:
    cid = cid[0]
    folders = [r[0] for r in c.execute("SELECT id FROM sharepoint_folders WHERE config_id = ?", (cid,))]
    print("config:", cid)
    print("folders to remove:", len(folders))
    n = 0
    if folders:
        q = ",".join("?" * len(folders))
        n = c.execute(f"SELECT COUNT(*) FROM sharepoint_documents WHERE folder_id IN ({q})", folders).fetchone()[0]
    print("sync records to remove:", n)
    print()
    print("DRY RUN - nothing deleted")
