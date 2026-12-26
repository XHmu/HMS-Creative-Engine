"""Validated, append-only canon snapshot import planning for Schema 8."""
import json
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, ValidationError, model_validator

from .character_snapshots import AttributeValue, Snapshot, Title
from .mechanics import Key, Level, Model

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{2,64}$")]
Grade = Literal["A", "B", "C", "D", "E"]
Chapter = Annotated[int, Field(strict=True, ge=1, le=2**63-1)]


SourceType = Literal["novel_text", "author_character_card", "official_material",
                     "fan_work", "manual_research", "derived"]
VerificationStatus = Literal["unverified", "transcribed", "verified", "disputed", "rejected"]
LEGACY_TYPES = {"work_card": "author_character_card", "chapter_text": "novel_text"}
FACT_TYPES = {"novel_text", "author_character_card", "official_material"}


class Evidence(Model):
    id: Identifier
    source_type: SourceType
    title: Title
    chapter: Chapter | None = None
    source_locator: Title | None = None
    quote: Annotated[str, StringConstraints(max_length=2000)] | None = None
    summary: Annotated[str, StringConstraints(max_length=2000)] | None = None
    grade: Grade
    verification_status: VerificationStatus = "unverified"

    @model_validator(mode="before")
    @classmethod
    def legacy_source(cls, raw):
        if not isinstance(raw, dict):
            return raw
        fields = dict(raw)
        if "kind" in fields:
            legacy_kind = fields.pop("kind")
            legacy_type = LEGACY_TYPES.get(legacy_kind) if isinstance(legacy_kind, str) else None
            if not legacy_type or fields.get("source_type", legacy_type) != legacy_type:
                raise ValueError("来源类型无效或冲突")
            fields["source_type"] = legacy_type
        if "location" in fields:
            locator = fields.pop("location")
            if fields.get("source_locator", locator) != locator:
                raise ValueError("来源定位冲突")
            fields["source_locator"] = locator
        for key in ("quote", "summary", "source_locator"):
            if isinstance(fields.get(key), str) and not fields[key].strip():
                fields[key] = None
        return fields

    @model_validator(mode="after")
    def validate_quote(self):
        if self.quote and self.quote == self.summary:
            raise ValueError("原文引用与摘要必须分别提供")
        if (self.quote or self.verification_status == "verified") and not self.source_locator:
            raise ValueError("原文引用或已核验来源须提供来源定位")
        return self

    @property
    def confirmed_fact(self):
        return (self.grade == "A" and self.verification_status == "verified"
                and self.source_type in FACT_TYPES)


class ObservedProfession(Model):
    id: Identifier
    original_name: Title
    role: Literal["main", "secondary"]
    level: Level


class Observation(AttributeValue):
    attribute_id: Key  # Stable attribute dictionary key in the import format.
    original_name: Title
    evidence_level: Grade
    kind: Literal["base", "resource"] = "base"
    source_id: None = None
    formula_status: Literal["unverified"] | None = None

    @model_validator(mode="after")
    def validate_grade(self):
        if self.status == "derived" and self.evidence_level != "B":
            raise ValueError("推导值须标记为 B 级")
        if self.evidence_level in ("B", "C", "D", "E") and self.status in ("known", "explicit_zero"):
            raise ValueError("非 A 级证据不能作为原著明确数值")
        if self.status == "known":
            numbers = (self.value, self.current_value, self.maximum_value)
            if all(value in (None, 0) for value in numbers):
                raise ValueError("明确为零的属性须标记 explicit_zero")
        return self


class Panel(Snapshot):
    chapter: Chapter
    source_id: None = None
    evidence: None = None
    attributes: list[Observation] = Field(min_length=1, max_length=100)


class Candidate(Model):
    data_id: Identifier
    character_id: Identifier
    original_name: Title
    source: Evidence
    snapshot: Panel
    professions: list[ObservedProfession] = Field(default_factory=list, max_length=50)
    vigor_trait: Title | None = None
    equipment_note: Title | None = None

    @model_validator(mode="after")
    def validate_links(self):
        if self.source.chapter is not None and self.snapshot.chapter != self.source.chapter:
            raise ValueError("快照章节必须与来源时点一致")
        if self.source.grade != "A":
            fields = self.snapshot.model_dump(exclude={"name", "chapter", "attributes"})
            if self.professions or self.vigor_trait or any(value is not None for value in fields.values()):
                raise ValueError("非 A 级来源不能写入无独立证据等级的面板字段")
            if any(row.evidence_level == "A" for row in self.snapshot.attributes):
                raise ValueError("属性证据等级不能高于来源声明")
        for keys in ([row.attribute_id for row in self.snapshot.attributes],
                     [row.id for row in self.professions]):
            if len(set(keys)) != len(keys):
                raise ValueError("快照内属性或职业标识重复")
        if self.character_id in {row.id for row in self.professions}:
            raise ValueError("人物与职业标识重叠")
        return self


class Batch(Model):
    records: list[dict] = Field(min_length=1, max_length=100)


def source_fields(source):
    family = {"fan_work": "fanmade", "derived": "derived"}.get(source.source_type, "canon")
    return {
        "id": source.id, "source_type": family, "title": source.title,
        "chapter_number": source.chapter, "location": source.source_locator, "quote": source.quote,
        "notes": json.dumps({
            "canon_evidence": {"source_type": source.source_type,
                               "verification_status": source.verification_status,
                               "grade": source.grade, "summary": source.summary}
        }, ensure_ascii=False),
    }


def source_metadata(row):
    try:
        notes = json.loads(row["notes"] or "null")
    except (ValueError, TypeError):
        return {}
    return notes if isinstance(notes, dict) else {}


def is_managed_source(row):
    notes = source_metadata(row)
    return "canon_evidence" in notes or (
        set(notes) == {"kind", "grade"} and notes["kind"] in tuple(LEGACY_TYPES)
    )


def stored_evidence(row):
    """Read managed evidence and conservatively classify first-round records."""
    try:
        notes = source_metadata(row)
        fields = notes.get("canon_evidence")
        quote = row["quote"]
        if fields is None and set(notes) == {"kind", "grade"} and notes["kind"] in LEGACY_TYPES:
            fields = {"source_type": LEGACY_TYPES[notes["kind"]], "grade": notes["grade"],
                      "verification_status": "unverified", "summary": quote}
            quote = None
        if fields is None:
            return None
        return Evidence.model_validate({
            **fields, "id": row["id"], "title": row["title"], "chapter": row["chapter_number"],
            "source_locator": row["location"], "quote": quote,
        })
    except (ValueError, TypeError, KeyError):
        return None


def source_view(row):
    evidence = stored_evidence(row)
    if evidence is None:
        return row
    return {**row, "quote": evidence.quote, "canon_evidence": evidence.model_dump(),
            "confirmed_fact": evidence.confirmed_fact}


def candidate_view(candidate):
    """Keep raw stored records intact while projecting the current API shape."""
    incoming = candidate.model_dump(mode="json")
    observation_conflict = any(row.evidence_level == "E" for row in candidate.snapshot.attributes)
    incoming["confirmed_fact"] = candidate.source.confirmed_fact and not observation_conflict
    return incoming


def same_evidence(previous, incoming):
    try:
        normalized = candidate_view(Candidate.model_validate(previous))
    except ValidationError:
        return False
    return {key: value for key, value in normalized.items() if key != "data_id"} == {
        key: value for key, value in incoming.items() if key != "data_id"
    }


def plan(conn, batch):
    """Return a read-only report and the records eligible for append."""
    report = {"counts": dict.fromkeys(("new", "updated", "duplicate", "conflict", "invalid"), 0),
              "records": []}
    ready = []
    by_point = {}
    by_id = {}
    identities = {}
    sources = {}
    attribute_kinds = {}

    def add(status, **details):
        report["counts"][status] += 1
        report["records"].append({"status": status, **details})

    for index, raw in enumerate(batch.records, 1):
        try:
            item = Candidate.model_validate(raw)
        except ValidationError as exc:
            add("invalid", index=index, errors=exc.errors(include_context=False, include_input=False, include_url=False))
            continue
        incoming = candidate_view(item)
        point = (item.character_id, item.snapshot.chapter)
        saved = conn.execute("""
            SELECT s.id, c.state_json FROM character_snapshots s
            LEFT JOIN character_snapshot_context c ON c.snapshot_id=s.id
            WHERE s.character_id=? AND s.chapter=?""", point).fetchall()
        prior = []
        for row in saved:
            context = json.loads(row["state_json"] or "null")
            canon = context.get("canon") if isinstance(context, dict) else None
            if canon:
                try:
                    prior.append(Candidate.model_validate(canon).model_dump(mode="json"))
                except ValidationError:
                    prior.append(canon)
            else:
                prior.append({
                    "snapshot": dict(conn.execute("SELECT * FROM character_snapshots WHERE id=?", (row["id"],)).fetchone()),
                    "attributes": [dict(value) for value in conn.execute(
                        "SELECT * FROM snapshot_attribute_values WHERE snapshot_id=?", (row["id"],))],
                    "source": dict(source) if (source := conn.execute(
                        "SELECT r.* FROM source_references r JOIN character_snapshots s ON s.source_id=r.id WHERE s.id=?",
                        (row["id"],)).fetchone()) else None,
                })
        if point in by_point:
            prior.append(by_point[point])
        reused = conn.execute("""
            SELECT json_extract(state_json, '$.canon') FROM character_snapshot_context
            WHERE json_valid(state_json) AND json_extract(state_json, '$.canon.data_id')=?""",
            (item.data_id,)).fetchall()
        prior.extend(json.loads(row[0]) for row in reused)
        if item.data_id in by_id:
            prior.append(by_id[item.data_id])

        errors = []
        for eid, name, kind in [(item.character_id, item.original_name, "character"),
                                *((row.id, row.original_name, "profession") for row in item.professions)]:
            existing = conn.execute("SELECT name, entity_type, status FROM entities WHERE id=?", (eid,)).fetchone()
            if ((existing and tuple(existing) != (name, kind, "active"))
                    or (eid in identities and identities[eid] != (name, kind))):
                errors.append(f"实体标识或原文名冲突：{eid}")
        source = source_fields(item.source)
        existing_source = conn.execute("SELECT * FROM source_references WHERE id=?", (item.source.id,)).fetchone()
        if ((existing_source and stored_evidence(existing_source) != item.source)
                or (item.source.id in sources and sources[item.source.id] != source)):
            errors.append(f"来源标识冲突：{item.source.id}")
            if existing_source:
                prior.append({"source": source_view(dict(existing_source))})
        if item.source.verification_status == "rejected":
            add("invalid", index=index, incoming=incoming, errors=["来源已否决，禁止写入"])
            continue
        if item.source.verification_status == "disputed":
            errors.append("来源有争议，等待人工裁决")
        if any(row.evidence_level == "E" for row in item.snapshot.attributes) or item.source.grade == "E":
            errors.append("证据含未裁决冲突")
        for row in item.snapshot.attributes:
            existing = conn.execute("SELECT category, data_type FROM attribute_definitions WHERE key=?",
                                    (row.attribute_id,)).fetchone()
            if ((existing and (existing["data_type"] not in ("integer", "number", "decimal")
                               or (existing["category"] == "resource") != (row.kind == "resource")))
                    or (row.attribute_id in attribute_kinds and attribute_kinds[row.attribute_id] != row.kind)):
                errors.append(f"属性字典类型不符：{row.attribute_id}")
        if errors or any(not same_evidence(previous, incoming) for previous in prior):
            add("conflict", index=index, incoming=incoming, existing=prior, errors=errors)
        elif prior:
            add("duplicate", index=index, incoming=incoming)
            by_id[item.data_id] = incoming
        else:
            add("new", index=index, incoming=incoming,
                relationships={"character": item.character_id, "source": item.source.id,
                               "professions": [row.id for row in item.professions],
                               "attributes": [row.attribute_id for row in item.snapshot.attributes]})
            by_point[point] = by_id[item.data_id] = incoming
            identities[item.character_id] = (item.original_name, "character")
            identities.update({row.id: (row.original_name, "profession") for row in item.professions})
            sources[item.source.id] = source
            attribute_kinds.update({row.attribute_id: row.kind for row in item.snapshot.attributes})
            ready.append(item)
    return report, ready
