import urllib.request, json, time
time.sleep(2)

def test_query(query):
    # Login
    login_data = json.dumps({'email': 'admin@eaip.com', 'password': 'admin123'}).encode()
    login_req = urllib.request.Request('http://localhost:8000/api/v1/auth/login', data=login_data, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(login_req, timeout=10) as resp:
        token = json.loads(resp.read())['access_token']
    
    # Query
    data = json.dumps({'query': query, 'context_doc_ids': ['455f4661-ed56-4b9e-ab51-a69ea33250b3']}).encode()
    req = urllib.request.Request('http://localhost:8000/api/v1/query', data=data, headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read())

print('Testing: solution for the issue Unable to move COP application at any queue')
print('=' * 80)
try:
    result = test_query('solution for the issue Unable to move COP application at any queue')

    excel_resp = result.get('excel_response', {})
    print(f"Output type: {excel_resp.get('output_type')}")
    print(f"Row count: {excel_resp.get('row_count')}")
    print(f"Filters: {excel_resp.get('filters_applied')}")
    print()
    print('Insights:')
    for insight in excel_resp.get('insights', []):
        print(insight[:1000])
    print()
    print('Table rows:')
    for row in excel_resp.get('table_rows', [])[:3]:
        print(row)
except Exception as e:
    print(f"Error: {e}")
