"""Quick detail-endpoint check on port 18098."""
import json, time, urllib.request

base = "http://127.0.0.1:18098"
for i in range(40):
    try:
        with urllib.request.urlopen(base + "/api/health", timeout=2) as r:
            if json.loads(r.read().decode()).get("status") == "ok": break
    except Exception: pass
    time.sleep(0.5)
lines = []
for aid in ["a_0c0f63de43dcc9d1f23c6a39e60b378c", "a_d3566802ea5a23e5b9d756fe823cc3b7", "a_b5ffd090ae9935d746ce14c39badc9f0"]:
    with urllib.request.urlopen(f"{base}/api/v2/staging/assets/{aid}", timeout=60) as r:
        a = json.loads(r.read().decode())["asset"]
    lines.append(f"{a['local_id']} biz={a.get('business_category')} name={a.get('name')}")
with open(r"D:\Documents\HMS-Creative-Engine\Development-CodeBuddy\HMS-Temp-Data\a3_detail_check.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
print("done")
