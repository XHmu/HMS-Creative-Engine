"""A1 one-time classification statistics over the fullbook Schema 9 temp DB (read-only)."""
import sqlite3, json, collections

DB = r"D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.6.0\HMS-Temp-Data\fullbook-review-data\hms.db"
c = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True)

BUSINESS_CATEGORY_EXPR = (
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

print("== 1. staging_assets by kind ==")
for k, n in c.execute("SELECT kind, count(*) FROM staging_assets GROUP BY kind ORDER BY count(*) DESC"):
    print(f"  {k}: {n}")

print("\n== 2. current BUSINESS_CATEGORY_EXPR distribution ==")
for k, n in c.execute(f"SELECT {BUSINESS_CATEGORY_EXPR} AS biz, count(*) FROM staging_assets a GROUP BY biz ORDER BY count(*) DESC"):
    print(f"  {k}: {n}")

print("\n== 3. ability-kind assets: payload classification fields ==")
rows = c.execute(
    "SELECT json_extract(a.original_payload_json,'$.payload.entity_kind'),"
    " json_extract(a.original_payload_json,'$.payload.ability_type'),"
    " json_extract(a.original_payload_json,'$.payload.category'),"
    " json_extract(a.original_payload_json,'$.payload.entity_type'),"
    " count(*) FROM staging_assets a "
    "WHERE a.kind IN ('ability_candidate','ability_instance_candidate') GROUP BY 1,2,3,4 ORDER BY 5 DESC LIMIT 40").fetchall()
for ek, at, cat, et, n in rows:
    print(f"  entity_kind={ek!r} ability_type={at!r} category={cat!r} entity_type={et!r}: {n}")

print("\n== 4. keys present in ability payloads (sample union) ==")
keys = collections.Counter()
for (pj,) in c.execute("SELECT original_payload_json FROM staging_assets WHERE kind IN ('ability_candidate','ability_instance_candidate') LIMIT 500"):
    p = json.loads(pj)
    inner = p.get("payload", p) if isinstance(p, dict) else {}
    if isinstance(inner, dict):
        for k in inner: keys[k] += 1
for k, n in keys.most_common(30):
    print(f"  {k}: {n}")
c.close()
