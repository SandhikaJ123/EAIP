import json, urllib.request

body = {
    "limit": 60,
    "with_payload": True,
    "with_vector": False,
    "filter": {"must": [{"key": "doc_name", "match": {"value": "HR_Employee_Code_Of_Conduct"}}]}
}
req = urllib.request.Request(
    "http://localhost:6333/collections/eaip_documents/points/scroll",
    data=json.dumps(body).encode(),
    headers={"Content-Type": "application/json"})
data = json.loads(urllib.request.urlopen(req).read())

pts = data["result"]["points"]
print("chunks found:", len(pts))
if pts:
    print("payload fields:", list(pts[0]["payload"].keys()))
print()
for i, p in enumerate(pts, 1):
    t = p["payload"].get("text", "")
    print(f"--- chunk {i}  ({len(t)} chars) ---")
    print(t[:300].replace("\n", " "))
    print()
