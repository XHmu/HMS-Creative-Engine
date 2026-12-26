"""Immutable chapter snapshots and their recorded evidence."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints, model_validator

Count = Annotated[int, Field(strict=True, ge=0, le=2**63-1)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class AttributeValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attribute_id: Title
    status: Literal["known", "explicit_zero", "unknown", "not_provided", "derived",
                    "temporary_unavailable", "not_applicable"]
    value: FiniteFloat | None = None
    current_value: FiniteFloat | None = None
    maximum_value: FiniteFloat | None = None
    unit: str | None = None
    source_id: str | None = None
    evidence_level: str | None = None
    derivation: str | None = None

    @model_validator(mode="after")
    def validate_numbers(self):
        numbers = [n for n in (self.value, self.current_value, self.maximum_value) if n is not None]
        if self.status in ("known", "derived", "explicit_zero"):
            if not numbers or (self.status == "explicit_zero" and any(n != 0 for n in numbers)):
                raise ValueError("数值状态与记录的数值不一致")
        elif numbers:
            raise ValueError("未确定的属性不能带数值")
        if self.status == "derived" and not (self.derivation or "").strip():
            raise ValueError("推导数值需要填写推导说明")
        return self


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapter: Count
    name: Title
    total_level: Count | None = None
    experience: Count | None = None
    race: str | None = None
    template: str | None = None
    energy_level: Count | None = None
    power_rank: str | None = None
    vigor_level: Count | None = None
    free_attribute_points: Count | None = None
    potential_points: Count | None = None
    source_id: str | None = None
    evidence: str | None = None
    attributes: list[AttributeValue] = Field(default_factory=list)


class CreateSnapshot(Snapshot):
    expected_version: int
    expected_revision: str


class CopySnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapter: Count
    name: Title
    expected_version: int
    expected_revision: str


def validate_database(conn):
    from pydantic import ValidationError
    from .storage import StorageError

    try:
        for row in conn.execute("SELECT * FROM character_snapshots"):
            fields = dict(row)
            for key in ("id", "character_id", "created_at"):
                fields.pop(key)
            Snapshot.model_validate(fields)
        for row in conn.execute("SELECT * FROM snapshot_attribute_values"):
            fields = dict(row)
            fields.pop("snapshot_id")
            AttributeValue.model_validate(fields)
    except ValidationError as exc:
        raise StorageError("人物快照数据无效") from exc
