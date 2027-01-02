"""A1 deep dive: dump sample payloads + 3 specified assets to UTF-8 file (read-only)."""
import sqlite3, json, io, collections, sys

DB = r"D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.6.0\HMS-Temp-Data\fullbook-review-data\hms.db"
OUT = r"D:\Documents\HMS-Creative-Engine\Development-CodeBuddy\HMS-Temp-Data\a1_report.txt"
c = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True)
out = io.StringIO()
def w(*a): print(*a, file=out)

def payload_of(asset_id):
    r = c.execute("SELECT kind, original_payload_json FROM staging_assets a WHERE a.asset_id=?", (asset_id,)).fetchone()
    if not r: return None
    kind, opj = r
    rev = c.execute("SELECT candidate_json, disposition, reason FROM staging_asset_revisions WHERE asset_id=? ORDER BY revision DESC LIMIT 1", (asset_id,)).fetchone()
    return {"kind": kind, "original_payload": json.loads(opj or "{}"),
            "latest_revision": {"candidate_json": json.loads(rev[0] or "{}") if rev else None,
                                "disposition": rev[1] if rev else None, "reason": rev[2] if rev else None}}

w("== 指定资产核查 ==")
for aid in ["SKILLENT-200022E06121", "SKILLENT-3A2FF9D08501", "SKILLENT-6E35C6F583A4"]:
    w("---", aid)
    p = payload_of(aid)
    if not p:
        w("  未找到")
        continue
    w(json.dumps(p, ensure_ascii=False, indent=1))

w("\n== ability 类资产各分类字段取值分布（全量） ==")
for field in ["entity_kind", "entity_type", "ability_type", "category", "type", "definition_kind", "branch", "audit_status", "quality"]:
    dist = collections.Counter()
    for (pj,) in c.execute("SELECT original_payload_json FROM staging_assets WHERE kind IN ('ability_candidate','ability_instance_candidate')"):
        p = json.loads(pj or "{}")
        inner = p.get("payload") if isinstance(p, dict) and isinstance(p.get("payload"), dict) else p
        v = inner.get(field) if isinstance(inner, dict) else None
        dist[repr(v)] += 1
    w(f"-- {field} --")
    for v, n in dist.most_common():
        w(f"  {v}: {n}")

w("\n== entity_candidate 的 entity_kind / entity_type 分布（全量） ==")
for field in ["entity_kind", "entity_type"]:
    dist = collections.Counter()
    for (pj,) in c.execute("SELECT original_payload_json FROM staging_assets WHERE kind='entity_candidate'"):
        p = json.loads(pj or "{}")
        inner = p.get("payload") if isinstance(p, dict) and isinstance(p.get("payload"), dict) else p
        v = inner.get(field) if isinstance(inner, dict) else None
        dist[repr(v)] += 1
    w(f"-- {field} --")
    for v, n in dist.most_common():
        w(f"  {v}: {n}")

w("\n== item 类资产分类字段分布（全量） ==")
for field in ["entity_kind", "entity_type", "item_type", "category"]:
    dist = collections.Counter()
    for (pj,) in c.execute("SELECT original_payload_json FROM staging_assets WHERE kind IN ('item_candidate','item_instance_candidate')"):
        p = json.loads(pj or "{}")
        inner = p.get("payload") if isinstance(p, dict) and isinstance(p.get("payload"), dict) else p
        v = inner.get(field) if isinstance(inner, dict) else None
        dist[repr(v)] += 1
    w(f"-- {field} --")
    for v, n in dist.most_common():
        w(f"  {v}: {n}")

w("\n== 修订数据结构抽查：staging_asset_revisions 字段 ==")
w([r[1] for r in c.execute("PRAGMA table_info(staging_asset_revisions)")])
w([r[1] for r in c.execute("PRAGMA table_info(staging_assets)")])

w("\n== ability_candidate 样本 3 条完整 payload ==")
for (pj,) in c.execute("SELECT original_payload_json FROM staging_assets WHERE kind='ability_candidate' LIMIT 3"):
    w(json.dumps(json.loads(pj), ensure_ascii=False, indent=1)[:2500])
c.close()
with open(OUT, "w", encoding="utf-8") as f:
    f.write(out.getvalue())
print("written", OUT)
