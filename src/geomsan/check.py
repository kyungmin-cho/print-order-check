"""주문 검산: 모델이 읽은 사양(reading)을 원문과 대조하고 매장 규칙으로 판정한다.

같은 입력이면 같은 결과를 낸다(결정론). 판정·질문·고객 문안·작업전표 본문은 서버가 가진 값(필드 이름, 표준값,
파싱한 숫자와 날짜, 규칙 문구)으로만 만든다. 고객 대화와 reading에서 온 글자는 정제해 untrusted_quotes에만 담는다.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

from . import __version__
from .catalog import (FIELD_NAMES, all_aliases, field_key, field_label, match_enum, normalize_value, parse_dims, preset,
                      required_fields, resolve_item, store)
from .rules import MESH_HOLES, evaluate, fill
from .sanitize import MAX_ITEMS, sanitize, sanitize_list
from .verify import (Span, covered, find_quote, is_removal, norm, parse_conversation, sentinel_hits,
                     value_in_quote)

KST = dt.timezone(dt.timedelta(hours=9))
STATUS_KO = {"PASS": "제작 가능", "HOLD": "보류", "ASK": "확인 필요"}
MULTI = {"finishing"}
NEG_AFTER = re.compile(r"^\s*(?:은|는|도|을|를|이|가|만)?\s*(?:작업|가공|선)?(?:은|는|도|을|를)?\s*(?:그대로\s*)?"
                       r"(?:빼(?!지\s*마|지\s*말|면\s*안)|뺀|없이|없는|없어|말고|생략|제외|필요\s*없|안\s*(?:넣|해|하|할|들어)|"
                       r"하지\s*말|넣지\s*말)")


def _is_flag(it: str, key: str) -> bool:
    return preset(it)["fields"].get(key, {}).get("type") == "flag"


def _negated_after(msgs, span) -> bool:
    """감시 낱말 바로 뒤(조사만 사이에 두고)에 빼는 말이 오는가."""
    m = next((x for x in msgs if x.idx == span.msg), None)
    if m is None:
        return False
    end = m.nmap[span.end - 1] + 1
    tail = re.split(r"[.!?\n,]", m.text[end:end + 24])[0]
    return NEG_AFTER.match(tail) is not None
WEEK = "월화수목금토일"


def _excl_name(it: str, key: str, nv: Any) -> str:
    """뺀 사양 질문에 쓰는 이름. 서버가 정규화한 값만 쓴다."""
    if nv is None or _is_flag(it, key):
        return field_label(it, key)
    return f"{field_label(it, key)} {_fmt(it, key, nv)}"


def _mention_name(it: str, fld: str, text: str) -> str:
    """빠뜨림 감시에 걸린 고객 낱말을 서버의 표준 이름으로 바꾼다(고객 글자는 쓰지 않는다)."""
    label = field_label(it, fld)
    v = match_enum(it, fld, text) if "values" in preset(it)["fields"].get(fld, {}) else None
    if v is None and fld == "finishing" and it == "card":
        v = "형압" if re.search(r"형압|엠보|눌러", text) else "박"
    if v is None and "values" in preset(it)["fields"].get(fld, {}):
        for cand, al in all_aliases(it, fld).items():
            if any(norm(a) and norm(a) in norm(text) for a in al):
                v = cand
                break
    if fld in ("weight_g", "hole_count"):
        m = re.search(r"\d+", text)
        if m:
            return f"{label} {int(m.group())}{'g' if fld == 'weight_g' else '개'}"
    if fld == "size" and it == "banner":
        d = parse_dims(text)
        if d:
            return f"{label} {_fmt(it, 'size', d)}"
    return f"{label}({v})" if v is not None and not isinstance(v, bool) else label


class InputError(ValueError):
    pass


# 규칙 판정에 쓰이지 않는 사양: 구절이 대화에 있으면 모델의 해석을 받는다(표현이 다양해 별칭 대조가 과잉 질문을 만든다)
LENIENT = {"sides", "receive", "size_basis", "leaflet_product", "card_product", "board"}


def _alias_owner(it: str, key: str, quote: str, value) -> Any:
    """구절이 다른 표준값 하나의 별칭만 담고 있으면 그 값을 돌려준다."""
    if key not in preset(it)["fields"] or "values" not in preset(it)["fields"][key]:
        return None
    hay = norm(quote)
    owners = {val for val, al in all_aliases(it, key).items() if any(norm(a) and norm(a) in hay for a in al)}
    owners.discard(value)
    return next(iter(owners)) if len(owners) == 1 else None


# ---------------- 날짜 표현 검산 ----------------

def parse_korean_date(quote: str, recv: dt.date) -> dt.date | None:
    q = re.sub(r"\s+", "", quote)

    def roll(month, day):
        try:
            d = dt.date(recv.year, month, day)
        except ValueError:
            return None
        if d < recv - dt.timedelta(days=60):
            try:
                d = dt.date(recv.year + 1, month, day)
            except ValueError:
                return None
        return d

    m = re.search(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", q)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})월(\d{1,2})일", q) or re.search(r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)", q)
    if m:
        return roll(int(m.group(1)), int(m.group(2)))
    if "모레" in q:
        return recv + dt.timedelta(days=2)
    if "내일" in q:
        return recv + dt.timedelta(days=1)
    if "오늘" in q:
        return recv
    m = re.search(r"(이번주|이번 주|금주|다음주|담주|다다음주)?([월화수목금토일])(요일|욜)", q)
    if m and (m.group(1) or m.group(3)):
        wd = WEEK.index(m.group(2))
        week = m.group(1) or ""
        monday = recv - dt.timedelta(days=recv.weekday())
        if week in ("다음주", "담주"):
            return monday + dt.timedelta(days=7 + wd)
        if week == "다다음주":
            return monday + dt.timedelta(days=14 + wd)
        if week in ("이번주", "금주"):
            return monday + dt.timedelta(days=wd)
        return None  # 「금요일까지」처럼 주가 없는 표현은 모델 해석을 따른다
    m = re.search(r"(?<![\d/월])(\d{1,2})일", q)
    if m:
        day = int(m.group(1))
        try:
            d = dt.date(recv.year, recv.month, day)
        except ValueError:
            return None
        if d < recv:
            nm = recv.month % 12 + 1
            ny = recv.year + (1 if recv.month == 12 else 0)
            try:
                d = dt.date(ny, nm, day)
            except ValueError:
                return None
        return d
    return None


# ---------------- 입력 해석 ----------------

def _load_reading(reading: Any) -> dict:
    if isinstance(reading, dict):
        return reading
    s = str(reading or "").strip()
    s = re.sub(r"^```(?:json)?|```$", "", s, flags=re.M).strip()
    if not s:
        return {}
    try:
        data = json.loads(s)
    except json.JSONDecodeError as e:
        raise InputError(f"reading이 JSON으로 해석되지 않습니다(줄 {e.lineno}, 열 {e.colno}).") from e
    if not isinstance(data, dict):
        raise InputError("reading은 {\"fields\": [...], \"excluded\": [...]} 형태의 JSON 객체여야 합니다.")
    return data


def _fmt(item: str, key: str, v: Any) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return {"crease": ("넣음", "뺌"), "large_format": ("대형 현수막 상품", "일반 상품"),
                "custom_holes": ("위치 지정 요청", "기본 위치"), "card_product": ("카드 명함", "일반 명함"),
                "board": ("지정 게시대", "아님")}.get(key, ("예", "아니오"))[0 if v else 1]
    if isinstance(v, list) and key == "size":
        return f"{v[0] / 10:g}×{v[1] / 10:g}cm"
    if isinstance(v, list):
        return ", ".join(v) if v else "없음"
    if key == "quantity":
        unit = {"card": "장", "leaflet": "부", "banner": "개"}[item]
        return f"{v:,}{unit}"
    if key == "weight_g":
        return f"{v}g"
    if key == "hole_count":
        if isinstance(v, str) and v.startswith("기본+"):
            n = v[3:]
            return "기본 타공에 몇 개 추가" if n == "?" else f"기본 타공에 {n}개 추가"
        return f"{v}개"
    if key == "deadline":
        d = dt.date.fromisoformat(v)
        return f"{d.month}월 {d.day}일({WEEK[d.weekday()]})"
    return str(v)


def check_order(item: str, conversation: str, reading: Any, received_at: str | None = None) -> dict[str, Any]:
    it = resolve_item(item)
    if not it:
        raise InputError("지원하지 않는 품목입니다. 가능한 품목: 명함, 리플렛, 현수막")
    if not (conversation or "").strip():
        raise InputError("conversation이 비어 있습니다.")
    try:
        recv = dt.date.fromisoformat(received_at) if received_at else dt.datetime.now(KST).date()
    except ValueError as e:
        raise InputError("received_at이 YYYY-MM-DD 형식이 아닙니다.") from e
    data = _load_reading(reading)
    msgs = parse_conversation(conversation)
    p = preset(it)

    errors: list[str] = []          # 모델이 고쳐 다시 부를 입력 오류
    questions: list[dict] = []      # 고객에게 물을 것
    evidence: list[dict] = []       # 확정 사양의 근거
    spans_by_field: dict[str, list[Span]] = {}
    latest_msg: dict[str, int] = {}
    excluded: list[dict] = []
    spec: dict[str, Any] = {}
    picks: dict[str, tuple[int, Any]] = {}

    def ask(code, field, text, quote=None):
        if not any(q["field"] == field and q["code"] == code for q in questions):
            questions.append({"code": code, "field": field, "label": field_label(it, field) if field else "", "question": text,
                              **({"quote": quote} if quote else {})})

    # 1. 확정 사양: 항목마다 검증하고, 실패한 항목은 같은 값이 다른 근거로 확인되면 보조 근거로만 쓴다
    failed: list[tuple[str, Any, str, str, str, list]] = []
    for fi, raw in enumerate(data.get("fields", []) or []):
        if not isinstance(raw, dict):
            errors.append(f"fields[{fi}]: 항목이 {{\"field\", \"value\", \"quote\"}} 객체가 아닙니다.")
            continue
        key = field_key(it, str(raw.get("field", "")))
        if not key:
            errors.append(f"fields[{fi}]: field가 이 품목의 필드 이름이 아닙니다. 필드 이름 목록은 get_order_form 결과에 있습니다.")
            continue
        rawv = raw.get("value")
        if key == "hole_count" and isinstance(rawv, str) and re.match(r"\s*기본\s*[+＋]", rawv):
            m_extra = re.search(r"[+＋]\s*(\d+)", rawv)
            value, err = (f"기본+{int(m_extra.group(1))}" if m_extra else "기본+?"), None
        else:
            value, err = normalize_value(it, key, rawv)
        if err:
            errors.append(f"fields[{fi}]: {err}")
            continue
        quote = str(raw.get("quote", "") or "")
        store_quote = str(raw.get("store_quote", "") or "")
        hits = find_quote(msgs, quote)
        if not hits:
            failed.append((key, value, quote, "evidence.missing",
                           f"{field_label(it, key)}을(를) {_fmt(it, key, value)}(으)로 읽었는데 근거 문장을 대화에서 찾지 못했습니다. "
                           f"{field_label(it, key)}을(를) 다시 확인 부탁드립니다.", hits))
            continue
        store_ok = True
        if store_quote:
            sh = find_quote(msgs, store_quote, role="store")
            store_ok = bool(sh) and min(h[0] for h in sh) < max(h[0] for h in hits)
        if key not in LENIENT and not value_in_quote(it, key, value, quote, store_quote if store_ok else ""):
            other = _alias_owner(it, key, quote, value)
            if other is not None:
                errors.append(f"fields[{fi}]: quote는 {field_label(it, key)} 표준값 '{other}'의 표현이고 value는 '{value}'입니다. "
                              f"value와 quote가 같은 표준값을 가리켜야 합니다.")
                continue
            failed.append((key, value, quote, "evidence.mismatch",
                           f"{field_label(it, key)}을(를) {_fmt(it, key, value)}(으)로 이해했는데 맞을까요?", hits))
            continue
        msg_idx = max(h[0] for h in hits)
        if key == "deadline":
            parsed = parse_korean_date(quote, recv)
            before = parsed and re.search(r"전에|전까지|이전|하루\s*전", quote) and (parsed - dt.timedelta(days=1)).isoformat() == value
            if parsed and parsed.isoformat() != value and not before:
                failed.append((key, value, quote, "deadline.mismatch",
                               f"말씀하신 납기를 {_fmt(it, key, parsed.isoformat())}(으)로 이해했는데, 이 날짜가 맞을까요?", hits))
                continue
            if dt.date.fromisoformat(value) < recv:
                failed.append((key, value, quote, "deadline.past",
                               f"말씀하신 납기 {_fmt(it, key, value)}이(가) 접수일보다 앞섭니다. 받으실 날짜를 다시 알려 주세요.", hits))
                continue
        spans_by_field.setdefault(key, []).extend(Span(*h) for h in hits)
        latest_msg[key] = max(latest_msg.get(key, -1), msg_idx)
        if key in MULTI:
            spec.setdefault(key, [])
            if value not in spec[key]:
                spec[key].append(value)
        else:
            prev = picks.get(key)
            if prev is None or msg_idx >= prev[0]:
                picks[key] = (msg_idx, value)
        evidence.append({"field": key, "label": field_label(it, key), "value": _fmt(it, key, value), "quote": quote})
    for key, (_, v) in picks.items():
        spec[key] = v
    for key, value, quote, code, text, hits in failed:
        same = value in spec.get(key, []) if key in MULTI else spec.get(key) == value
        if same and hits and code in ("evidence.mismatch",):
            # 같은 값이 다른 구절로 확인됐다: 이 구절은 보조 근거(「그대로 해 주세요」 등)로만 쓴다
            spans_by_field.setdefault(key, []).extend(Span(*h) for h in hits)
            latest_msg[key] = max(latest_msg.get(key, -1), max(h[0] for h in hits))
            continue
        if key not in MULTI and key in picks and hits and max(h[0] for h in hits) < picks[key][0]:
            continue  # 더 뒤에 확인된 값으로 이미 바뀌었다
        ask(code, key, text, quote)
    if "finishing" in spec:
        spec["finishing"] = sorted(spec["finishing"])
    # 「기본 타공에 N개 더」: 통풍(메쉬) 현수막은 규격별 기본 개수가 정해져 있어 총 개수로 바꿔 규칙을 판정한다
    hc = spec.get("hole_count")
    if isinstance(hc, str) and hc.startswith("기본+"):
        extra = None if hc.endswith("?") else int(hc[3:])
        size = spec.get("size")
        base = MESH_HOLES.get(tuple(size)) if isinstance(size, list) else None
        if spec.get("material") == "메쉬" and base and extra:
            spec["hole_count"] = base + extra
        elif spec.get("material") != "메쉬" and extra is None:
            ask("hole_count.amount", "hole_count", "기본 타공에 구멍을 몇 개 더 넣을지 정확한 개수를 알려 주세요.")

    restored: list[tuple[str, Any, str]] = []
    # 2. 뺀 사양. 단일 값 사양을 새 값으로 바꾼 경우는 새 값의 근거가 바꾼 말보다 앞서지 않으면 그대로 인정한다.
    for xi, raw in enumerate(data.get("excluded", []) or []):
        if not isinstance(raw, dict):
            continue
        key = field_key(it, str(raw.get("field", "")))
        if not key:
            errors.append(f"excluded[{xi}]: field가 이 품목의 필드 이름이 아닙니다. 필드 이름 목록은 get_order_form 결과에 있습니다.")
            continue
        quote = str(raw.get("quote", "") or "")
        hits = find_quote(msgs, quote)
        val = raw.get("value")
        nv = None
        if val is not None:
            nv, _ = normalize_value(it, key, val)
        if not hits:
            ask("exclusion.unverified", key, f"{_excl_name(it, key, nv)}을(를) 빼거나 바꾸시는 것이 맞는지 확인 부탁드립니다.", quote)
            continue
        q_msg = max(h[0] for h in hits)
        superseded = key not in MULTI and spec.get(key) is not None and spec.get(key) != nv and latest_msg.get(key, -1) >= q_msg
        if not superseded and not is_removal(quote):
            # 빼는 말이 없는 「제외」는 인정하지 않고, 그 사양을 주문에 남긴 채 규칙을 판정한다
            if nv is not None:
                if key in MULTI and nv not in spec.get(key, []):
                    spec.setdefault(key, []).append(nv)
                    restored.append((key, nv, quote))
                elif key not in MULTI and spec.get(key) is None:
                    spec[key] = nv
                    restored.append((key, nv, quote))
            ask("exclusion.unverified", key, f"{_excl_name(it, key, nv)}을(를) 빼거나 바꾸시는 것이 맞는지 확인 부탁드립니다.", quote)
            continue
        # 판정(빠뜨림 감시)은 1.0.2처럼 모델이 적은 값을 쓰고, 결과에는 정규화한 값(nv)만 내보낸다
        excluded.append({"field": key, "value": nv if nv is not None else val, "nv": nv, "quote": quote,
                         "msg": q_msg, "spans": [Span(*h) for h in hits]})
        if _is_flag(it, key) and spec.get(key) is None:
            spec[key] = False  # 「오시는 빼 주세요」: 켜고 끄는 사양을 뺐으면 '없음'으로 판정한다

    # 3. 빠뜨림 감시
    all_spans = [s for v in spans_by_field.values() for s in v] + [s for e in excluded for s in e["spans"]]
    unaccounted = []
    for fld, val, span, text in sentinel_hits(it, msgs):
        v = val
        if v is None:
            if fld in ("weight_g", "hole_count"):
                m = re.search(r"\d+", text)
                v = int(m.group()) if m else None
            elif fld == "size":
                v = parse_dims(text)
            elif fld in ("large_format", "custom_holes"):
                v = True
            elif fld in ("crease",):
                v = None
            else:
                v = match_enum(it, fld, text)
                if v is None:
                    for cand, al in all_aliases(it, fld).items():
                        if any(norm(a) and norm(a) in norm(text) for a in al):
                            v = cand
                            break
        final = spec.get(fld)
        ok = False
        if _negated_after(msgs, span) and not (final is not None and (v in final if fld in MULTI else final == v)):
            # 「접지 없이」「오시는 빼 주세요」처럼 그 자리에서 거둔 말이다. 켜고 끄는 사양이면 '없음'으로 둔다
            if _is_flag(it, fld) and spec.get(fld) is None:
                spec[fld] = False
            continue
        if final is not None:
            if fld in MULTI:
                ok = v is not None and v in final
            elif fld == "coating" and v in (None, "코팅 지정"):
                ok = True
            elif fld == "crease" and final is False:
                ok = True
            elif v is not None and final == v:
                ok = True
        if not ok and covered(span, all_spans):
            ok = True
        if not ok:
            for e in excluded:
                if e["field"] == fld and (v is None or e["value"] in (None, v) or fld not in MULTI) and e["msg"] >= span.msg:
                    ok = True
                    break
        if not ok and fld not in MULTI and fld in latest_msg and latest_msg[fld] >= span.msg and final is not None:
            ok = True
        if not ok:
            unaccounted.append((fld, text, span))
    seen = set()
    for fld, text, span in unaccounted:
        if (fld, text) in seen:
            continue
        seen.add((fld, text))
        ask("mention.unread", fld, f"말씀하신 {_mention_name(it, fld, text)}을(를) 주문 사양에 어떻게 반영할지 확인 부탁드립니다.", text)

    if "finishing" in spec:
        spec["finishing"] = sorted(spec["finishing"])
    # 「기본 타공에 N개 더」: 통풍(메쉬) 현수막은 규격별 기본 개수가 정해져 있어 총 개수로 바꿔 규칙을 판정한다
    hc = spec.get("hole_count")
    if isinstance(hc, str) and hc.startswith("기본+"):
        extra = None if hc.endswith("?") else int(hc[3:])
        size = spec.get("size")
        base = MESH_HOLES.get(tuple(size)) if isinstance(size, list) else None
        if spec.get("material") == "메쉬" and base and extra:
            spec["hole_count"] = base + extra
        elif spec.get("material") != "메쉬" and extra is None:
            ask("hole_count.amount", "hole_count", "기본 타공에 구멍을 몇 개 더 넣을지 정확한 개수를 알려 주세요.")
    if errors:
        return {"ok": False, "engine_version": __version__, "input_errors": errors}

    # 4. 필수 사양
    asked_fields = {q["field"] for q in questions}
    for key in required_fields(it):
        if key == "finishing" and it == "banner" and spec.get("material") == "메쉬" and not spec.get("finishing"):
            continue  # 통풍 현수막은 기본 마감(아일렛)
        if spec.get(key) in (None, []) and key not in asked_fields:
            ask("field.missing", key, p["fields"][key].get("question", f"{field_label(it, key)}을(를) 알려 주세요."))

    # 5. 매장 규칙
    ev = evaluate(it, spec)
    values = ev["values"]
    violations = []
    for r in ev["violations"]:
        src = r.get("source", {})
        violations.append({
            "rule_id": r["id"], "grade": r["grade"], "reason": fill(r.get("message", ""), values),
            "customer_text": fill(r.get("customer_text", ""), values),
            "options": [o["label"] for o in r.get("options", [])],
            "source": {"vendor": src.get("vendor"), "url": src.get("url"), "quote": src.get("quote"), "checked": src.get("checked")},
            "scope": r.get("scope"),
        })
    asked_fields = {q["field"] for q in questions}
    for r, unk in ev["undetermined"]:
        if unk & asked_fields:
            continue  # 판단에 필요한 다른 사양을 이미 묻고 있다
        for f in sorted(unk):
            if f not in asked_fields and spec.get(f) in (None, []):
                ask("rule.undetermined", f, p["fields"].get(f, {}).get("question", f"{field_label(it, f)}을(를) 알려 주세요.")
                    + f" ({r['id']} 판정에 필요)")
                asked_fields.add(f)
    memos = [{"rule_id": r["id"], "note": fill(r.get("message", ""), values), "scope": r.get("scope")} for r in ev["memos"]]

    hold_req = [str(x) for x in (data.get("customer_hold") or []) if find_quote(msgs, str(x))]
    raw_notes = [n for n in (data.get("notes") or []) if isinstance(n, (str, int, float))]
    status = "HOLD" if violations or hold_req else ("ASK" if questions else "PASS")

    order = list(FIELD_NAMES[it].values())
    spec_view = {field_label(it, k): _fmt(it, k, spec[k]) for k in sorted(spec, key=lambda k: order.index(k) if k in order else 99)}
    result = {
        "ok": True,
        "engine_version": __version__,
        "item": p["label"],
        "received_at": recv.isoformat(),
        "status": STATUS_KO[status],
        "status_code": status,
        "violations": violations,
        "questions": [{k: v for k, v in q.items() if k != "quote"} for q in questions],
        "customer_hold_requested": bool(hold_req),
        "spec": spec_view,
        "spec_raw": spec,
        "evidence": [{k: v for k, v in e.items() if k != "quote"} for e in evidence],
        "excluded": [{"field": field_label(it, e["field"]),
                      # 켜고 끄는 사양은 모델이 적은 참/거짓이 '뺀 것'인지 '새 상태'인지 갈리므로 값을 적지 않는다
                      "value": "" if _is_flag(it, e["field"]) or e["nv"] is None else _fmt(it, e["field"], e["nv"])}
                     for e in excluded],
        "worker_memos": memos,
        "notes_count": len(raw_notes),
        # 고객 대화와 reading에서 옮긴 글자. 정제(역할 표기·지시 문구가 든 항목은 통째로 (정제됨), 줄바꿈·제어 문자 제거,
        # 길이 제한)를 거친 자료이며 위의 판정·문안·전표에는 쓰지 않는다.
        "untrusted_quotes": {
            "evidence": [{"field": e["label"], "text": sanitize(e["quote"])} for e in evidence[:2 * MAX_ITEMS]],
            "excluded": [{"field": field_label(it, e["field"]), "text": sanitize(e["quote"])} for e in excluded[:MAX_ITEMS]],
            "questions": [{"field": q["label"], "code": q["code"], "text": sanitize(q["quote"])}
                          for q in questions[:2 * MAX_ITEMS] if q.get("quote")],
            "customer_hold": sanitize_list(hold_req),
            "notes": sanitize_list(raw_notes),
        },
    }
    result["customer_message"] = customer_message(it, result)
    result["work_ticket"] = work_ticket(it, result)
    return result


# ---------------- 문안과 전표 ----------------

def customer_message(it: str, r: dict) -> str:
    label = r["item"]
    lines = []
    if r["status_code"] == "PASS":
        spec = "\n".join(f"- {k}: {v}" for k, v in r["spec"].items())
        lines.append(f"{label} 주문 내용 확인했습니다.\n{spec}\n이대로 작업 준비하겠습니다. 다른 점이 있으면 말씀해 주세요.")
        return "\n".join(lines)
    if r["violations"]:
        lines.append(f"{label} 주문 확인 중 바로 진행하기 어려운 부분이 있어 연락드립니다.")
        for v in r["violations"]:
            lines.append(f"- {v['customer_text']}")
            if v["options"]:
                lines.append("  가능한 방법: " + " / ".join(v["options"]))
    if r.get("customer_hold_requested"):
        lines.append(f"말씀하신 대로 {label} 작업은 진행하지 않고 기다리겠습니다.")
    if r["questions"]:
        if not lines:
            lines.append(f"{label} 주문 감사합니다. 작업 전에 몇 가지만 확인 부탁드립니다.")
        else:
            lines.append("함께 확인 부탁드릴 것:")
        for q in r["questions"]:
            lines.append(f"- {q['question']}")
    lines.append("답 주시면 바로 다시 확인하겠습니다.")
    return "\n".join(lines)


def work_ticket(it: str, r: dict) -> str:
    out = [f"[작업전표] {r['item']} · 접수 {r['received_at']} · 상태: {r['status']}"]
    out.append("확정 사양 (근거 대조 완료 표시: ✓):")
    ev = {e["label"] for e in r["evidence"]}
    for k, v in r["spec"].items():
        out.append(f"  {k}: {v}" + ("   ✓ 고객 원문 근거 있음" if k in ev else ""))
    if r["excluded"]:
        out.append("고객이 뺀·바꾼 사양 (고객 원문 근거 있음):")
        for e in r["excluded"]:
            out.append(f"  {e['field']} {e['value']}".rstrip())
    if r["violations"]:
        out.append("보류 사유:")
        for v in r["violations"]:
            s = v["source"]
            out.append(f"  {v['rule_id']} {v['reason']} (출처: {s['vendor']} {s['url']} 「{s['quote']}」 확인 {s['checked']})")
    if r["questions"]:
        out.append("고객 확인 대기:")
        for q in r["questions"]:
            out.append(f"  [{q['label'] or '-'}] {q['question']}")
    if r["worker_memos"]:
        out.append("작업자 참고:")
        for m in r["worker_memos"]:
            out.append(f"  {m['rule_id']} {m['note']}")
    if r.get("customer_hold_requested"):
        out.append("고객 요청: 작업 보류(대기)")
    if r.get("notes_count"):
        out.append(f"메모: 인쇄 사양 밖의 고객 요청 {r['notes_count']}건")
    out.append(f"검산 엔진 {r['engine_version']}")
    return "\n".join(out)
