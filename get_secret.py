import sqlite3
c = sqlite3.connect("data/eaip.db")
for r in c.execute("SELECT name, client_id, client_secret FROM sharepoint_config"):
    print("name:     ", r[0])
    print("client_id:", r[1])
    print("secret:   ", r[2])
    print()
