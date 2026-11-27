import sqlite3
c = sqlite3.connect("/app/data/eaip.db")
cur = c.execute("UPDATE sharepoint_config SET site_url = TRIM(site_url)")
c.commit()
print("rows updated:", cur.rowcount)
for r in c.execute("SELECT name, site_url, length(site_url) FROM sharepoint_config"):
    print(r)
