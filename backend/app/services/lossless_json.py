"""Strict JSON decoding for import payloads.

The standard decoder accepts duplicate keys and rounds IEEE-754 edge cases.
Import paths use this helper so such data is rejected before it can be stored.
"""
import json
import math
from decimal import Decimal
from typing import Any


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def _float(token: str) -> float:
    exact = Decimal(token)
    value = float(exact)
    if not math.isfinite(value):
        raise ValueError(f"non-finite JSON number: {token}")
    if exact != 0 and value == 0:
        raise ValueError(f"JSON number underflows without lossless representation: {token}")
    # Decimal(str(value)) catches rounded decimal literals while allowing the
    # ordinary short literals used by existing payloads.
    if Decimal(str(value)) != exact and abs(exact) >= Decimal("1e15"):
        raise ValueError(f"JSON number loses precision: {token}")
    return value


def loads(text: str) -> Any:
    return json.loads(
        text,
        object_pairs_hook=_pairs,
        parse_float=_float,
        parse_constant=lambda token: (_ for _ in ()).throw(
            ValueError(f"non-finite JSON value: {token}")
        ),
    )
