"""Declared field normalization for staging→formal promotion (Q-6).

The mapping registry (``promotion_mapping_registry.json``) is the ONLY authority
for how a candidate field is normalized. This module implements the catalog of
supported normalization functions (mirroring ``backend/app/main.py`` apply()
rules) and a ``normalize_candidate`` helper that applies ONLY the
registry-declared normalizations — never implicit conversion or runtime guesses.

A field without a registry declaration is never normalized here; it is reported
as ``unmapped_field`` by the caller (see ``promotion_mapping``). A field whose
declared normalization fails raises ``NormalizationError`` / collects an entry
in ``errors`` with ``failure_behavior == "block"`` (the only supported behavior).
"""
from __future__ import annotations

import json
from typing import Any

# Tokens accepted in registry field declarations. Must stay in sync with the
# catalog table in docs/review/HMS-PARALLEL-006/映射注册表-Q6Q7-合同.md §3.
SUPPORTED_NORMALIZATIONS = frozenset({
    "strip", "str", "none",
    "enum(SOURCE_TYPES)", "enum(STATUS)",
    "enum(EVIDENCE_TYPES)", "enum(RELATION_DIRECTIONS)",
    "json_field", "int_nonneg", "int_bool", "real_range", "real_unit_range",
    "str_nonempty",
})

# token -> (declared input_type, declared target_type). The loader cross-checks
# that each registry field's input_type / target_type match the catalog.
NORMALIZATION_TYPES: dict[str, tuple[str, str]] = {
    "strip": ("str", "str"),
    "str": ("str", "str"),
    "none": ("str", "str"),
    "enum(SOURCE_TYPES)": ("str", "str"),
    "enum(STATUS)": ("str", "str"),
    "enum(EVIDENCE_TYPES)": ("str", "str"),
    "enum(RELATION_DIRECTIONS)": ("str", "str"),
    "json_field": ("str_or_json", "json"),
    "int_nonneg": ("int", "int"),
    "int_bool": ("int", "int"),
    "real_range": ("number", "number"),
    "real_unit_range": ("number", "number"),
    "str_nonempty": ("str", "str"),
}

SUPPORTED_FAILURE_BEHAVIORS = frozenset({"block"})

# Enum normalization strategies declared in registry.enums[*].normalization.
SUPPORTED_ENUM_NORMALIZATIONS = frozenset({"exact"})

# Prefix/suffix of the enum(...) normalization token; the inner name must be
# declared in registry.enums (no implicit extension from runtime constants).
ENUM_TOKEN_PREFIX = "enum("
ENUM_TOKEN_SUFFIX = ")"


def is_enum_token(token: str) -> bool:
    return isinstance(token, str) and token.startswith(ENUM_TOKEN_PREFIX) and token.endswith(ENUM_TOKEN_SUFFIX)


def enum_token_name(token: str) -> str:
    return token[len(ENUM_TOKEN_PREFIX):-len(ENUM_TOKEN_SUFFIX)]


class NormalizationError(ValueError):
    """Raised when a declared normalization cannot be applied to a value."""


def _enum_set(name: str) -> set[str]:
    """Resolve an enum's allowed value set from the registry declaration.

    Values are the registry-declared set (``registry.enums[name].values``),
    never inferred from runtime data. An undeclared enum name raises
    ``NormalizationError`` (the loader also rejects it at registry-load time).
    """
    from backend.app.services import promotion_mapping as pm  # lazy: avoid circular import
    try:
        reg = pm.load()
    except pm.RegistryError as exc:
        raise NormalizationError(f"mapping registry 不可用，无法解析枚举 {name!r}：{exc}") from exc
    enums = reg.get("enums") or {}
    entry = enums.get(name)
    if not isinstance(entry, dict):
        raise NormalizationError(f"未声明枚举：{name}")
    if entry.get("normalization") not in SUPPORTED_ENUM_NORMALIZATIONS:
        raise NormalizationError(f"枚举 {name} 声明了不支持的 normalization：{entry.get('normalization')!r}")
    values = entry.get("values")
    if not isinstance(values, list) or not values:
        raise NormalizationError(f"枚举 {name} 未声明有效值集")
    return set(values)


def normalize_value(token: str, value: Any) -> Any:
    """Apply one declared normalization. Raises NormalizationError on failure.

    Behavior mirrors ``main.apply()`` (backend/app/main.py:143-167).
    """
    if token in ("strip",):
        if not isinstance(value, str):
            raise NormalizationError(f"{token} 需要 str 输入")
        return value.strip()
    if token in ("str", "none"):
        if not isinstance(value, str):
            raise NormalizationError(f"{token} 需要 str 输入")
        return value
    if token.startswith("enum(") and token.endswith(")"):
        name = token[5:-1]
        allowed = _enum_set(name)
        if not isinstance(value, str) or value not in allowed:
            raise NormalizationError(f"值不在枚举 {name} 中：{value!r}")
        return value
    if token == "json_field":
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError as exc:
                raise NormalizationError("JSON 格式错误") from exc
        if not isinstance(value, (list, dict)):
            raise NormalizationError("JSON 必须是对象或数组")
        try:
            return json.dumps(value, ensure_ascii=False, allow_nan=False)
        except ValueError as exc:
            raise NormalizationError("JSON 不允许 NaN 或 Infinity") from exc
    if token == "int_nonneg":
        if type(value) is not int or value < 0:
            raise NormalizationError("需要非负整数")
        return value
    if token == "int_bool":
        if type(value) is not int or value not in (0, 1):
            raise NormalizationError("需要 0/1 整数")
        return value
    if token == "real_range":
        if isinstance(value, bool) or type(value) not in (int, float):
            raise NormalizationError("需要数值")
        if not (0 <= value <= 1e100):
            raise NormalizationError("数值超出 [0, 1e100]")
        return value
    if token == "real_unit_range":
        if isinstance(value, bool) or type(value) not in (int, float):
            raise NormalizationError("需要数值")
        if not (0 <= value <= 1):
            raise NormalizationError("数值超出 [0, 1]")
        return value
    if token == "str_nonempty":
        if not isinstance(value, str):
            raise NormalizationError("需要 str 输入")
        stripped = value.strip()
        if not stripped:
            raise NormalizationError("不能为空字符串")
        return stripped
    raise NormalizationError(f"不支持的 normalization：{token!r}")


def normalize_candidate(kind: str | None, candidate: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Normalize only the registry-declared fields of a candidate.

    Returns ``(normalized, errors)`` where:
      - ``normalized`` maps declared field → normalized value (or None when the
        field is nullable and the candidate value is None).
      - ``errors`` lists ``{"field", "code": "normalization_failed", "message"}``
        for any declared field whose normalization failed (or a non-nullable
        field that is None).

    Unmapped keys (no registry declaration) are intentionally excluded — they
    are classified as ``unmapped_field`` by the caller, never implicitly
    normalized. ``candidate`` is never mutated.
    """
    from backend.app.services import promotion_mapping as pm  # lazy

    errors: list[dict[str, Any]] = []
    normalized: dict[str, Any] = {}
    if not isinstance(candidate, dict):
        return normalized, errors
    mapping = pm.get_kind_mapping(kind)
    if not mapping:
        return normalized, errors
    field_mapping = mapping["field_mapping"]
    for key, value in candidate.items():
        spec = field_mapping.get(key)
        if spec is None:
            continue  # unmapped: handled by caller as unmapped_field
        if value is None:
            if spec.get("nullable"):
                normalized[key] = None
            else:
                errors.append({"field": key, "code": "normalization_failed",
                               "message": f"{key} 不可为空"})
            continue
        try:
            normalized[key] = normalize_value(spec["normalization"], value)
        except NormalizationError as exc:
            errors.append({"field": key, "code": "normalization_failed",
                           "message": f"{key}: {exc}"})
    return normalized, errors


def _struct_error(structure: str, index: int | None, field: str | None, message: str) -> dict[str, Any]:
    return {"structure": structure, "index": index, "field": field,
            "code": "structure_invalid", "message": message}


def normalize_structures(kind: str | None, candidate: Any, *,
                         target_id: str | None = None,
                         resolve_refs=None) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Validate + normalize the registry-declared list structures (U-01 v1).

    Validates ``aliases`` / ``sources`` / ``provenance`` / ``relations`` declared
    in ``registry.structure_fields`` against ``main.Entry`` / ``apply()`` and the
    locked Schema 9 relation subtables. Returns ``(rows_by_structure, errors)``:

      - ``rows_by_structure`` maps structure name -> list of row dicts ready to
        INSERT (the ``entity_ref_column`` value is NOT injected; the caller
        injects the resolved target id). Only fully-valid rows are included.
      - ``errors`` lists ``{"structure", "index", "field", "code":
        "structure_invalid", "message"}`` for any violation. On any error the
        caller must block the candidate (no partial write).

    ``resolve_refs(table, ids) -> set[str]`` (optional) resolves FK existence
    against the target library read-only; when None, FK existence checks are
    degraded (format-only) and reported as unverified, per the v1 spec §6/§10.
    ``target_id`` (optional) enables the relations self-reference rejection.
    """
    from backend.app.services import promotion_mapping as pm  # lazy

    rows_out: dict[str, list[dict[str, Any]]] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(candidate, dict):
        return rows_out, errors
    try:
        reg = pm.load()
    except pm.RegistryError:
        return rows_out, errors
    structures: dict[str, Any] = reg.get("structure_fields") or {}
    if not structures:
        return rows_out, errors

    for structure, spec in structures.items():
        if structure not in candidate:
            continue
        raw = candidate[structure]
        row_shape = spec.get("row_shape")
        if not isinstance(raw, list):
            errors.append(_struct_error(structure, None, None, f"{structure} 必须为列表"))
            continue
        fields: dict[str, Any] = spec["fields"]
        rows: list[dict[str, Any]] = []
        fk_checks: list[tuple[str, str, int, Any]] = []  # (table, field, index, value)

        for i, elem in enumerate(raw):
            if row_shape == "scalar_list":
                scalar_field = spec.get("scalar_field")
                if not isinstance(elem, str):
                    errors.append(_struct_error(structure, i, scalar_field, f"{structure}[{i}] 必须为字符串"))
                    continue
                try:
                    value = normalize_value(fields[scalar_field]["normalization"], elem)
                except NormalizationError as exc:
                    errors.append(_struct_error(structure, i, scalar_field, f"{structure}[{i}]: {exc}"))
                    continue
                if spec.get("filter_blank") and not value:
                    continue
                rows.append({scalar_field: value})
                continue

            # object_list
            if not isinstance(elem, dict):
                errors.append(_struct_error(structure, i, None, f"{structure}[{i}] 必须为对象"))
                continue
            extra = set(elem.keys()) - set(fields.keys())
            if extra:
                errors.append(_struct_error(structure, i, None,
                                            f"{structure}[{i}] 含未声明字段: {sorted(extra)}"))
                continue
            row: dict[str, Any] = {}
            row_invalid = False
            for field, fspec in fields.items():
                present = field in elem
                value = elem.get(field)
                if value is None:
                    if fspec.get("required"):
                        errors.append(_struct_error(structure, i, field,
                                                    f"{structure}[{i}].{field} 为必填"))
                        row_invalid = True
                        continue
                    row[field] = fspec.get("default")
                    continue
                try:
                    value = normalize_value(fspec["normalization"], value)
                except NormalizationError as exc:
                    errors.append(_struct_error(structure, i, field, f"{structure}[{i}].{field}: {exc}"))
                    row_invalid = True
                    continue
                ml = fspec.get("max_length")
                if ml is not None and isinstance(value, str) and len(value) > ml:
                    errors.append(_struct_error(structure, i, field,
                                                f"{structure}[{i}].{field} 超出最大长度 {ml}"))
                    row_invalid = True
                    continue
                if fspec.get("reject_self_ref") and target_id is not None and value == target_id:
                    errors.append(_struct_error(structure, i, field,
                                                f"{structure}[{i}].{field} 不得引用目标实体自身"))
                    row_invalid = True
                    continue
                fk = fspec.get("fk_ref")
                if fk:
                    fk_checks.append((fk["table"], field, i, value))
                row[field] = value
            if not row_invalid:
                rows.append(row)

        if spec.get("dedup_preserve_order") and rows:
            key_field = spec.get("scalar_field") or next(iter(fields))
            seen: set = set()
            deduped: list[dict[str, Any]] = []
            for r in rows:
                k = r.get(key_field)
                if k not in seen:
                    seen.add(k)
                    deduped.append(r)
            rows = deduped

        ref_col = spec.get("entity_ref_column")
        for uniq in spec.get("unique") or []:
            key_cols = [c for c in uniq if c != ref_col]
            seen: set = set()
            for r in rows:
                key = tuple(r.get(c) for c in key_cols)
                if key in seen:
                    errors.append(_struct_error(structure, None, None,
                                                f"{structure} 存在重复唯一键 {uniq}: {key}"))
                    break
                seen.add(key)

        if resolve_refs is not None and fk_checks:
            by_table: dict[str, list[tuple[str, int, Any]]] = {}
            for table, field, idx, val in fk_checks:
                by_table.setdefault(table, []).append((field, idx, val))
            for table, items in by_table.items():
                ids = [v for _, _, v in items]
                existing = resolve_refs(table, ids) or set()
                for field, idx, val in items:
                    if val not in existing:
                        errors.append(_struct_error(structure, idx, field,
                                                    f"{structure}[{idx}].{field} 引用不存在: {table}.id={val!r}"))

        rows_out[structure] = rows

    return rows_out, errors
