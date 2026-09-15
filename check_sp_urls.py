import httpx

# Login
r = httpx.post('http://localhost:8000/api/v1/auth/login', 
               json={'email': 'admin@eaip.com', 'password': 'admin123'}, 
               timeout=10)
token = r.json()['access_token']
headers = {'Authorization': f'Bearer {token}'}

# Get documents
docs = httpx.get('http://localhost:8000/api/v1/documents?limit=10', 
                 headers=headers, timeout=30)
data = docs.json()

print("SharePoint URLs in API response:")
for d in data.get('documents', []):
    url = d.get('sharepoint_web_url', 'None')
    print(f"  {d['title'][:40]} | URL: {url[:80] if url else 'None'}")
