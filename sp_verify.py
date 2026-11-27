import sqlite3
c = sqlite3.connect("/app/data/eaip.db")
for r in c.execute("SELECT name, tenant_id, client_id, site_url, is_connected FROM sharepoint_config"):
    print(r)
