import sqlite3
c = sqlite3.connect("data/eaip.db")
for r in c.execute("""SELECT title, department, access_level, sharepoint_path
                      FROM documents
                      WHERE title LIKE 'ADMIN%' OR title LIKE 'FIN%' OR title LIKE 'IT_%'
                      OR title LIKE 'HR_%' OR title LIKE 'MGMT%' OR title LIKE 'OTHERS%'
                      ORDER BY title"""):
    print(f"  {r[0][:42]:44} {r[1]:8} {r[2]:3} {r[3] or '-'}")
