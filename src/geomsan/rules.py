"""매장 규칙 판정(3값). 결정론 순수 함수.

규칙의 when 조건이 참이면 위반(forbid), range 규칙은 when이 참이고 then이 거짓이면 위반이다.
조건에 쓰인 판단 필드(필수 필드와 평량)가 비어 있으면 그 조건은 「모름」이고, 다른 조건이 모두 참이면
위반 여부를 정할 수 없으므로 그 필드를 묻는다. 가공·코팅·접지처럼 고르는 사양이 비어 있으면 「요청 없음」으로 본다.
"""
from __future__ import annotations

from typing import Any

from .catalog import decisive_fields, preset, store

TRUE, FALSE, UNKNOWN = "T", "F", "U"

MESH_HOLES = {(5000, 900): 14, (4000, 700): 12, (1200, 1200): 8, (900, 900): 4, (600, 1800): 8}


def derived(item: str, spec: dict[str, Any]) -> dict[str, Any]:
    v = dict(spec)
    if item == "banner" and isinstance(spec.get("size"), list):
        w, h = spec["size"]
        v["size_w"], v["size_h"], v["size_short"] = w, h, min(w, h)
        expected = MESH_HOLES.get((w, h))
        if expected is not None:
            v["hole_count_expected"] = expected
        if spec.get("material") == "메쉬" and spec.get("hole_count") is not None and expected is not None:
            v["hole_count_matches"] = spec["hole_count"] == expected
        else:
            v["hole_count_matches"] = True
    if item == "banner" and spec.get("size") is None:
        for k in ("size_w", "size_h", "size_short"):
            v[k] = None
    return v


_SIZE_DERIVED = {"size_w", "size_h", "size_short", "hole_count_matches"}


def _op(op: str, actual: Any, expected: Any, missing: bool) -> str:
    if op == "present":
        return TRUE if (not missing) == bool(expected) else FALSE
    if op == "absent":
        return TRUE if missing == bool(expected) else FALSE
    if op == "lacks":
        if missing:
            return TRUE
        vals = actual if isinstance(actual, list) else [actual]
        exp = expected if isinstance(expected, list) else [expected]
        return TRUE if not any(x in vals for x in exp) else FALSE
    if missing:
        return UNKNOWN
    vals = actual if isinstance(actual, list) else [actual]
    if op == "eq":
        return TRUE if actual == expected else FALSE
    if op == "ne":
        return TRUE if actual != expected else FALSE
    if op == "in":
        return TRUE if actual in expected else FALSE
    if op == "not_in":
        return TRUE if actual not in expected else FALSE
    if op == "has":
        exp = expected if isinstance(expected, list) else [expected]
        return TRUE if any(x in vals for x in exp) else FALSE
    if op == "has_other":
        return TRUE if any(x not in expected for x in vals) else FALSE
    if op in ("gte", "lte", "gt", "lt"):
        if not isinstance(actual, (int, float)) or isinstance(actual, bool):
            return UNKNOWN
        return TRUE if {"gte": actual >= expected, "lte": actual <= expected, "gt": actual > expected,
                        "lt": actual < expected}[op] else FALSE
    raise ValueError(op)


def eval_cond(item: str, cond: dict, values: dict) -> tuple[str, set[str]]:
    """(결과, 모름의 원인 필드)."""
    decisive = decisive_fields(item)
    result, unknown_fields = TRUE, set()
    for field, ops in cond.items():
        actual = values.get(field)
        base = "size" if field in _SIZE_DERIVED else field
        empty = actual is None or actual == []
        if empty and base not in decisive and field not in _SIZE_DERIVED:
            # 고르는 사양: 비어 있으면 요청 없음
            missing_as_absent = True
        else:
            missing_as_absent = False
        for op, exp in ops.items():
            if empty and missing_as_absent and op not in ("present", "absent", "lacks"):
                r = FALSE
            else:
                r = _op(op, actual, exp, empty)
            if r == FALSE:
                return FALSE, set()
            if r == UNKNOWN:
                result = UNKNOWN
                unknown_fields.add(base)
    return result, unknown_fields


def evaluate(item: str, spec: dict[str, Any]) -> dict[str, Any]:
    values = derived(item, spec)
    rules = {r["id"]: r for r in preset(item)["rules"]}
    active = store()["active_rules"][item]
    violations, undetermined, memos = [], [], []
    for rid in active:
        r = rules[rid]
        res, unk = eval_cond(item, r["when"], values)
        if r["type"] == "range" and res != FALSE:
            then_res, then_unk = eval_cond(item, r["then"], values)
            if then_res == TRUE:
                continue
            if then_res == UNKNOWN or res == UNKNOWN:
                undetermined.append((r, unk | then_unk))
                continue
            violations.append(r)
            continue
        if res == TRUE:
            violations.append(r)
        elif res == UNKNOWN:
            undetermined.append((r, unk))
    for rid in store().get("memo_rules", {}).get(item, []):
        r = rules.get(rid)
        if not r:
            continue
        res, _ = eval_cond(item, r["when"], values)
        if res == TRUE:
            memos.append(r)
    return {"values": values, "violations": violations, "undetermined": undetermined, "memos": memos}


def fill(text: str, values: dict) -> str:
    try:
        return text.format(**{k: v for k, v in values.items() if v is not None})
    except (KeyError, ValueError, IndexError):
        return text
