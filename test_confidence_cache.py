"""Quick test for confidence and caching."""
import requests
import json
import time

# Use the query endpoint (stateless)
url = 'http://localhost:8000/api/v1/query'
headers = {'Authorization': 'Bearer test_token'}  # May need auth

payload = {'query': 'what is the solution for Slowness in SME'}

print('Testing query endpoint with confidence scoring...')
print('='*60)

# First request
start = time.time()
try:
    response = requests.post(url, json=payload, headers=headers, timeout=120)
    time1 = time.time() - start
    
    if response.status_code == 401:
        print('Auth required - using test user registration...')
        # Register/login test user
        auth_url = 'http://localhost:8000/api/v1/auth/register'
        auth_data = {'email': 'test@test.com', 'password': 'test123', 'name': 'Test User'}
        auth_resp = requests.post(auth_url, json=auth_data, timeout=30)
        if auth_resp.status_code in [200, 201, 409]:  # 409 = already exists
            login_url = 'http://localhost:8000/api/v1/auth/login'
            login_resp = requests.post(login_url, json={'email': 'test@test.com', 'password': 'test123'}, timeout=30)
            if login_resp.status_code == 200:
                token = login_resp.json().get('access_token')
                headers = {'Authorization': f'Bearer {token}'}
                # Retry with token
                start = time.time()
                response = requests.post(url, json=payload, headers=headers, timeout=120)
                time1 = time.time() - start
    
    data = response.json()
    
    print(f'First Request:')
    print(f'  Status: {response.status_code}')
    print(f'  Time: {time1:.2f}s')
    print(f'  Confidence: {data.get("confidence", "not returned")}')
    print(f'  From Cache: {data.get("from_cache", False)}')
    print(f'  Engine: {data.get("engine", "unknown")}')
    print(f'  Low Confidence: {data.get("low_confidence", "not returned")}')
    print(f'  Latency MS: {data.get("latency_ms", "not returned")}')
    print(f'  Answer preview: {str(data.get("answer", data))[:150]}...')
    
    # Second request (should be faster if caching works)
    print('\n' + '='*60)
    print('Second Request (testing cache)...')
    start = time.time()
    response2 = requests.post(url, json=payload, headers=headers, timeout=120)
    time2 = time.time() - start
    data2 = response2.json()
    
    print(f'  Status: {response2.status_code}')
    print(f'  Time: {time2:.2f}s')
    print(f'  From Cache: {data2.get("from_cache", False)}')
    if time1 > time2:
        print(f'  Speed improvement: {((time1-time2)/time1*100):.1f}%')
    else:
        print('  No speed improvement (cache may not have hit)')

except Exception as e:
    print(f'Error: {e}')
