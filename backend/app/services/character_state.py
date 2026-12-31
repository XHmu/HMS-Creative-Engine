from . import character_growth
from .storage import StorageError

def _historical_instances(current_items, events, chapter):
    by_id = {item["id"]: dict(item) for item in current_items}
    replayed = {}
    for event in sorted(events, key=lambda item: (item["revision"], item["chapter"])):
        before, after = event.get("before"), event.get("after")
        instance_id = (after or before or {}).get("id")
        if not instance_id or instance_id not in by_id or event["chapter"] > chapter:
            continue
        if isinstance(before, dict) and instance_id not in replayed:
            replayed[instance_id] = dict(before)
        if isinstance(after, dict):
            replayed[instance_id] = {**replayed.get(instance_id, {}), **after}
        elif after is None:
            replayed[instance_id] = {**replayed.get(instance_id, {}), "state_unknown": True}
    return [item for item in replayed.values()
            if not item.get("state_unknown") and item.get("acquired_chapter", 0) <= chapter and item.get("active", 0)]

def state_at(c, eid, chapter):
    if chapter < 0: raise StorageError("章节必须为非负整数")
    current = character_growth.list_state(c, eid)
    events = [event for event in current["events"] if event["chapter"] <= chapter]
    professions = _historical_instances(current["professions"], events, chapter)
    skills = _historical_instances(current["skills"], events, chapter)
    equipment = _historical_instances(current["equipment"], events, chapter)
    snapshots = [dict(x) for x in c.execute("SELECT * FROM character_snapshots WHERE character_id=? AND chapter<=? ORDER BY chapter DESC,created_at DESC", (eid, chapter))]
    snapshot = snapshots[0] if snapshots else None
    attributes = [dict(row) for row in c.execute("SELECT * FROM snapshot_attribute_values WHERE snapshot_id=?", (snapshot["id"],))] if snapshot else []
    revisions = [event["revision"] for event in events]
    order_valid = sorted(revisions) == list(range(1, max(revisions, default=0) + 1)) and len(revisions) == len(set(revisions))
    source_ids = sorted({event["source_id"] for event in events if event.get("source_id")})
    return {"chapter": chapter, "snapshot": snapshot, "snapshot_attributes": attributes, "professions": professions, "skills": skills, "equipment": equipment, "events": events, "event_order_valid": order_valid, "source_ids": source_ids, "calculation_trace": {"base_attributes": attributes, "event_count": len(events), "note": "按章节重放事件 before/after，未知状态不自动推导"}, "reconstruction_complete": order_valid and all(not event.get("state_unknown") for event in events)}
