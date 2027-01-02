"""Re-test Chinese name search + detail business_category with correct UTF-8 (read-only API calls)."""
import json, time, urllib.request, urllib.parse, io, sys

base = "http://127.0.0.1:18099"
out = io.StringIO()
def get(path):
    t0 = time.time()
    with urllib.request.urlopen(base + path, timeout=120) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data, round((time.time() - t0) * 1000)

for i in range(60):
    try:
        h, _ = get("/api/health")
        if h.get("status") == "ok": break
    except Exception:
        pass
    time.sleep(0.5)
print("server ready", file=out)

q = urllib.parse.quote("基础电磁原理")
d, ms = get(f"/api/v2/staging/assets?q={q}")
print(f"== 中文名检索 '基础电磁原理': total={d['total']} ms={ms}", file=out)
for it in d["items"][:5]:
    print(f"   {it['local_id']} biz={it['business_category']} name={it['name']}", file=out)

q2 = urllib.parse.quote("轻装动力臂")
d2, _ = get(f"/api/v2/staging/assets?q={q2}")
print(f"== 中文名检索 '轻装动力臂': total={d2['total']}", file=out)
for it in d2["items"][:5]:
    print(f"   {it['local_id']} biz={it['business_category']} name={it['name']}", file=out)

# asset_id 检索
d3, _ = get("/api/v2/staging/assets?q=a_0c0f63de43dcc9d1f23c6a39e60b378c")
print(f"== asset_id 检索: total={d3['total']}", file=out)

# 详情 business_category
for aid in ["a_0c0f63de43dcc9d1f23c6a39e60b378c", "a_b5ffd090ae9935d746ce14c39badc9f0"]:
    dd, _ = get(f"/api/v2/staging/assets/{aid}")
    a = dd["asset"]
    print(f"== 详情 {a['local_id']}: biz={a.get('business_category')} name={a.get('name')}", file=out)

# 章节筛选 + 分页边界
d4, _ = get("/api/v2/staging/assets?kind=growth_event&chapter=104&page=1&page_size=5")
print(f"== growth_event chapter=104: total={d4['total']} page={d4['page']} items={len(d4['items'])}", file=out)
d5, _ = get("/api/v2/staging/assets?page=853&page_size=50")
print(f"== 末页分页: total={d5['total']} page={d5['page']} items={len(d5['items'])}", file=out)

with open(r"D:\Documents\HMS-Creative-Engine\Development-CodeBuddy\HMS-Temp-Data\a3_retest.txt", "w", encoding="utf-8") as f:
    f.write(out.getvalue())
print("written")
