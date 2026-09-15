"""Test cache stats."""
import requests

# Login
login_url = 'http://localhost:8000/api/v1/auth/login'
r = requests.post(login_url, json={'email': 'test@test.com', 'password': 'test123'}, timeout=30)
token = r.json().get('access_token')
headers = {'Authorization': f'Bearer {token}'}

# Check cache stats
stats_url = 'http://localhost:8000/api/v1/admin/cache/stats'
r2 = requests.get(stats_url, headers=headers, timeout=30)
print('Cache Stats:')
if r2.status_code == 200:
    stats = r2.json()
    for k, v in stats.items():
        print(f'  {k}: {v}')
else:
    print(f'Error: {r2.status_code} - {r2.text[:200]}')
