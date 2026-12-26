"""Read-only calculation from explicit base values and declared effects."""
from collections import defaultdict
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError

from . import canon_import, character_growth, mechanics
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
    effect_ref: Title | None = None
    rule_version: Title
    evidence_level: Title
    description: Title
    applies: bool | None = True


class SnapshotInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: Title
    attribute_id: Title
    component: Literal["value", "current_value", "maximum_value"] = "value"


class Calculation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed_secondary_ids: set[Title] | None = None
    base: list[AttributeValue] = Field(default_factory=list, max_length=10000)
    snapshot_inputs: list[SnapshotInput] = Field(default_factory=list, max_length=100)
    effects: list[Effect] = Field(default_factory=list, max_length=10000)


def snapshot_input(c, eid, reference, source_check):
    saved = c.execute("""
        SELECT s.chapter, s.source_id AS snapshot_source, a.key, v.*, x.state_json
        FROM character_snapshots s
        JOIN character_snapshot_context x ON x.snapshot_id=s.id
        JOIN snapshot_attribute_values v ON v.snapshot_id=s.id
        JOIN attribute_definitions a ON a.id=v.attribute_id
        WHERE s.id=? AND s.character_id=? AND v.attribute_id=?""",
        (reference.snapshot_id, eid, reference.attribute_id)).fetchone()
    if saved is None:
        raise StorageError("未找到该人物的快照属性")
    evidence = source_check(saved["source_id"])
    if evidence is None:
        raise StorageError("快照属性缺少受管原著来源")
    try:
        context = json.loads(saved["state_json"])
        candidate = canon_import.Candidate.model_validate(context["canon"])
        value = AttributeValue.model_validate({key: saved[key] for key in AttributeValue.model_fields})
    except (ValidationError, ValueError, TypeError, KeyError) as exc:
        raise StorageError("快照原著证据格式无效") from exc
    observation = next((row for row in candidate.snapshot.attributes if row.attribute_id == saved["key"]), None)
    if (observation is None or candidate.character_id != eid or candidate.snapshot.chapter != saved["chapter"]
            or candidate.source != evidence or saved["snapshot_source"] != evidence.id):
        raise StorageError("快照字段与原始证据的身份、时点或来源不一致")
    supplied = observation.model_dump(include=set(AttributeValue.model_fields))
    supplied.update(attribute_id=reference.attribute_id, source_id=evidence.id)
    if supplied != value.model_dump():
        raise StorageError("快照字段数值、状态或证据等级与原始记录不一致")

    grade = value.evidence_level
    operand = getattr(value, reference.component)
    if grade == "E":
        raise StorageError("存在冲突的字段不能参与计算")
    if operand is None or grade in ("C", "D"):
        kind = "canon_unresolved"
        operand = None
    elif grade == "A" and value.status in ("known", "explicit_zero") and evidence.confirmed_fact:
        kind = "canon_recorded"
    elif grade == "B" and value.status == "derived" and value.derivation and evidence.grade in ("A", "B"):
        if evidence.source_type not in canon_import.FACT_TYPES:
            raise StorageError("B 级原著推导缺少可核验的原著或官方依据，可另行作为手动模拟输入")
        kind = "canon_derived"
    else:
        raise StorageError("该字段不具备确定性原著输入资格")
    return operand, {
        "input_kind": kind, "input_status": value.status, "source_id": evidence.id,
        "source_type": evidence.source_type, "source_grade": evidence.grade,
        "verification_status": evidence.verification_status, "evidence_level": grade,
        "derivation": value.derivation, "snapshot_id": reference.snapshot_id,
        "chapter": saved["chapter"], "component": reference.component,
    }


def calculate(c, eid, request):
    attributes = {r["id"] for r in c.execute("SELECT id FROM attribute_definitions")}
    sources = {r["id"]: r for r in c.execute("SELECT * FROM source_references")}

    def check_source(source_id):
        if source_id is None:
            return
        if source_id not in sources:
            raise StorageError("计算引用的来源不存在")
        row = sources[source_id]
        evidence = canon_import.stored_evidence(row)
        if evidence is None and canon_import.is_managed_source(row):
            raise StorageError("计算引用的受管来源元数据无效")
        if evidence is not None and (evidence.verification_status != "verified" or evidence.grade == "E"):
            raise StorageError("计算引用的原著来源未核验、存在争议或已否决")
        return evidence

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
        if check_source(item.source_id) is not None:
            raise StorageError("受管原著基础值必须通过快照字段引用提交")
        if item.value is None:
            uncertainties[item.attribute_id].append(f"基础值缺失（{item.status}）")
        add_step("base", item.attribute_id, item.value, source_id=item.source_id,
                 evidence_level=item.evidence_level, rule_version=None, description="明确提供的基础值",
                 input_status=item.status, input_kind="manual", derivation=item.derivation)

    historical_keys = set()
    for reference in request.snapshot_inputs:
        key = reference.attribute_id
        if key in values:
            raise StorageError("基础属性不存在或重复")
        operand, evidence = snapshot_input(c, eid, reference, check_source)
        if operand is None:
            uncertainties[key].append("快照字段没有可用于确定性计算的值")
        historical_keys.add(key)
        add_step("base", key, operand, rule_version=None, description="引用原著快照字段", **evidence)

    state = character_growth.list_state(c, eid)
    possession_roles = {"equipment": "equipment", "skill": "skill", "perk": "perk"}
    instances = {item["id"]: ("equipment", item) for item in state["equipment"] if item["active"]}
    instances.update({item["id"]: (item["kind"], item) for item in state["skills"] if item["active"]})
    referenced_instances = set()
    seen = set()
    for effect in request.effects:
        if effect.phase in possession_roles:
            linked = instances.get(effect.instance_id)
            if not linked or linked[0] != effect.phase:
                raise StorageError("效果必须引用该人物相同类型的有效实例")
            ref = linked[1]["effect_ref"]
            if not ref or not ref.strip() or ("effect_ref" in effect.model_fields_set and effect.effect_ref != ref):
                raise StorageError("效果引用 effect_ref 缺失或与实例不符")
            referenced_instances.add(effect.instance_id)
        elif effect.instance_id is not None:
            raise StorageError("此阶段不能引用技能或装备实例")
        if effect.operation != "convert" and effect.from_attribute_id is not None:
            raise StorageError("仅转换效果可指定输入属性")
        origin = effect.instance_id or (effect.source_id, effect.effect_ref or effect.rule_version)
        identity = (effect.phase, origin, effect.attribute_id, effect.operation, effect.from_attribute_id)
        if identity in seen:
            raise StorageError("同一来源的效果重复，请检查计算明细")
        seen.add(identity)
    for key, (role, item) in instances.items():
        if item["effect_ref"] and key not in referenced_instances:
            global_notes.append(f"{possession_roles[role]} 实例 {key} 的效果范围待核实")

    active_secondary = {item["id"] for item in state["professions"]
                        if item["active"] and item["role"] == "secondary"}
    if request.confirmed_secondary_ids and not request.confirmed_secondary_ids <= active_secondary:
        raise StorageError("副职业确认列表包含无效实例")
    careers = set()
    for item in state["professions"]:
        if not item["active"]:
            continue
        career = (item["role"], item["profession_id"])
        if career in careers:
            raise StorageError("存在重复生效的同角色职业，请核实")
        careers.add(career)
        if item["role"] == "secondary":
            if request.confirmed_secondary_ids is None:
                global_notes.append("兼容旧请求：副职业按自身绑定版本预览，适用性待核实")
            elif item["id"] not in request.confirmed_secondary_ids:
                global_notes.append(f"副职业 {item['profession_id']} 成长适用性待核实，未计入")
                continue
        plan = mechanics.historical_plan(c, item["profession_id"], item["rule_revision"])
        path = [mechanics.Progress.model_validate(step) for step in item["path"]]
        result = mechanics.preview(plan, path)
        if result["levels_without_growth_data"]:
            global_notes.append(f"职业 {item['profession_id']} 有缺少成长记录的等级")
        for effect in result["trace"]:
            key = effect["attribute_id"]
            if key in historical_keys:
                continue
            if check_source(effect["source_id"]) is not None:
                raise StorageError("受管原著职业增量缺少独立规则字段证据")
            before = values.get(key)
            if before is None:
                uncertainties[key].append("缺少基础值，职业增量保留在明细")
            add_step("profession", key, before+effect["amount"] if before is not None else None,
                     amount=effect["amount"], source_id=effect["source_id"], evidence_level="待核实",
                     rule_version=str(item["rule_revision"]), description=f"{effect['stage_key']} Lv.{effect['level']}",
                     instance_id=item["id"], role=item["role"], profession_id=item["profession_id"])

    for phase in PHASES[2:-1]:
        # Conversions read the start-of-phase values so reciprocal rules cannot recurse.
        inputs = {key: value for key, value in values.items() if not uncertainties[key]}
        for effect in request.effects:
            if effect.phase != phase:
                continue
            key = effect.attribute_id
            source = effect.from_attribute_id
            if key not in attributes:
                raise StorageError("效果引用的属性不存在")
            if check_source(effect.source_id) is not None:
                raise StorageError("受管原著效果缺少独立规则字段证据")
            if effect.operation == "convert" and source not in attributes:
                raise StorageError("转换效果需要有效的输入属性")
            linked = instances.get(effect.instance_id) if effect.instance_id else None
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
                     from_attribute_id=source,
                     effect_ref=linked[1]["effect_ref"] if linked else effect.effect_ref)

    steps_by_attribute = defaultdict(list)
    for step in trace:
        steps_by_attribute[step["attribute_id"]].append(step["order"])

    return {
        "phases": PHASES,
        "attributes": [
            {"attribute_id": key, "known_subtotal": value,
             "value": value if not uncertainties[key] else None,
             "status": "unknown" if value is None or uncertainties[key] else "derived",
             "reasons": uncertainties[key], "evidence_steps": steps_by_attribute[key]}
            for key, value in values.items()
        ],
        "notes": global_notes,
        "trace": trace,
    }
