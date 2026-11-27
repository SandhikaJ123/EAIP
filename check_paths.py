import sqlite3
c = sqlite3.connect("/app/data/eaip.db")
total = c.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
bad = c.execute("SELECT COUNT(*) FROM documents WHERE file_path LIKE '%\\%' ESCAPE '|'").fetchone()[0]
print("total documents:", total)
print("paths with backslashes:", bad)
