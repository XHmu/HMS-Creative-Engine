"""Verify 3 specified assets by local_id + inspect edited revisions (read-only)."""
import sqlite3, json, io

DB = r"D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.6.0\HMS-Temp-Data\fullbook-review-data\hms.db"
OUT = r"D:\Documents\HMS-Creative-Engine\Development-CodeBuddy\HMS-Temp-Data\a1_assets.txt"
c = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True)
out = io.StringIO()
def w(*a): print(*a, file=out)

w("== 指定资产核查（按 local_id） ==")
for lid in ["SKILLENT-200022E06121", "SKILLENT-3A2FF9D08501", "SKILLENT-6E35C6F583A4"]:
    w("---", lid)
    rows = c.execute("SELECT asset_id, kind, original_payload_json FROM staging_assets WHERE local_id=?", (lid,)).fetchall()
    if not rows:
        w("  未找到")
        continue
    for aid, kind, opj in rows:
        w(f"  asset_id={aid} kind={kind}")
        p = json.loads(opj or "{}")
        w("  payload.payload:", json.dumps(p.get("payload", {}), ensure_ascii=False))
        for rev, cj, disp, reason in c.execute("SELECT revision, candidate_json, disposition, reason FROM staging_asset_revisions WHERE asset_id=? ORDER BY revision", (aid,)):
            w(f"  rev{rev} disposition={disp} reason={reason}")
            if cj:
                cp = json.loads(cj)
                w("   candidate:", json.dumps(cp.get("payload", cp), ensure_ascii=False)[:600])

w("\n== 修订分布 ==")
for r in c.execute("SELECT disposition, count(*) FROM staging_asset_revisions GROUP BY disposition ORDER BY count(*) DESC"):
    w(" ", r)
w("\n== 多修订资产数 ==")
w(c.execute("SELECT count(*) FROM (SELECT asset_id FROM staging_asset_revisions GROUP BY asset_id HAVING count(*)>1)").fetchone()[0])

w("\n== 已编辑候选示例（candidate_json 与 original 不同的 entity_kind） ==")
q = """
SELECT a.local_id, a.kind, a.original_payload_json, r.candidate_json
FROM staging_assets a JOIN staging_asset_revisions r
 ON r.asset_id=a.asset_id AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id)
WHERE r.disposition IN ('edited','accepted_edited','edited_accepted')
LIMIT 3"""
for row in c.execute(q):
    w(json.dumps({"local_id": row[0], "kind": row[1], "orig_payload_payload": json.loads(row[2]).get("payload"),
                  "cand_payload": (json.loads(row[3] or "{}").get("payload"))}, ensure_ascii=False)[:900])
c.close()
with open(OUT, "w", encoding="utf-8") as f:
    f.write(out.getvalue())
print("written", OUT)
