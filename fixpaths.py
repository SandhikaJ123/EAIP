import sqlite3
c = sqlite3.connect("/app/data/eaip.db")
cur = c.execute("UPDATE documents SET file_path = REPLACE(file_path, char(92), '/') WHERE file_path LIKE '%' || char(92) || '%'")
c.commit()
print("rows updated:", cur.rowcount)
