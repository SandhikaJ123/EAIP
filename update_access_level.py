import sqlite3

conn = sqlite3.connect('data/eaip.db')
cur = conn.cursor()
cur.execute("UPDATE db_view_sources SET access_level = 'L1' WHERE access_level = 'L2'")
print(f'Updated {cur.rowcount} rows')
conn.commit()
conn.close()
