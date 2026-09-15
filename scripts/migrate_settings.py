"""Migrate database for settings support."""
import sqlite3

conn = sqlite3.connect('D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/data/eaip.db')
c = conn.cursor()

# Check if app_settings table exists
c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='app_settings'")
if c.fetchone():
    print('app_settings table exists')
else:
    print('Creating app_settings table...')
    c.execute('''
        CREATE TABLE app_settings (
            id INTEGER PRIMARY KEY,
            product_name VARCHAR(100) DEFAULT 'EAIP',
            logo_url VARCHAR(500),
            primary_color VARCHAR(20) DEFAULT '#3b82f6',
            accent_color VARCHAR(20) DEFAULT '#10b981',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    # Insert default row
    c.execute("INSERT INTO app_settings (product_name) VALUES ('EAIP')")
    conn.commit()
    print('Created app_settings table with defaults')

conn.close()
print('Migration complete!')
