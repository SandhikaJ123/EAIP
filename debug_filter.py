"""Debug the Qdrant filter being generated."""
import sys
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')

from eaip.core.scope_resolver import UserContext, resolve_qdrant_filter

user = UserContext(
    user_id='test',
    email='admin@eaip.com',
    department='MGMT',
    role='admin',
    access_level=4,
    is_super_admin=True
)

print(f"User: {user}")
print(f"Permitted levels: {user.permitted_levels}")
print(f"Permitted departments: {user.permitted_departments}")
print(f"Is super admin: {user.is_super_admin}")

filter_result = resolve_qdrant_filter(user)
print(f"\nGenerated Qdrant filter:")
import json
print(json.dumps(filter_result, indent=2))
