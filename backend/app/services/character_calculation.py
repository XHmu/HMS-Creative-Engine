"""Read-only calculation from explicit base values and declared effects."""
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from . import character_growth, mechanics
from .character_snapshots import AttributeValue, Title
from .storage import StorageError

PHASES = ("base", "profession", "vigor", "skill", "perk", "equipment", "condition", "final")


class Effect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phase: Literal["vigor", "skill", "perk", "equipment", "condition"]
    attribute_id: Title
    operation: Literal["add", "multiply", "convert"]
    amount: FiniteFloat = Field(ge=-1e12, le=1e12)
    from_attribute_id: str | None = None
    source_id: str | None = None
    instance_id: str | None = None
    rule_version: Title
    evidence_level: Title
    description: Title
    applies: bool | None = True


class Calculation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base: list[AttributeValue] = Field(default_factory=list, max_length=10000)
    effects: list[Effect] = Field(default_factory=list, max_length=10000)


def calculate(c, eid, request):
    attributes = {r["id"] for r in c.execute("SELECT id FROM attribute_definitions")}
    sources = {r["id"] for r in c.execute("SELECT id FROM source_references")}
    values = {}
    trace = []
    uncertainties = defaultdict(list)
    global_notes = []

    def add_step(phase, key, after, **details):
        before = values.get(key)
        if after is not None and not -1e100 <= after <= 1e100:
            raise StorageError("计算结果超出支持范围")
        values[key] = after
        trace.append(dict(order=len(trace)+1, phase=phase, attribute_id=key, before=before,
                          after=after, delta=after-before if before is not None and after is not None else None,
                          **details))

    for item in request.base:
        if item.attribute_id not in attributes or item.attribute_id in values:
            raise StorageError("基础属性不存在或重复")
        if item.source_id and item.source_id not in sources:
            raise StorageError("基础属性来源不存在")
        if item.value is None:
            uncertainties[item.attribute_id].append(f"基础值缺失（{item.status}）")
        add_step("base", item.attribute_id, item.value, source_id=item.source_id,
                 evidence_level=item.evidence_level, rule_version=None, description="明确提供的基础值",
                 input_status=item.status)

    state = character_growth.list_state(c, eid)
    possession_roles = {"equipment": "equipment", "skill": "skill", "perk": "perk"}
    instances = {item["id"]: ("equipment", item) for item in state["equipment"] if item["active"]}
    instances.update({item["id"]: (item["kind"], item) for item in state["skills"] if item["active"]})
    referenced_instances = {effect.instance_id for effect in request.effects if effect.instance_id}
    for key, (role, item) in instances.items():
        if item["effect_ref"] and key not in referenced_instances:
            global_notes.append(f"{possession_roles[role]} 实例 {key} 的效果引用尚未解析")

    for item in state["professions"]:
        if not item["active"]:
            continue
        plan = mechanics.historical_plan(c, item["profession_id"], item["rule_revision"])
        path = [mechanics.Progress.model_validate(step) for step in item["path"]]
        result = mechanics.preview(plan, path)
        if result["levels_without_growth_data"]:
            global_notes.append(f"职业 {item['profession_id']} 有缺少成长记录的等级")
        for effect in result["trace"]:
            key = effect["attribute_id"]
            before = values.get(key)
            if before is None:
                uncertainties[key].append("缺少基础值，职业增量保留在明细")
            add_step("profession", key, before+effect["amount"] if before is not None else None,
                     amount=effect["amount"], source_id=effect["source_id"], evidence_level="待核实",
                     rule_version=str(item["rule_revision"]), description=f"{effect['stage_key']} Lv.{effect['level']}",
                     instance_id=item["id"])

    for phase in PHASES[2:-1]:
        # Conversions read the start-of-phase values so reciprocal rules cannot recurse.
        inputs = values.copy()
        for effect in request.effects:
            if effect.phase != phase:
                continue
            key = effect.attribute_id
            source = effect.from_attribute_id
            if key not in attributes or (effect.source_id and effect.source_id not in sources):
                raise StorageError("效果引用的属性或来源不存在")
            if effect.operation == "convert" and source not in attributes:
                raise StorageError("转换效果需要有效的输入属性")
            linked = instances.get(effect.instance_id) if effect.instance_id else None
            if effect.instance_id and (linked is None or linked[0] != phase):
                raise StorageError("效果必须引用该人物相同类型的有效实例")
            if effect.applies is False:
                continue
            before = values.get(key)
            operand = inputs.get(source) if effect.operation == "convert" else effect.amount
            if effect.applies is None or before is None or operand is None:
                uncertainties[key].append(f"{effect.description} 的条件或输入未核实")
                after = before
            elif effect.operation == "multiply":
                after = before * operand
            else:
                after = before + (operand * effect.amount if effect.operation == "convert" else operand)
            add_step(phase, key, after, amount=effect.amount, source_id=effect.source_id,
                     evidence_level=effect.evidence_level, rule_version=effect.rule_version,
                     description=effect.description, instance_id=effect.instance_id,
                     effect_ref=linked[1]["effect_ref"] if linked else None)

    return {
        "phases": PHASES,
        "attributes": [
            {"attribute_id": key, "known_subtotal": value,
             "value": value if not uncertainties[key] and not global_notes else None,
             "status": "unknown" if value is None or uncertainties[key] or global_notes else "derived",
             "reasons": uncertainties[key] + global_notes}
            for key, value in values.items()
        ],
        "notes": global_notes,
        "trace": trace,
    }
