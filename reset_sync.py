import sqlite3
c = sqlite3.connect('data/eaip.db')
c.execute("UPDATE sharepoint_config SET sync_status='idle'")
c.commit()
print('Reset sync_status to idle')
# Verify
status = c.execute("SELECT sync_status FROM sharepoint_config").fetchone()[0]
print(f'New status: {status}')
