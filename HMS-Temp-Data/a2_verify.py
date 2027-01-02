"""A2 verification: old vs new BUSINESS_CATEGORY_EXPR on the real fullbook DB (read-only)."""
import sqlite3, json, io, sys
sys.path.insert(0, r"D:\Documents\HMS-Creative-Engine\Development-CodeBuddy")

DB = r"D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.6.0\HMS-Temp-Data\fullbook-review-data\hms.db"
OUT = r"D:\Documents\HMS-Creative-Engine\Development-CodeBuddy\HMS-Temp-Data\a2_verify.txt"
c = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True)
out = io.StringIO()
def w(*a): print(*a, file=out)

from backend.app.main import BUSINESS_CATEGORY_EXPR as NEW_EXPR

OLD_EXPR = (
    "CASE "
    "WHEN a.kind='entity_candidate' THEN CASE "
    "WHEN TRIM(COALESCE(json_extract(a.original_payload_json,'$.payload.entity_kind'),''))<>'' "
    "THEN TRIM(json_extract(a.original_payload_json,'$.payload.entity_kind')) "
    "ELSE CASE LOWER(TRIM(COALESCE(json_extract(a.original_payload_json,'$.payload.entity_type'),''))) "
    "WHEN 'character' THEN 'character' WHEN 'profession' THEN 'profession' "
    "WHEN 'skill' THEN 'skill' WHEN 'ability' THEN 'ability' "
    "WHEN 'equipment' THEN 'equipment' WHEN 'item' THEN 'item' "
    "WHEN 'race' THEN 'race' WHEN 'organization' THEN 'organization' "
    "WHEN 'faction' THEN 'faction' WHEN 'location' THEN 'location' "
    "WHEN 'creature' THEN 'creature' WHEN 'technology' THEN 'technology' "
    "WHEN 'quest' THEN 'quest' WHEN 'mechanism' THEN 'mechanism' "
    "WHEN 'concept' THEN 'concept' WHEN 'civilization' THEN 'civilization' "
    "WHEN 'blueprint' THEN 'blueprint' ELSE 'entity_candidate' END END "
    "WHEN a.kind='profession_candidate' THEN 'profession' "
    "WHEN a.kind IN ('ability_candidate','ability_instance_candidate') THEN 'ability' "
    "WHEN a.kind IN ('item_candidate','item_instance_candidate') THEN CASE "
    "WHEN TRIM(COALESCE(json_extract(a.original_payload_json,'$.payload.entity_kind'),''))<>'' "
    "THEN TRIM(json_extract(a.original_payload_json,'$.payload.entity_kind')) "
    "ELSE CASE LOWER(TRIM(COALESCE(json_extract(a.original_payload_json,'$.payload.entity_type'),''))) "
    "WHEN 'equipment' THEN 'equipment' WHEN 'item' THEN 'item' ELSE 'item' END END "
    "WHEN a.kind='character_snapshot' THEN 'character' "
    "WHEN a.kind IN ('growth_event','acquisition_candidate') THEN 'growth' "
    "WHEN a.kind IN ('fact_observation','raw_record','source_evidence','mechanism_observation') THEN 'observation' "
    "WHEN a.kind IN ('review_issue','conflict') THEN 'review' "
    "WHEN a.kind LIKE 'legacy_%' THEN 'legacy' "
    "ELSE a.kind END"
)

LATEST = ("LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id "
          "AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id)")

w("== 旧表达式分布 ==")
old = {k: n for k, n in c.execute(f"SELECT {OLD_EXPR} AS biz, count(*) FROM staging_assets a GROUP BY biz ORDER BY count(*) DESC")}
for k, n in old.items(): w(f"  {k}: {n}")

w("\n== 新表达式分布（含候选修订优先） ==")
new = {k: n for k, n in c.execute(f"SELECT {NEW_EXPR} AS biz, count(*) FROM staging_assets a {LATEST} GROUP BY biz ORDER BY count(*) DESC")}
for k, n in new.items(): w(f"  {k}: {n}")

w("\n== 前后差异（类别 -> 条数变化） ==")
keys = sorted(set(old) | set(new))
for k in keys:
    if old.get(k, 0) != new.get(k, 0):
        w(f"  {k}: {old.get(k,0)} -> {new.get(k,0)}")

w("\n== 总数一致性 ==")
w("old total:", sum(old.values()), "new total:", sum(new.values()))

w("\n== 三个指定资产新分类 ==")
LATEST_LOCAL = ("LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id "
                "AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id)")
for lid in ["SKILLENT-200022E06121", "SKILLENT-3A2FF9D08501", "SKILLENT-6E35C6F583A4"]:
    row = c.execute(f"SELECT a.local_id, a.kind, {NEW_EXPR} FROM staging_assets a {LATEST_LOCAL} WHERE a.local_id=?", (lid,)).fetchone()
    w(" ", row)

w("\n== 过滤一致性抽查：business_category='blueprint' 列表 ==")
w(c.execute(f"SELECT count(*) FROM staging_assets a {LATEST} WHERE {NEW_EXPR}='blueprint'").fetchone())
w("\n== ability 家族细分（新） ==")
for r in c.execute(f"""SELECT {NEW_EXPR} AS biz, a.kind, count(*) FROM staging_assets a {LATEST}
 WHERE a.kind IN ('ability_candidate','ability_instance_candidate') GROUP BY biz, a.kind ORDER BY count(*) DESC"""):
    w(" ", r)
c.close()
with open(OUT, "w", encoding="utf-8") as f:
    f.write(out.getvalue())
print("written", OUT)
