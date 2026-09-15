import sqlite3
c = sqlite3.connect('data/eaip.db')

# Config
print('=== SharePoint Config ===')
cfg = c.execute('SELECT sync_status, last_sync_at FROM sharepoint_config').fetchone()
print(f'Status: {cfg[0]}')
print(f'Last sync: {cfg[1]}')

# Folders
print()
print('=== SharePoint Folders ===')
folders = c.execute('SELECT folder_path, file_count, last_sync_at FROM sharepoint_folders ORDER BY folder_path').fetchall()
for f in folders:
    print(f'{f[0]:15} files={f[1]:2} last_sync={f[2]}')

# Documents
print()
print('=== EAIP Documents vs SharePoint Tracking ===')
eaip = c.execute("SELECT count(1) FROM documents WHERE status='indexed'").fetchone()[0]
sp_tracked = c.execute('SELECT count(distinct document_id) FROM sharepoint_documents').fetchone()[0]
print(f'EAIP indexed: {eaip}')
print(f'SP tracked unique: {sp_tracked}')

# List any files NOT from SharePoint
print()
print('=== Files NOT linked to SharePoint ===')
no_sp = c.execute("SELECT title FROM documents WHERE sharepoint_item_id IS NULL").fetchall()
if no_sp:
    for row in no_sp:
        print(f'  - {row[0]}')
else:
    print('  (All files are linked to SharePoint)')
