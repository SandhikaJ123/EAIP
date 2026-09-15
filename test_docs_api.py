import requests

r = requests.get('http://localhost:8000/api/v1/documents')
docs = r.json()
print(f'API returned {len(docs)} documents:')
for d in docs:
    sp = '[SP]' if d.get('sharepoint_linked') else '[LOCAL]'
    print(f'  {sp} {d["title"]}')
