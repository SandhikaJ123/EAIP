"""Debug document query."""
import sys
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from eaip.db.models import Document
from eaip.core.scope_resolver import UserContext

# Create DB connection
engine = create_engine('sqlite:///data/eaip.db')
Session = sessionmaker(bind=engine)
db = Session()

# Create user context like admin
user = UserContext(
    user_id='test',
    email='admin@eaip.com',
    department='MGMT',
    role='admin',
    access_level=4,
    is_super_admin=True
)

print(f"User context:")
print(f"  permitted_departments: {user.permitted_departments}")
print(f"  permitted_levels: {user.permitted_levels}")
print(f"  is_super_admin: {user.is_super_admin}")

# Test the query
print("\n--- All documents ---")
all_docs = db.query(Document).all()
print(f"Total documents: {len(all_docs)}")

# Test with filters
print("\n--- With super-admin-aware filters ---")
query = db.query(Document)

# Super admin check
if user.permitted_departments and "*" not in user.permitted_departments:
    print("Filtering by departments...")
    query = query.filter(Document.department.in_(user.permitted_departments))
else:
    print("Bypassing department filter (super admin)")

if user.permitted_levels:
    str_levels = [f"L{lvl}" for lvl in user.permitted_levels]
    print(f"Filtering by levels: {str_levels}")
    query = query.filter(Document.access_level.in_(str_levels))

filtered_docs = query.all()
print(f"Filtered documents: {len(filtered_docs)}")
for d in filtered_docs[:5]:
    print(f"  - {d.title[:40]} | {d.department} | {d.access_level}")
