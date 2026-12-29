"""One secondary profession document for the browser form and both batch formats."""
import csv
import io
import json
from typing import Literal

from pydantic import Field, ValidationError, model_validator

from .profession_routes import Level, Model, Note, Text


class SecondaryStage(Model):
    name: Text
    max_level: Level | None = None


class SecondaryProfile(Model):
    max_level: Level | None = None
    stages: list[SecondaryStage] = Field(default_factory=list, max_length=30)
    requirements: Note = ""
    effects: Note = ""
    main_profession_id: str | None = Field(default=None, min_length=2, max_length=64)
    source_id: str | None = Field(default=None, min_length=1, max_length=200)
    evidence_grade: str = Field(default="D", pattern=r"^[A-E]$")

    @model_validator(mode="after")
    def validate_stages(self):
        if len({stage.name for stage in self.stages}) != len(self.stages):
            raise ValueError("成长阶段名称重复")
        if self.max_level is not None and any(
            stage.max_level is not None and stage.max_level > self.max_level for stage in self.stages
        ):
            raise ValueError("成长阶段超过副职业上限")
        return self


class SecondaryRecord(Model):
    id: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: Text
    revision: int = Field(default=0, ge=0, strict=True)
    profile: SecondaryProfile


class Batch(Model):
    format: Literal["json", "csv"]
    content: str = Field(min_length=1, max_length=1_000_000)
    commit: bool = False


CSV_FIELDS = {"id", "name", "revision", *SecondaryProfile.model_fields}


def decode(batch):
    if batch.format == "json":
        parsed = json.loads(batch.content)
        if not isinstance(parsed, list):
            raise ValueError("JSON 必须为副职业记录数组")
        return parsed

    reader = csv.DictReader(io.StringIO(batch.content.lstrip("\ufeff"), newline=""), strict=True)
    header = reader.fieldnames or []
    if len(set(header)) != len(header) or not {"id", "name"} <= set(header) or set(header) - CSV_FIELDS:
        raise ValueError("CSV 标题必须包含 id、name，且不能有重复或未知列")
    records = []
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"CSV 第 {reader.line_num} 行列数与标题不同")
        fields = {key: value.strip() for key, value in row.items() if value.strip()}
        try:
            profile = {key: fields[key] for key in SecondaryProfile.model_fields if key in fields}
            for key in ("max_level", "stages"):
                if key in profile:
                    profile[key] = json.loads(profile[key])
            revision = int(fields.get("revision", "0"))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"CSV 第 {reader.line_num} 行的版本、等级或阶段格式无效") from exc
        records.append({"id": fields.get("id", ""), "name": fields.get("name", ""),
                        "revision": revision, "profile": profile})
    return records


def parse(batch):
    try:
        raw = decode(batch)
        if not 1 <= len(raw) <= 100:
            raise ValueError("每批须包含 1～100 条副职业记录")
    except (ValueError, csv.Error) as exc:
        return [], [{"index": 0, "status": "invalid", "message": str(exc)}]
    valid, errors = [], []
    for index, value in enumerate(raw, 1):
        try:
            valid.append((index, SecondaryRecord.model_validate(value)))
        except ValidationError as exc:
            issues = "；".join(f"{'.'.join(map(str, issue['loc']))} {issue['msg']}" for issue in exc.errors())
            errors.append({"index": index, "status": "invalid", "message": issues})
    return valid, errors
