"""Character progression commands. The caller owns the write transaction."""
import json
from typing import Literal, get_args
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import mechanics
from .character_snapshots import Count, Title
from .storage import StorageError

EventKind = Literal[
    "profession_level_up", "profession_stage_advancement", "profession_branch_selection",
    "profession_acquired", "profession_removed", "life_tier_advancement", "race_evolution",
    "attribute_allocation", "skill_acquired", "skill_level_up", "equipment_acquired",
    "skill_removed", "equipment_removed", "manual_adjustment",
]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: EventKind
    chapter: Count
    expected_growth_revision: Count
    expected_epoch: Title
    source_id: str | None = None
    evidence: str | None = None
    instance_id: str | None = None
    definition_id: str | None = None
    role: Literal["main", "secondary"] | None = None
    stage_key: str | None = None
    level: Count | None = Field(default=None, ge=1)
    skill_kind: Literal["skill", "perk"] = "skill"
    effect_ref: Title | None = None
    before: dict | None = None
    after: dict | None = None


def rows(c, sql, args):
    return [dict(r) for r in c.execute(sql, args)]


def instance(c, table, eid, instance_id):
    found = rows(c, f"SELECT * FROM {table} WHERE character_id=? AND id=?", (eid, instance_id))
    if not found or not found[0]["active"]:
        raise StorageError("有效实例不存在")
    return found[0]


def profession_path(c, instance_id):
    return rows(c, """SELECT stage_key,level FROM character_profession_stages
                      WHERE instance_id=? ORDER BY position""", (instance_id,))


def revision(c, eid):
    return c.execute("SELECT coalesce(max(revision),0) FROM growth_events WHERE character_id=?", (eid,)).fetchone()[0]


def list_state(c, eid):
    professions = rows(c, """SELECT * FROM character_professions WHERE character_id=?
                             ORDER BY sort_order,id""", (eid,))
    for item in professions:
        item["path"] = profession_path(c, item["id"])
        item["cumulative_level"] = sum(p["level"] for p in item["path"])
    events = rows(c, "SELECT * FROM growth_events WHERE character_id=? ORDER BY chapter DESC,revision DESC", (eid,))
    for event in events:
        for field in ("before", "after"):
            event[field] = json.loads(event.pop(field + "_json"))
    return {
        "revision": revision(c, eid), "professions": professions,
        "skills": rows(c, "SELECT * FROM character_skill_instances WHERE character_id=? ORDER BY id", (eid,)),
        "equipment": rows(c, "SELECT * FROM character_equipment_instances WHERE character_id=? ORDER BY id", (eid,)),
        "events": events,
    }


def profession_command(c, eid, command):
    if command.kind == "profession_acquired":
        if not command.definition_id or not command.role or not command.stage_key:
            raise StorageError("请选择职业、主副职业和起始职阶")
        if c.execute(
            "SELECT 1 FROM character_professions WHERE character_id=? AND profession_id=? AND role=? AND active=1",
            (eid, command.definition_id, command.role),
        ).fetchone():
            raise StorageError("该主副职位置已有相同职业")
        plan = mechanics.read(c, command.definition_id)
        path = [mechanics.Progress(stage_key=command.stage_key, level=1)]
        mechanics.preview(plan, path)
        if command.role == "main" and c.execute(
            "SELECT 1 FROM character_professions WHERE character_id=? AND role='main' AND active=1", (eid,)
        ).fetchone():
            raise StorageError("人物已有生效的主职业")
        key = uuid4().hex
        c.execute(
            "INSERT INTO character_professions VALUES (?,?,?,?,?,?,?,?,?)",
            (key, eid, command.definition_id, plan.revision, command.role, command.chapter,
             1, command.expected_growth_revision, command.source_id),
        )
        c.execute("INSERT INTO character_profession_stages VALUES (?,0,?,1)", (key, command.stage_key))
        return None, dict(instance(c, "character_professions", eid, key), path=profession_path(c, key))

    original = instance(c, "character_professions", eid, command.instance_id)
    key = original["id"]
    prior = profession_path(c, key)
    before = dict(original, path=prior)
    if command.kind == "profession_removed":
        c.execute("UPDATE character_professions SET active=0 WHERE id=?", (key,))
        return before, dict(before, active=0)

    plan = mechanics.historical_plan(c, original["profession_id"], original["rule_revision"])
    path = [mechanics.Progress.model_validate(step) for step in prior]
    if command.kind == "profession_level_up":
        stage = next((s for s in plan.stages if s.stage_key == path[-1].stage_key), None)
        if stage is None or path[-1].level >= stage.max_level:
            raise StorageError("职业已达到职阶等级上限")
        path[-1] = path[-1].model_copy(update={"level": path[-1].level+1})
        mechanics.preview(plan, path)
        c.execute("UPDATE character_profession_stages SET level=? WHERE instance_id=? AND position=?",
                  (path[-1].level, key, len(path)-1))
    else:
        edge = next((t for t in plan.transitions
                     if t.from_stage == path[-1].stage_key and t.to_stage == command.stage_key), None)
        if not edge or bool(edge.choice_group) != (command.kind == "profession_branch_selection"):
            raise StorageError("所选职阶与进阶事件类型不匹配")
        path.append(mechanics.Progress(stage_key=edge.to_stage, level=1))
        mechanics.preview(plan, path)
        c.execute("INSERT INTO character_profession_stages VALUES (?,?,?,1)", (key, len(path)-1, edge.to_stage))
    return before, dict(original, path=profession_path(c, key))


def possession_command(c, eid, command):
    is_skill = command.kind.startswith("skill")
    table = "character_skill_instances" if is_skill else "character_equipment_instances"
    if command.kind.endswith("_acquired"):
        definition_table = "skills" if is_skill else "equipment"
        definition = c.execute(f"SELECT * FROM {definition_table} WHERE entity_id=?", (command.definition_id,)).fetchone()
        if definition is None:
            raise StorageError("技能或装备定义不存在")
        if is_skill and definition["max_level"] is not None and command.level and command.level > definition["max_level"]:
            raise StorageError("超过技能等级上限")
        key = uuid4().hex
        args = (key, eid, command.definition_id)
        if is_skill:
            args += (command.skill_kind,)
        args += (command.level, command.chapter, 1, command.effect_ref, command.source_id)
        c.execute(f"INSERT INTO {table} VALUES ({','.join('?' for _ in args)})", args)
        return None, instance(c, table, eid, key)

    before = instance(c, table, eid, command.instance_id)
    if command.kind.endswith("_removed"):
        c.execute(f"UPDATE {table} SET active=0 WHERE id=?", (before["id"],))
        return before, dict(before, active=0)
    if before["level"] is None:
        raise StorageError("未知技能等级无法直接升级")
    level = before["level"] + 1
    maximum = c.execute("SELECT max_level FROM skills WHERE entity_id=?", (before["definition_id"],)).fetchone()[0]
    if maximum is not None and level > maximum:
        raise StorageError("超过技能等级上限")
    c.execute(f"UPDATE {table} SET level=? WHERE id=?", (level, before["id"]))
    return before, dict(before, level=level)


def apply(c, eid, command, timestamp):
    if command.kind.startswith("profession_"):
        before, after = profession_command(c, eid, command)
    elif command.kind.startswith(("skill_", "equipment_")):
        before, after = possession_command(c, eid, command)
    else:
        before, after = command.before, command.after
        if before == after:
            raise StorageError("请至少提供一侧状态，前后状态不能相同")
    c.execute("INSERT INTO growth_events VALUES (?,?,?,?,?,?,?,?,?,?)", (
        uuid4().hex, eid, command.expected_growth_revision+1, command.kind, command.chapter,
        command.source_id, command.evidence, json.dumps(before, ensure_ascii=False, allow_nan=False),
        json.dumps(after, ensure_ascii=False, allow_nan=False), timestamp,
    ))


def validate_database(c):
    """Reject imported states that could not have been produced by the engine."""
    for row in c.execute("SELECT * FROM character_professions"):
        steps = profession_path(c, row["id"])
        if not steps:
            raise StorageError("职业实例缺少职阶记录")
        plan = mechanics.historical_plan(c, row["profession_id"], row["rule_revision"])
        try:
            mechanics.preview(plan, [mechanics.Progress.model_validate(step) for step in steps])
        except ValueError as exc:
            raise StorageError("职业实例路线无效") from exc
    revisions = {}
    for row in c.execute("SELECT * FROM growth_events ORDER BY character_id,revision"):
        key = row["character_id"]
        expected = revisions.get(key, 0) + 1
        if row["kind"] not in get_args(EventKind) or row["revision"] != expected:
            raise StorageError("人物成长事件类型或序号无效")
        for field in ("before_json", "after_json"):
            try:
                value = json.loads(row[field], parse_constant=lambda token: float(token))
                json.dumps(value, allow_nan=False)
                if value is not None and not isinstance(value, dict):
                    raise ValueError("事件状态必须为对象")
            except ValueError as exc:
                raise StorageError("人物成长事件状态无效") from exc
        revisions[key] = expected
