"""Check profession payload fields + ability definition_id family (read-only)."""
import sqlite3, json, io, collections

DB = r"D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.6.0\HMS-Temp-Data\fullbook-review-data\hms.db"
OUT = r"D:\Documents\HMS-Creative-Engine\Development-CodeBuddy\HMS-Temp-Data\a1_prof.txt"
c = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True)
out = io.StringIO()
def w(*a): print(*a, file=out)

w("== profession_candidate payload keys ==")
keys = collections.Counter()
vals = collections.defaultdict(collections.Counter)
for (pj,) in c.execute("SELECT original_payload_json FROM staging_assets WHERE kind IN ('profession_candidate')"):
    p = json.loads(pj or "{}")
    inner = p.get("payload") if isinstance(p, dict) and isinstance(p.get("payload"), dict) else p
    for k, v in (inner or {}).items():
        keys[k] += 1
        if isinstance(v, (str, int, float, bool)):
            vals[k][repr(v)] += 1
for k, n in keys.most_common():
    w(f"  {k}: {n}  sample: {list(vals[k].most_common(4))}")

w("\n== ability 族 entity_kind 组合（definition/instance 分离核查） ==")
for r in c.execute("""SELECT a.kind,
 json_extract(a.original_payload_json,'$.payload.entity_kind') AS ek,
 count(*) FROM staging_assets a WHERE a.kind LIKE 'ability%' GROUP BY 1,2"""):
    w(" ", r)

w("\n== growth_event / acquisition_candidate payload keys（获得事件区分图纸/装备成品） ==")
keys2 = collections.Counter()
vals2 = collections.defaultdict(collections.Counter)
for (pj,) in c.execute("SELECT original_payload_json FROM staging_assets WHERE kind IN ('growth_event','acquisition_candidate') LIMIT 400"):
    p = json.loads(pj or "{}")
    inner = p.get("payload") if isinstance(p, dict) and isinstance(p.get("payload"), dict) else p
    for k, v in (inner or {}).items():
        keys2[k] += 1
        if isinstance(v, (str, int, float, bool)):
            vals2[k][repr(v)] += 1
for k, n in keys2.most_common(25):
    w(f"  {k}: {n}  sample: {list(vals2[k].most_common(5))}")
c.close()
with open(OUT, "w", encoding="utf-8") as f:
    f.write(out.getvalue())
print("written", OUT)
