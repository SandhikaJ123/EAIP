import sqlite3
c = sqlite3.connect("data/eaip.db")
for r in c.execute("""SELECT title, status, department, access_level, sharepoint_path
                      FROM documents WHERE title LIKE '%Delegation%'"""):
    print(r)
