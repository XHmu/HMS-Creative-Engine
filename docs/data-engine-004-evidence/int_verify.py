"""Integration verification against the live 0.8.1-dev backend on port 18093."""
import json, time, urllib.request, urllib.parse, io, hashlib, re

base = "http://127.0.0.1:18093"
out = io.StringIO()
def get(path):
    with urllib.request.urlopen(base + path, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))

for i in range(60):
    try:
        if get("/api/health").get("status") == "ok": break
    except Exception: pass
    time.sleep(0.5)

h = get("/api/health")
print(f"== health: version={h['version']} version_source={h['version_source']} source_id={h['source_id']} schema={h['schema_version']} mode={h['mode']} data_mode={h['data_mode']}", file=out)

# 前端构建产物版本
import pathlib
dist = pathlib.Path(r"D:\Documents\HMS-Creative-Engine\Development-CodeBuddy\frontend\dist\assets")
js = next(dist.glob("index-*.js"))
txt = js.read_text(encoding="utf-8")
m = re.findall(r"0\.8\.\d+-dev", txt)
print(f"== dist bundle: {js.name} versions={sorted(set(m))} match_backend={h['version'] in m}", file=out)

# index.html 引用该 bundle
idx = pathlib.Path(r"D:\Documents\HMS-Creative-Engine\Development-CodeBuddy\frontend\dist\index.html").read_text(encoding="utf-8")
print(f"== dist/index.html references bundle: {js.name in idx}", file=out)

# 全书数据
f = get("/api/v2/catalog/facets")
biz = {x["key"]: x["count"] for x in f["staging"]["by_business_category"]}
print(f"== facets: staging_total={f['staging']['total']} sum={sum(biz.values())} schema={f['schema_version']}", file=out)
for k in ["ability", "specialty", "profession_knowledge", "talent", "blueprint", "skill", "equipment", "character", "profession"]:
    print(f"   {k}: {biz.get(k)}", file=out)

# 三指定资产
q = urllib.parse.quote("基础电磁原理")
d = get(f"/api/v2/staging/assets?q={q}")
hits = [(it["local_id"], it["business_category"]) for it in d["items"] if it["local_id"].startswith("SKILLENT")]
print(f"== 基础电磁原理 SKILLENT hits: {hits}", file=out)
q = urllib.parse.quote("轻装动力臂")
d = get(f"/api/v2/staging/assets?q={q}")
hits = [(it["local_id"], it["business_category"]) for it in d["items"]]
print(f"== 轻装动力臂 hits: {hits}", file=out)

# 韩萧关联
d = get("/api/v2/staging/assets?q=" + urllib.parse.quote("韩萧") + "&page_size=50")
kinds = {}
for it in d["items"]:
    kinds.setdefault(it["kind"], 0)
    kinds[it["kind"]] += 1
print(f"== 韩萧检索: total={d['total']} kinds={kinds}", file=out)
names = [it["name"] for it in d["items"][:6]]
print(f"   top names: {names}", file=out)

# 晋升预览 HTTP 入口（技术类 kind 不再 missing_kind_mapping）——用全书真实数据抽查
# 先找一个 accepted 不可行（全部 unreviewed），改为用 unit 级别验证结构可用
p = get("/api/v2/staging/promotion-preview?asset_id=a_0c0f63de43dcc9d1f23c6a39e60b378c")
it = p["items"][0]
codes = [b["code"] for b in it["blockers"]]
print(f"== promotion-preview(真实资产): kind={it['kind']} registry_kind={it.get('registry_kind')} mapping_defined={it['mapping']['defined']}", file=out)
print(f"   blockers={codes}", file=out)

with open(r"D:\Documents\HMS-Creative-Engine\Development-CodeBuddy\HMS-Temp-Data\int_verify.txt", "w", encoding="utf-8") as f2:
    f2.write(out.getvalue())
print("written")
