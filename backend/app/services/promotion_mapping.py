"""Versioned staging→formal mapping registry (read-only preview / dry-run).

Loads ``promotion_mapping_registry.json`` from this package directory and
validates it against the locked formal contract (``main.TYPES`` /
``main.ENTITY_TYPES`` / ``main.FIELDS`` / ``backend/schema.sql``).

The registry is the ONLY authority for kind→entity_type and candidate-field
mapping. A missing mapping is a blocker; the loader never falls back to
heuristic inference (e.g. ``kind in TYPES``).
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.app.core.config import PROJECT_ROOT

_REGISTRY_PATH = Path(__file__).with_name("promotion_mapping_registry.json")
_SCHEMA_PATH = PROJECT_ROOT / "backend" / "schema.sql"

SUPPORTED_REGISTRY_MAJOR = 1


class RegistryError(RuntimeError):
    """Raised when the registry cannot be loaded or fails validation."""


def _parse_schema_columns(schema_sql: str) -> dict[str, set[str]]:
    """Return {table: {column}} parsed from CREATE TABLE statements in schema.sql."""
    tables: dict[str, set[str]] = {}
    for line in schema_sql.splitlines():
        s = line.strip()
        low = s.lower()
        if low.startswith("create table"):
            # CREATE TABLE [IF NOT EXISTS] name(col1 type, col2 type, ...)
            name_part = s.split("(", 1)[0]
            tokens = name_part.split()
            name = tokens[-1].strip('"').strip("'") if tokens else ""
            cols: set[str] = set()
            if "(" in s:
                body = s[s.index("(") + 1: s.rindex(")")] if ")" in s else s[s.index("(") + 1:]
                for chunk in body.split(","):
                    chunk = chunk.strip()
                    if not chunk:
                        continue
                    head = chunk.split()[0].strip().strip('"').strip("'").lower()
                    if head in {"primary", "foreign", "unique", "check", "constraint"}:
                        continue
                    cols.add(chunk.split()[0].strip().strip('"').strip("'"))
            if name:
                tables[name] = cols
    return tables


@lru_cache(maxsize=1)
def _schema_columns() -> dict[str, set[str]]:
    return _parse_schema_columns(_SCHEMA_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load() -> dict[str, Any]:
    """Load and validate the registry. Raises RegistryError on any failure."""
    try:
        raw = _REGISTRY_PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise RegistryError(f"mapping registry unreadable: {exc}") from exc
    _validate(data)
    return data


def _validate_enums(data: dict[str, Any]) -> None:
    """Validate the registry ``enums`` declaration section (v1.2.0).

    Every enum must explicitly declare its value set, version, normalization,
    and unknown-value failure behavior. An ``enum(NAME)`` field token references
    a declared enum here. If the enum name mirrors a ``main`` constant, the
    declared value set must match exactly — no implicit extension from runtime
    data.
    """
    from backend.app import main as _main
    from backend.app.services import promotion_normalization as pn

    enums = data.get("enums")
    if not isinstance(enums, dict) or not enums:
        raise RegistryError("enums must be a non-empty object (枚举值集必须显式声明)")
    sources = data.get("sources") or {}
    for name, entry in enums.items():
        if not isinstance(name, str) or not name.strip():
            raise RegistryError("枚举名称必须为非空字符串")
        if not isinstance(entry, dict):
            raise RegistryError(f"枚举 {name!r} 声明必须为对象")
        for key in ("version", "values", "source_ref", "normalization", "unknown_value_failure_behavior"):
            if key not in entry:
                raise RegistryError(f"枚举 {name!r} 缺少 {key!r} 声明")
        if not isinstance(entry["version"], str) or not entry["version"]:
            raise RegistryError(f"枚举 {name!r} version 非法")
        values = entry["values"]
        if not isinstance(values, list) or not values:
            raise RegistryError(f"枚举 {name!r} values 必须为非空数组")
        str_values = [v for v in values if isinstance(v, str) and v.strip()]
        if len(str_values) != len(values) or len(set(str_values)) != len(str_values):
            raise RegistryError(f"枚举 {name!r} values 必须为去重的非空字符串")
        if entry["source_ref"] not in sources:
            raise RegistryError(f"枚举 {name!r} source_ref {entry['source_ref']!r} 未知")
        if entry["normalization"] not in pn.SUPPORTED_ENUM_NORMALIZATIONS:
            raise RegistryError(f"枚举 {name!r} 不支持的 normalization {entry['normalization']!r}")
        if entry["unknown_value_failure_behavior"] not in pn.SUPPORTED_FAILURE_BEHAVIORS:
            raise RegistryError(
                f"枚举 {name!r} 不支持的 unknown_value_failure_behavior {entry['unknown_value_failure_behavior']!r}")
        if hasattr(_main, name):
            runtime = set(getattr(_main, name))
            declared = set(str_values)
            if runtime != declared:
                raise RegistryError(
                    f"枚举 {name!r} 声明值集与 main.{name} 不一致 "
                    f"(declared={sorted(declared)} runtime={sorted(runtime)})；请显式更新 registry 声明")


def _validate(data: dict[str, Any]) -> None:
    # Imported lazily to avoid a circular import at module load (main imports
    # services, and tests patch main after import).
    from backend.app import main as _main

    registry_id = data.get("registry_id")
    if not isinstance(registry_id, str) or not registry_id.strip():
        raise RegistryError("registry_id missing")

    version = data.get("registry_version")
    if not isinstance(version, str) or not version:
        raise RegistryError("registry_version missing")
    try:
        major = int(version.split(".", 1)[0])
    except (ValueError, IndexError):
        raise RegistryError(f"invalid registry_version: {version!r}")
    if major != SUPPORTED_REGISTRY_MAJOR:
        raise RegistryError(f"unsupported registry major version {major} (expected {SUPPORTED_REGISTRY_MAJOR})")

    sources = data.get("sources")
    if not isinstance(sources, dict) or not sources:
        raise RegistryError("sources must be a non-empty object")

    kinds = data.get("kinds")
    if not isinstance(kinds, dict) or not kinds:
        raise RegistryError("kinds must be a non-empty object")

    shared = data.get("shared_entity_fields")
    if not isinstance(shared, dict) or not shared:
        raise RegistryError("shared_entity_fields must be a non-empty object")

    enums: dict[str, Any] = data.get("enums") or {}
    _validate_enums(data)

    schema_cols = _schema_columns()
    entity_types = set(_main.ENTITY_TYPES)
    type_tables = set(_main.TYPES.values())
    fields_by_type = _main.FIELDS

    def _check_field(field: str, spec: dict[str, Any], table: str, table_label: str) -> None:
        from backend.app.services import promotion_normalization as pn
        for key in ("target_table", "target_column", "type", "nullable", "normalization",
                    "normalization_version", "input_type", "target_type", "failure_behavior", "source"):
            if key not in spec:
                raise RegistryError(f"field {field!r} missing {key!r}")
        token = spec["normalization"]
        if pn.is_enum_token(token):
            enum_name = pn.enum_token_name(token)
            if enum_name not in enums:
                raise RegistryError(f"field {field!r} 引用未声明的枚举 {enum_name!r}")
            expected_input, expected_target = "str", "str"
        else:
            if token not in pn.SUPPORTED_NORMALIZATIONS:
                raise RegistryError(f"field {field!r} unsupported normalization {token!r}")
            expected_input, expected_target = pn.NORMALIZATION_TYPES[token]
        if spec["input_type"] != expected_input or spec["target_type"] != expected_target:
            raise RegistryError(
                f"field {field!r} input_type/target_type ({spec['input_type']}/{spec['target_type']}) "
                f"mismatch normalization {token!r} (expected {expected_input}/{expected_target})")
        if not isinstance(spec["normalization_version"], str) or not spec["normalization_version"]:
            raise RegistryError(f"field {field!r} invalid normalization_version")
        if spec["failure_behavior"] not in pn.SUPPORTED_FAILURE_BEHAVIORS:
            raise RegistryError(f"field {field!r} unsupported failure_behavior {spec['failure_behavior']!r}")
        if spec["source"] not in sources:
            raise RegistryError(f"field {field!r} cites unknown source {spec['source']!r}")
        if spec["target_table"] not in schema_cols:
            raise RegistryError(f"field {field!r} target_table {spec['target_table']!r} not in schema.sql")
        if spec["target_column"] not in schema_cols[spec["target_table"]]:
            raise RegistryError(
                f"field {field!r} target_column {spec['target_column']!r} not in {spec['target_table']} (schema.sql)")
        if spec["target_table"] == table and table not in schema_cols:
            raise RegistryError(f"{table_label} table {table!r} not in schema.sql")

    for field, spec in shared.items():
        _check_field(field, spec, "entities", "shared entity")
        if spec["target_table"] != "entities":
            raise RegistryError(f"shared field {field!r} must target entities")

    for kind, entry in kinds.items():
        for key in ("entity_type", "entity_type_source", "dedicated_table", "dedicated_table_source",
                    "universal_tables_source", "detail_fields"):
            if key not in entry:
                raise RegistryError(f"kind {kind!r} missing {key!r}")
        et = entry["entity_type"]
        if et not in entity_types:
            raise RegistryError(f"kind {kind!r} entity_type {et!r} not in ENTITY_TYPES")
        dt = entry["dedicated_table"]
        if dt is not None:
            if dt not in type_tables:
                raise RegistryError(f"kind {kind!r} dedicated_table {dt!r} not in TYPES.values()")
            if dt not in schema_cols:
                raise RegistryError(f"kind {kind!r} dedicated_table {dt!r} not in schema.sql")
        if entry["entity_type_source"] not in sources:
            raise RegistryError(f"kind {kind!r} entity_type_source unknown")
        if entry["dedicated_table_source"] not in sources:
            raise RegistryError(f"kind {kind!r} dedicated_table_source unknown")
        # detail fields must exactly match main.FIELDS[entity_type] (no drift)
        expected_detail = set(fields_by_type.get(et, []))
        actual_detail = set(entry["detail_fields"].keys())
        if actual_detail != expected_detail:
            raise RegistryError(
                f"kind {kind!r} detail_fields drift vs main.FIELDS[{et!r}]: "
                f"extra={sorted(actual_detail - expected_detail)} missing={sorted(expected_detail - actual_detail)}")
        for field, spec in entry["detail_fields"].items():
            # detail fields target the kind's dedicated_table; inject it so the
            # generic column-existence check can run and the merged mapping is complete.
            spec = dict(spec)
            spec["target_table"] = dt
            entry["detail_fields"][field] = spec
            _check_field(field, spec, dt, "dedicated")
            if spec["target_table"] != dt:
                raise RegistryError(
                    f"kind {kind!r} field {field!r} target_table {spec['target_table']!r} != dedicated_table {dt!r}")
            if spec["target_column"] != field:
                raise RegistryError(
                    f"kind {kind!r} field {field!r} target_column {spec['target_column']!r} != field name")


def registry_version() -> str:
    return load()["registry_version"]


def registry_id() -> str:
    return load()["registry_id"]


def is_supported_kind(kind: str | None) -> bool:
    return bool(kind) and kind in load()["kinds"]


def get_kind_mapping(kind: str | None) -> dict[str, Any] | None:
    """Return the expanded mapping for a kind, or None if not registered."""
    if not is_supported_kind(kind):
        return None
    data = load()
    entry = data["kinds"][kind]
    shared = data["shared_entity_fields"]
    universal = data["universal_tables"]
    field_mapping: dict[str, dict[str, Any]] = {}
    for f, spec in shared.items():
        field_mapping[f] = dict(spec)
    for f, spec in entry["detail_fields"].items():
        merged = dict(spec)
        merged["target_table"] = entry["dedicated_table"]
        field_mapping[f] = merged
    return {
        "kind": kind,
        "entity_type": entry["entity_type"],
        "dedicated_table": entry["dedicated_table"],
        "universal_tables": list(universal),
        "field_mapping": field_mapping,
        "registry_id": data["registry_id"],
        "registry_version": data["registry_version"],
    }


def get_mapped_candidate_keys(kind: str | None) -> set[str]:
    m = get_kind_mapping(kind)
    return set(m["field_mapping"].keys()) if m else set()


def classify_candidate_fields(kind: str | None, candidate: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Return (mapped_keys, unmapped_keys) for a candidate dict against the registry."""
    mapped = get_mapped_candidate_keys(kind)
    keys = set(candidate.keys()) if isinstance(candidate, dict) else set()
    return keys & mapped, keys - mapped


def formal_tables_for_kind(kind: str | None) -> dict[str, Any]:
    """Registry-derived formal table projection (never heuristic)."""
    m = get_kind_mapping(kind)
    if not m:
        return {"universal": [], "kind_specific": [], "mapping_defined": False,
                "note": "kind 未在 mapping registry 中声明，缺少映射 → 阻塞；不输出推测性投影"}
    return {"universal": list(m["universal_tables"]),
            "kind_specific": [m["dedicated_table"]] if m["dedicated_table"] else [],
            "mapping_defined": True,
            "note": "formal 表投影严格来自 mapping registry v" + m["registry_version"]}
