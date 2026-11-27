import sqlite3, os
c = sqlite3.connect("/app/data/eaip.db")
rows = c.execute("SELECT doc_id, file_path FROM documents").fetchall()
found = 0
missing = 0
for doc_id, path in rows:
    if not path:
        continue
    fixed = path.replace("\\", "/")
    if os.path.exists(fixed):
        found += 1
    else:
        missing += 1
        if missing <= 5:
            print("MISSING:", fixed)
print("would resolve:", found)
print("still missing:", missing)
