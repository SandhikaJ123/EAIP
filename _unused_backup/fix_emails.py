"""Update user emails to use valid domain."""
import sqlite3

conn = sqlite3.connect('data/eaip.db')
cursor = conn.cursor()

# Update user emails from .local to .com
cursor.execute("UPDATE users SET email = REPLACE(email, '@eaip.local', '@eaip.com')")
conn.commit()

# Show updated users
cursor.execute('SELECT id, email, name FROM users')
print("\nUpdated users:")
for row in cursor.fetchall():
    print(f'  {row[1]}: {row[2]}')

conn.close()
print("\nDone!")
