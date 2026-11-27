import sqlite3
c = sqlite3.connect("/app/data/eaip.db")
rows = c.execute("SELECT doc_id, title, file_path, status FROM documents WHERE title LIKE '%Leave policy%'").fetchall()
for r in rows:
    print(r)
