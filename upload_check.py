import sqlite3
c = sqlite3.connect("data/eaip.db")
print("indexed, no sharepoint link:",
      c.execute("SELECT COUNT(*) FROM documents WHERE status='indexed' AND sharepoint_item_id IS NULL").fetchone()[0])
print("indexed, has sharepoint link:",
      c.execute("SELECT COUNT(*) FROM documents WHERE status='indexed' AND sharepoint_item_id IS NOT NULL").fetchone()[0])
print()
print("--- your six test docs ---")
for r in c.execute("""SELECT title, status, department, access_level,
                      CASE WHEN sharepoint_item_id IS NULL THEN 'no' ELSE 'yes' END
                      FROM documents WHERE title LIKE '%Policy%' OR title LIKE '%Conduct%'
                      OR title LIKE '%Continuity%' OR title LIKE '%Onboarding%'"""):
    print(f"  {r[0][:42]:44} {r[1]:9} {r[2]:8} {r[3]:3} sp={r[4]}")
