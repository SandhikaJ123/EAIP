import json, sqlite3
c = sqlite3.connect("data/eaip.db")
c.row_factory = sqlite3.Row
rows = [dict(r) for r in c.execute("select * from user_memory")]
json.dump(rows, open("data/user_memory_backup.json", "w"), default=str, indent=1)
c.execute("delete from user_memory"); c.commit()
print("stored facts backed up to data/user_memory_backup.json and deleted:", len(rows))
