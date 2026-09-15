"""Test cache operation with immediate stats check."""
import requests
import time

# Login
print("1. Logging in...")
login_url = 'http://localhost:8000/api/v1/auth/login'
r = requests.post(login_url, json={'email': 'test@test.com', 'password': 'test123'}, timeout=30)
token = r.json().get('access_token')
headers = {'Authorization': f'Bearer {token}'}
print(f"   Got token!")

# Check cache stats before
print("\n2. Cache stats BEFORE query:")
r2 = requests.get('http://localhost:8000/api/v1/admin/cache/stats', headers=headers, timeout=30)
stats = r2.json()
print(f"   entries_count: {stats['entries_count']}, total_queries: {stats['total_queries']}")

# Run a simple query
print("\n3. Running query...")
query_url = 'http://localhost:8000/api/v1/query'
query_data = {'query': 'What common ADCB issues exist?'}
start = time.time()
r3 = requests.post(query_url, json=query_data, headers=headers, timeout=120)
t1 = time.time() - start
result = r3.json()
print(f"   Time: {t1:.2f}s, Engine: {result.get('engine')}, Sources: {len(result.get('sources', []))}")

# Check cache stats after
print("\n4. Cache stats AFTER query:")
r4 = requests.get('http://localhost:8000/api/v1/admin/cache/stats', headers=headers, timeout=30)
stats2 = r4.json()
print(f"   entries_count: {stats2['entries_count']}, total_queries: {stats2['total_queries']}")
print(f"   cache_hits: {stats2['cache_hits']}, cache_misses: {stats2['cache_misses']}")

# Run same query again
print("\n5. Running SAME query again...")
start = time.time()
r5 = requests.post(query_url, json=query_data, headers=headers, timeout=120)
t2 = time.time() - start
result2 = r5.json()
print(f"   Time: {t2:.2f}s, from_cache: {result2.get('from_cache')}")

# Check cache stats again
print("\n6. Cache stats AFTER second query:")
r6 = requests.get('http://localhost:8000/api/v1/admin/cache/stats', headers=headers, timeout=30)
stats3 = r6.json()
print(f"   entries_count: {stats3['entries_count']}, total_queries: {stats3['total_queries']}")
print(f"   cache_hits: {stats3['cache_hits']}, cache_misses: {stats3['cache_misses']}")
print(f"   exact_hits: {stats3['exact_hits']}, semantic_hits: {stats3['semantic_hits']}")
