import httpx, urllib.parse as up
b = "https://127.0.0.1:8000"
print("=== 1. Password login: admin@eaip.com / eaip2024 ===")
r = httpx.post(b + "/api/v1/auth/login", json={"email": "admin@eaip.com", "password": "eaip2024"}, verify=False, timeout=30)
print("status:", r.status_code, "|", r.text[:200])
print("=== 2. Microsoft login start ===")
r = httpx.get(b + "/api/v1/auth/microsoft/login", verify=False, timeout=30, follow_redirects=False)
print("status:", r.status_code)
loc = r.headers.get("location", "")
if loc:
    q = up.parse_qs(up.urlparse(loc).query)
    print("goes to       :", up.urlparse(loc).netloc)
    print("redirect_uri  :", q.get("redirect_uri", ["?"])[0])
else:
    print("answer:", r.text[:300])
