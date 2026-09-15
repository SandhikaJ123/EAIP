"""Test auth and query."""
import requests
import time

# Register test user
reg_url = 'http://localhost:8000/api/v1/auth/register'
reg_data = {'email': 'test@test.com', 'password': 'test123', 'name': 'Test User', 'department': 'IT'}

print('Registering test user...')
r = requests.post(reg_url, json=reg_data, timeout=30)
print(f'Register status: {r.status_code}')

# Login
print('\nLogging in...')
login_url = 'http://localhost:8000/api/v1/auth/login'
login_data = {'email': 'test@test.com', 'password': 'test123'}
r2 = requests.post(login_url, json=login_data, timeout=30)
print(f'Login status: {r2.status_code}')

if r2.status_code == 200:
    data = r2.json()
    token = data.get('access_token')
    print(f'Got token!')
    
    # Test queries
    query_url = 'http://localhost:8000/api/v1/query'
    headers = {'Authorization': f'Bearer {token}'}
    
    queries = [
        'What does the ADCB maintenance document say about common production issues and their solutions?',
        'hi, what can you help me with?',
    ]
    
    for q in queries:
        print('\n' + '='*70)
        print(f'Query: {q}')
        print('-'*70)
        
        start = time.time()
        r3 = requests.post(query_url, json={'query': q}, headers=headers, timeout=120)
        elapsed = time.time() - start
        
        if r3.status_code == 200:
            result = r3.json()
            print(f'Engine: {result.get("engine")} | Time: {elapsed:.1f}s | Sources: {len(result.get("sources", []))}')
            print('\nFormatted Answer:')
            print(result.get('answer', 'No answer'))
        else:
            print(f'Error: {r3.status_code}')
