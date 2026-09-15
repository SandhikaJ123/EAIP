import sqlite3
conn = sqlite3.connect('data/eaip.db')
cur = conn.cursor()

# Status counts
cur.execute('SELECT status, COUNT(1) FROM documents GROUP BY status')
print('Indexing status counts:')
for r in cur.fetchall():
    print(f'  {r[0]}: {r[1]}')

# Files with $ in name
cur.execute("SELECT doc_id, title, status FROM documents WHERE title LIKE '%$%'")
rows = cur.fetchall()
print(f'\nFiles with $ in name: {len(rows)}')
for r in rows[:15]:
    print(f'  ID={r[0]}: {r[1][:50]} - status={r[2]}')

# Failed indexing (not indexed or vectors_indexed=0)
cur.execute("SELECT doc_id, title, status, vectors_indexed FROM documents WHERE status != 'indexed' OR vectors_indexed = 0 OR vectors_indexed IS NULL LIMIT 15")
failed = cur.fetchall()
print(f'\nFailed/not indexed: {len(failed)}')
for r in failed:
    print(f'  ID={r[0][:8]}: {r[1][:45]} - status={r[2]}, vectors={r[3]}')

# Check SharePoint URLs
cur.execute("SELECT doc_id, title, sharepoint_web_url FROM documents WHERE sharepoint_web_url IS NOT NULL LIMIT 5")
print('\nSample SharePoint URLs:')
for r in cur.fetchall():
    url = r[2][:80] if r[2] else "None"
    print(f'  ID={r[0][:8]}: {url}...')

conn.close()
