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
    "json_field", "int_nonneg", "int_bool", "real_range",
})

# token -> (declared input_type, declared target_type). The loader cross-checks
# that each registry field's input_type / target_type match the catalog.
NORMALIZATION_TYPES: dict[str, tuple[str, str]] = {
    "strip": ("str", "str"),
    "str": ("str", "str"),
    "none": ("str", "str"),
    "enum(SOURCE_TYPES)": ("str", "str"),
    "enum(STATUS)": ("str", "str"),
    "json_field": ("str_or_json", "json"),
    "int_nonneg": ("int", "int"),
    "int_bool": ("int", "int"),
    "real_range": ("number", "number"),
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
