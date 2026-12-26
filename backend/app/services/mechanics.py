"""Profession stages and fixed, per-level attribute effects."""
from collections import defaultdict, deque
from datetime import datetime, timezone
import json
from math import fsum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .storage import StorageError

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Level = Annotated[int, Field(strict=True, ge=1, le=10000)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Attribute(Model):
    key: Key
    name: str = Field(min_length=1, max_length=120)
    unit: str | None = Field(default=None, max_length=40)


class Growth(Model):
    level: Level
    attribute_id: str = Field(min_length=1)
    amount: float = Field(ge=-1e12, le=1e12, allow_inf_nan=False)
    source_id: str | None = None


class Stage(Model):
    stage_key: Key
    name: str = Field(min_length=1, max_length=120)
    max_level: Level
    growth: list[Growth] = Field(default_factory=list)


class Transition(Model):
    from_stage: Key
    to_stage: Key
    required_level: Level
    choice_group: Key | None = None


class Plan(Model):
    stages: list[Stage]
    transitions: list[Transition] = Field(default_factory=list)
    revision: int = Field(default=0, ge=0)


class Progress(Model):
    stage_key: Key
    level: Level


class Preview(Model):
    plan: Plan | None = None
    path: list[Progress] = Field(min_length=1)


def validate(plan):
    stages = {stage.stage_key: stage for stage in plan.stages}
    if len(stages) != len(plan.stages):
        raise StorageError("职阶标识重复")
    for stage in plan.stages:
        seen = set()
        for growth in stage.growth:
            key = (growth.level, growth.attribute_id)
            if growth.level > stage.max_level or key in seen:
                raise StorageError("成长等级超过上限，或同级属性重复")
            seen.add(key)

    edges = set()
    outgoing = defaultdict(list)
    indegree = dict.fromkeys(stages, 0)
    for edge in plan.transitions:
        pair = (edge.from_stage, edge.to_stage)
        if pair in edges or any(key not in stages for key in pair):
            raise StorageError("进阶重复或引用未知职阶")
        if edge.required_level > stages[edge.from_stage].max_level:
            raise StorageError("进阶条件超过前置职阶上限")
        edges.add(pair)
        outgoing[edge.from_stage].append(edge.to_stage)
        indegree[edge.to_stage] += 1
    ready = deque(key for key, count in indegree.items() if count == 0)
    visited = 0
    while ready:
        visited += 1
        for target in outgoing[ready.popleft()]:
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
    if visited != len(stages):
        raise StorageError("职阶进阶关系存在循环")


def read(conn, profession_id):
    growth = defaultdict(list)
    for row in conn.execute(
        """SELECT stage_key, level, attribute_id, amount, source_id
           FROM profession_stage_growth WHERE profession_id = ?
           ORDER BY stage_key, level, attribute_id""", (profession_id,),
    ):
        item = dict(row)
        growth[item.pop("stage_key")].append(item)
    stages = [
        dict(row, growth=growth[row["stage_key"]])
        for row in conn.execute(
            """SELECT stage_key, name, max_level FROM profession_stages
               WHERE profession_id = ? ORDER BY stage_key""", (profession_id,),
        )
    ]
    transitions = [
        dict(row) for row in conn.execute(
            """SELECT from_stage, to_stage, required_level, choice_group
               FROM profession_stage_transitions WHERE profession_id = ?
               ORDER BY from_stage, to_stage""", (profession_id,),
        )
    ]
    state = conn.execute("SELECT revision FROM profession_mechanics_state WHERE profession_id=?", (profession_id,)).fetchone()
    return Plan(stages=stages, transitions=transitions, revision=state["revision"] if state else 0)


def validate_database(conn):
    try:
        profession_ids = {row[0] for row in conn.execute("SELECT entity_id FROM professions")}
        for profession_id in profession_ids:
            validate(read(conn, profession_id))
        for state in conn.execute("SELECT profession_id,revision FROM profession_mechanics_state"):
            latest = conn.execute(
                "SELECT MAX(revision) FROM profession_mechanics_versions WHERE profession_id=?",
                (state["profession_id"],),
            ).fetchone()[0]
            if state["revision"] < 0 or (state["revision"] and latest != state["revision"]):
                raise StorageError("职业成长配置版本状态与历史记录不一致："+state["profession_id"])
        for row in conn.execute("SELECT profession_id,revision,plan_json FROM profession_mechanics_versions"):
            payload = json.loads(row["plan_json"])
            Plan.model_validate(payload)
            if payload.get("revision") != row["revision"]:
                raise StorageError("职业成长历史版本号与快照不一致："+row["profession_id"])
    except (ValidationError, ValueError, TypeError) as exc:
        raise StorageError("职业职阶或成长历史数据无效") from exc


def replace(conn, profession_id, plan, *, change_note="更新职业成长配置"):
    validate(plan)
    current = conn.execute("SELECT revision FROM profession_mechanics_state WHERE profession_id=?", (profession_id,)).fetchone()
    current_revision = current["revision"] if current else 0
    if plan.revision != current_revision:
        raise StorageError(f"职业成长配置已被其他页面修改（当前版本 V{current_revision}，提交版本 V{plan.revision}），请重新加载并比较差异")
    next_revision = current_revision + 1
    conn.execute("DELETE FROM profession_stages WHERE profession_id = ?", (profession_id,))
    conn.executemany(
        "INSERT INTO profession_stages VALUES (?, ?, ?, ?)",
        ((profession_id, stage.stage_key, stage.name, stage.max_level) for stage in plan.stages),
    )
    conn.executemany(
        "INSERT INTO profession_stage_growth VALUES (?, ?, ?, ?, ?, ?)",
        (
            (profession_id, stage.stage_key, row.level, row.attribute_id, row.amount, row.source_id)
            for stage in plan.stages for row in stage.growth
        ),
    )
    conn.executemany(
        "INSERT INTO profession_stage_transitions VALUES (?, ?, ?, ?, ?)",
        (
            (profession_id, edge.from_stage, edge.to_stage, edge.required_level, edge.choice_group)
            for edge in plan.transitions
        ),
    )
    timestamp = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    conn.execute(
        "INSERT INTO profession_mechanics_state(profession_id,revision,updated_at) VALUES(?,?,?) "
        "ON CONFLICT(profession_id) DO UPDATE SET revision=excluded.revision,updated_at=excluded.updated_at",
        (profession_id, next_revision, timestamp),
    )
    saved = Plan(stages=plan.stages, transitions=plan.transitions, revision=next_revision)
    conn.execute(
        "INSERT INTO profession_mechanics_versions(profession_id,revision,plan_json,change_note,created_at) VALUES(?,?,?,?,?)",
        (profession_id, next_revision, saved.model_dump_json(), change_note, timestamp),
    )



def history(conn, profession_id):
    return [dict(row) for row in conn.execute(
        "SELECT revision,change_note,created_at FROM profession_mechanics_versions WHERE profession_id=? ORDER BY revision DESC",
        (profession_id,),
    )]


def historical_plan(conn, profession_id, revision):
    row = conn.execute(
        "SELECT plan_json FROM profession_mechanics_versions WHERE profession_id=? AND revision=?",
        (profession_id, revision),
    ).fetchone()
    if row is None:
        raise StorageError("职业成长历史版本不存在")
    try:
        payload = json.loads(row["plan_json"])
        payload["revision"] = read(conn, profession_id).revision
        return Plan.model_validate(payload)
    except Exception as exc:
        raise StorageError("职业成长历史版本损坏") from exc

def preview(plan, path):
    stages = {stage.stage_key: stage for stage in plan.stages}
    edges = {(edge.from_stage, edge.to_stage): edge for edge in plan.transitions}
    groups = set()
    amounts = defaultdict(list)
    trace = []
    missing = []
    previous = None
    for progress in path:
        stage = stages.get(progress.stage_key)
        if stage is None or progress.level > stage.max_level:
            raise StorageError("未知职阶或等级超过上限")
        if previous is None:
            if any(target == stage.stage_key for _, target in edges):
                raise StorageError("成长路线必须从起始职阶开始")
        else:
            edge = edges.get((previous.stage_key, stage.stage_key))
            if edge is None or previous.level < edge.required_level:
                raise StorageError("不满足进阶前置条件")
            if edge.choice_group is not None:
                if edge.choice_group in groups:
                    raise StorageError("同一进阶分支组只能选择一条路线")
                groups.add(edge.choice_group)

        covered = set()
        for growth in stage.growth:
            if growth.level <= progress.level:
                covered.add(growth.level)
                amounts[growth.attribute_id].append(growth.amount)
                trace.append({"stage_key": stage.stage_key, **growth.model_dump()})
        missing.extend(
            {"stage_key": stage.stage_key, "level": level}
            for level in range(1, progress.level + 1) if level not in covered
        )
        previous = progress

    options = [
        {**edge.model_dump(), "eligible": previous.level >= edge.required_level
         and edge.choice_group not in groups}
        for edge in plan.transitions if edge.from_stage == previous.stage_key
    ]
    return {
        "next_transitions": options,
        "total_level": sum(progress.level for progress in path),
        "known_growth": {key: fsum(values) for key, values in amounts.items()},
        "trace": trace,
        "levels_without_growth_data": missing,
    }
