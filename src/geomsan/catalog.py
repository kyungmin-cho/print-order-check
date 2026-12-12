"""품목 프리셋(공개 업체 가이드에서 옮긴 사양·규칙)과 값 정규화.

모델이 읽은 값을 프리셋의 표준값으로 바꾼다. 표준값이나 별칭에 없는 값은 오류로 돌려 모델이 고치게 한다.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib import resources
from typing import Any

ITEMS = ("card", "leaflet", "banner")
ITEM_NAMES = {
    "card": ["card", "명함"],
    "leaflet": ["leaflet", "리플렛", "리플릿", "전단", "전단지", "팜플렛", "팸플릿"],
    "banner": ["banner", "현수막", "플래카드", "플랜카드", "프랑카드"],
}

# 모델이 쓰는 필드 이름(한국어)과 프리셋 필드 이름
FIELD_NAMES = {
    "card": {"규격": "size", "수량": "quantity", "용지": "paper", "평량": "weight_g", "인쇄면": "sides",
             "코팅": "coating", "후가공": "finishing", "납기": "deadline", "수령": "receive", "카드명함": "card_product"},
    "leaflet": {"규격": "size", "규격기준": "size_basis", "수량": "quantity", "용지": "paper", "평량": "weight_g",
                "인쇄면": "sides", "접지": "folding", "오시": "crease", "코팅": "coating", "코팅면": "coating_side",
                "납기": "deadline", "수령": "receive", "인쇄방식": "leaflet_product"},
    "banner": {"소재": "material", "규격": "size", "수량": "quantity", "마감": "finishing", "인쇄면": "sides",
               "대형상품": "large_format", "타공수": "hole_count", "타공위치지정": "custom_holes",
               "게시대": "board", "납기": "deadline", "수령": "receive"},
}

# 규칙 판정에서 비어 있으면 「판단 불가」로 보는 필드(필수 필드 + 평량). 나머지(가공·코팅·접지 등)는 비어 있으면 「요청 없음」.
EXTRA_DECISIVE = {"weight_g"}


def _norm(s: str) -> str:
    s = s.lower().replace("×", "x").replace("*", "x").replace("＊", "x").replace("펫", "pet")
    return re.sub(r"[\s\-_·.,()\[\]~!?'\"]+", "", s)


@lru_cache(maxsize=None)
def preset(item: str) -> dict:
    return json.loads(resources.files("geomsan.data").joinpath(f"{item}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def store() -> dict:
    return json.loads(resources.files("geomsan.data").joinpath("store.json").read_text(encoding="utf-8"))


def resolve_item(name: str) -> str | None:
    n = _norm(name or "")
    for item, names in ITEM_NAMES.items():
        if any(_norm(x) == n for x in names):
            return item
    for item, names in ITEM_NAMES.items():
        if any(_norm(x) in n for x in names):
            return item
    return None


def field_key(item: str, name: str) -> str | None:
    fields = preset(item)["fields"]
    if name in fields:
        return name
    n = _norm(name)
    for ko, key in FIELD_NAMES[item].items():
        if _norm(ko) == n:
            return key
    for key, spec in fields.items():
        if _norm(spec.get("label", "")) == n:
            return key
    return None


def field_label(item: str, key: str) -> str:
    for ko, k in FIELD_NAMES[item].items():
        if k == key:
            return ko
    return preset(item)["fields"].get(key, {}).get("label", key)


def required_fields(item: str) -> list[str]:
    return [k for k, v in preset(item)["fields"].items() if v.get("required")]


def decisive_fields(item: str) -> set[str]:
    return set(required_fields(item)) | EXTRA_DECISIVE


def enum_aliases(item: str, key: str) -> dict[str, list[str]]:
    spec = preset(item)["fields"][key]
    out = {}
    for v in spec.get("values", []):
        out[v["value"]] = [v["value"]] + list(v.get("aliases", []))
    for group, vals in (spec.get("specific_values") or {}).items():
        for val in vals:
            out.setdefault(val, [val])
    return out


# 박·형압 등 프리셋 별칭을 넓힌다(고객이 실제로 쓰는 말).
EXTRA_ALIASES = {
    ("card", "finishing", "박"): ["금박", "은박", "홀로그램박", "홀로그램", "동박", "먹박", "적박", "청박", "백박", "로즈골드박",
                                 "유광박", "무광박", "박", "foil"],
    ("card", "finishing", "형압"): ["형압", "엠보", "엠보싱", "눌러찍", "눌러 찍"],
    ("card", "finishing", "귀도리"): ["귀도리", "모서리 둥글", "라운드", "모서리 라운드", "모서리 둥그"],
    ("card", "sides", "단면"): ["한쪽면", "한쪽 면", "단면", "한면", "한 면", "앞만", "앞에만", "뒷면 없이", "뒷면은 없"],
    ("card", "sides", "양면"): ["양면", "앞뒤", "앞 뒤", "앞뒷면", "뒷면도", "양쪽"],
    ("leaflet", "sides", "단면"): ["한쪽면", "한쪽 면", "단면", "한면", "한 면", "앞만", "앞에만", "뒷면 없이", "뒷면은 없"],
    ("leaflet", "sides", "양면"): ["양면", "앞뒤", "앞 뒤", "앞뒷면", "뒷면도", "양쪽"],
    ("banner", "sides", "단면"): ["한쪽면", "단면", "한면", "앞만"],
    ("banner", "sides", "양면"): ["양면", "앞뒤", "양쪽"],
    ("card", "coating", "무광코팅"): ["무광"],
    ("card", "coating", "유광코팅"): ["유광"],
    ("card", "finishing", "에폭시"): ["에폭시", "부분 UV", "부분UV", "부분 유브이"],
    ("leaflet", "folding", "2단"): ["두 단", "반 접", "반으로 접", "반접"],
    ("leaflet", "folding", "3단"): ["세 단", "3단", "삼단", "세 번 접", "편지지처럼"],
    ("leaflet", "coating", "무광코팅"): ["무광"],
    ("leaflet", "coating", "유광코팅"): ["유광"],
    ("leaflet", "coating_side", "표지 단면"): ["겉표지", "표지 한 면", "표지만", "앞표지", "바깥면", "겉면", "한 면만 코팅"],
    ("leaflet", "coating_side", "양면"): ["양면", "양쪽", "앞뒤"],
    ("leaflet", "coating_side", "안쪽면"): ["안쪽"],
    ("banner", "finishing", "아일렛"): ["아일렛", "아이렛", "쇠고리", "금속링", "고리", "구멍", "타공", "링"],
    ("banner", "finishing", "끈고리"): ["끈고리", "끈 고리"],
    ("banner", "finishing", "로프"): ["로프", "끈 마감", "줄 마감", "끈으로"],
    ("banner", "finishing", "열재단"): ["열재단", "마감 없이", "그냥 잘라", "재단만", "커팅만", "열로 잘라", "열로 자르", "열 재단", "열컷팅", "열 컷팅"],
    ("banner", "finishing", "사방줄미싱"): ["사방줄미싱", "사방 줄미싱", "사방미싱"],
    ("banner", "finishing", "강화 사방줄미싱"): ["강화 사방줄미싱", "강화사방줄미싱", "강화 사방"],
    ("banner", "material", "메쉬"): ["메쉬", "매쉬", "망사", "통풍"],
    ("banner", "material", "텐트천"): ["텐트천", "텐트", "두꺼운 천", "두꺼운 현수막"],
    ("banner", "material", "일반 현수막천"): ["일반 현수막", "일반천", "일반 천", "현수막천", "현수막 천", "보통 현수막", "보통 천", "얇은 천", "폴리"],
}


def all_aliases(item: str, key: str) -> dict[str, list[str]]:
    out = enum_aliases(item, key) if "values" in preset(item)["fields"].get(key, {}) else {}
    for (it, k, val), al in EXTRA_ALIASES.items():
        if it == item and k == key:
            out.setdefault(val, [val])
            out[val] = out[val] + al
    if key == "paper":  # 「아트 용지」「스노우용지」: 이름 끝의 '지'를 '용지'로 말하는 경우
        for val in list(out):
            if val.endswith("지") and len(val) > 2:
                base = val[:-1]
                out[val] = out[val] + [f"{base} 용지", f"{base}용지"]
    return out


def match_enum(item: str, key: str, raw: str) -> str | None:
    n = _norm(str(raw))
    table = all_aliases(item, key)
    for val, al in table.items():
        if n == _norm(val):
            return val
    for val, al in table.items():
        if any(n == _norm(a) for a in al):
            return val
    return None


_SINO = {"일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}
_SINO_UNIT = {"십": 10, "백": 100, "천": 1000}
_NATIVE_TENS = {"열": 10, "스물": 20, "스무": 20, "서른": 30, "마흔": 40, "쉰": 50}
_NATIVE_ONES = {"하나": 1, "한": 1, "둘": 2, "두": 2, "셋": 3, "세": 3, "넷": 4, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7,
                "여덟": 8, "아홉": 9}
_UNITS_AHEAD = r"(?=\s*(?:장|매|부|개|곳|군데|귀퉁이|모서리|구석|통|롤|미터|m\b|센티|센치|cm|밀리|mm|그램|g\b|단|면|번|회|짜리|씩))"


def _sino_value(tok: str) -> int | None:
    total, cur = 0, 0
    if "만" in tok:
        a, b = tok.split("만", 1)
        hi = _sino_value(a) if a else 1
        lo = _sino_value(b) if b else 0
        return None if hi is None or lo is None else hi * 10000 + lo
    for ch in tok:
        if ch in _SINO:
            cur = _SINO[ch]
        elif ch in _SINO_UNIT:
            total += (cur or 1) * _SINO_UNIT[ch]
            cur = 0
        else:
            return None
    return total + cur


def ko_numerals(text: str) -> str:
    """단위·세는 말 앞의 한글 수를 아라비아 숫자로 바꾼다. 백오십 장 → 150 장, 열네 개 → 14 개, 이 미터 → 2 미터, 반 미터 → 0.5 미터."""
    t = re.sub(r"(?<![가-힣])반\s*(?=미터|m\b)", "0.5 ", text)

    def mixed(m):
        total = 0.0
        for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(만|천|백)?", m.group(0)):
            total += float(num) * {"만": 10000, "천": 1000, "백": 100, "": 1}[unit]
        return str(int(total)) if total == int(total) else str(total)
    t = re.sub(r"\d+(?:\.\d+)?\s*(?:만|천|백)(?:\s*\d+(?:\.\d+)?\s*(?:만|천|백)?)*", mixed, t)

    def nat(m):
        if not m.group(1) and not m.group(2):
            return m.group(0)
        return str(_NATIVE_TENS.get(m.group(1) or "", 0) + _NATIVE_ONES.get(m.group(2) or "", 0))
    t = re.sub(r"(?<![가-힣\d])(열|스물|스무|서른|마흔|쉰)?(하나|한|둘|두|셋|세|넷|네|다섯|여섯|일곱|여덟|아홉)?" + _UNITS_AHEAD, nat, t)

    def sino(m):
        v = _sino_value(m.group(1))
        return str(v) if v else m.group(0)
    t = re.sub(r"(?<![가-힣\d])([일이삼사오육칠팔구십백천만]+)" + _UNITS_AHEAD, sino, t)
    return t


def numbers_in(text: str) -> set[float]:
    """문장 속 수 표현을 숫자로 모은다. 200, 2백, 이백, 1천, 천, 1,000, 백오십, 열네, 하나 같은 표현."""
    raw = text.replace(",", "")
    found: set[float] = set()
    for m in re.finditer(r"\d+(?:\.\d+)?", raw):
        found.add(float(m.group()))
    for m in re.finditer(r"\d+(?:\.\d+)?", ko_numerals(raw)):
        found.add(float(m.group()))
    for m in re.finditer(r"(?<![가-힣\d])(천|백|만)(?=\s*(?:장|매|부|개|통))", raw):
        found.add({"만": 10000.0, "천": 1000.0, "백": 100.0}[m.group(1)])
    if re.search(r"(?<![가-힣])하나", raw):
        found.add(1.0)
    return found


def parse_int(raw: Any) -> int | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    s = str(raw).replace(",", "").strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(만|천|백)?\s*(장|매|부|개|g|그램|공|개소)?", s)
    if m:
        v = float(m.group(1)) * {"만": 10000, "천": 1000, "백": 100, None: 1}[m.group(2)]
        return int(round(v))
    nums = numbers_in(s)
    if len(nums) == 1:
        return int(next(iter(nums)))
    return None


_UNIT = {"mm": 1, "cm": 10, "m": 1000, "미터": 1000, "센티": 10, "센치": 10, "밀리": 1}


def parse_dims(raw: Any) -> list[int] | None:
    """'500x90cm', '5m x 0.9m', '가로 5m 세로 90cm', '3미터 50센티에 70센티', '이 미터에 육십 센티', [5000, 900] → [가로mm, 세로mm]."""
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        return [int(raw[0]), int(raw[1])]
    s = ko_numerals(str(raw)).lower().replace("×", "x").replace("*", "x").replace(",", "")
    dims: list[tuple[float, str | None]] = []
    pat = re.compile(r"(\d+(?:\.\d+)?)\s*(mm|cm|m|미터|센티|센치|밀리)?(?:\s*(\d+(?:\.\d+)?)\s*(cm|센티|센치))?")
    for m in pat.finditer(s):
        v, u = float(m.group(1)), m.group(2)
        if m.group(3) and u in ("m", "미터"):
            dims.append((v * 1000 + float(m.group(3)) * 10, "mm"))
        else:
            dims.append((v, u))
    if len(dims) < 2:
        return None
    (a, ua), (b, ub) = dims[0], dims[1]
    if not ua and not ub:
        return None
    ua = ua or ub
    ub = ub or ua
    return [int(round(a * _UNIT[ua])), int(round(b * _UNIT[ub]))]


def alias_in(alias: str, hay_norm: str) -> bool:
    """별칭 낱말이 순서대로 나오면(사이에 조사 등 3글자까지) 맞는 것으로 본다. 모서리 둥글 ↔ 모서리는둥글게."""
    toks = [_norm(t) for t in str(alias).split() if _norm(t)]
    if not toks:
        return False
    if len(toks) == 1:
        return toks[0] in hay_norm
    return re.search(".{0,3}".join(re.escape(t) for t in toks), hay_norm) is not None


def parse_bool(raw: Any) -> bool | None:
    if isinstance(raw, bool):
        return raw
    n = _norm(str(raw))
    if n in ("true", "yes", "y", "예", "네", "넣음", "있음", "함", "o", "1", "포함"):
        return True
    if n in ("false", "no", "n", "아니오", "아니요", "뺌", "없음", "안함", "x", "0", "제외", "미포함"):
        return False
    return None


def parse_date(raw: Any) -> str | None:
    m = re.fullmatch(r"\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*", str(raw))
    if not m:
        return None
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def normalize_value(item: str, key: str, raw: Any) -> tuple[Any, str | None]:
    """(표준값, 오류) 를 돌려준다."""
    spec = preset(item)["fields"].get(key, {})
    typ = spec.get("type")
    if key == "deadline":
        v = parse_date(raw)
        return (v, None) if v else (None, "납기는 YYYY-MM-DD 형식으로 넣어 주세요.")
    if key in ("quantity", "weight_g", "hole_count"):
        v = parse_int(raw)
        return (v, None) if v and v > 0 else (None, f"{field_label(item, key)}은(는) 양의 정수로 넣어 주세요.")
    if typ == "flag":
        v = parse_bool(raw)
        return (v, None) if v is not None else (None, f"{field_label(item, key)}은(는) true/false로 넣어 주세요.")
    if typ == "dims" or (item == "banner" and key == "size"):
        v = parse_dims(raw)
        return (v, None) if v else (None, "현수막 크기는 단위를 붙여 '500x90cm'처럼 넣어 주세요.")
    if item == "card" and key == "size":
        v = match_enum(item, key, raw)
        if v:
            return v, None
        d = parse_dims(raw if re.search(r"(mm|cm|m)\b", str(raw)) else f"{raw}mm")
        if d:
            for val in preset(item)["fields"]["size"]["values"]:
                if val.get("dims_mm") == d:
                    return val["value"], None
            return f"{d[0]}×{d[1]}", None
        return None, "명함 규격은 '90x50'처럼 mm 숫자로 넣어 주세요."
    if typ in ("enum", "multi") or "values" in spec:
        v = match_enum(item, key, raw)
        if v:
            return v, None
        allowed = ", ".join(all_aliases(item, key).keys())
        return None, f"{field_label(item, key)} 값 '{raw}'은(는) 표준값이 아닙니다. 다음 중에서 고르세요: {allowed}"
    return raw, None


def form(item: str) -> dict:
    """모델에게 보여 줄 주문서 양식."""
    p = preset(item)
    out = []
    for ko, key in FIELD_NAMES[item].items():
        spec = p["fields"].get(key, {})
        entry = {"필드": ko, "필수": bool(spec.get("required")), "설명": spec.get("label", "")}
        if "values" in spec:
            entry["표준값"] = [v["value"] for v in spec["values"]]
        if key == "deadline":
            entry["형식"] = "YYYY-MM-DD"
        elif key in ("quantity", "weight_g", "hole_count"):
            entry["형식"] = "정수"
        elif spec.get("type") == "flag":
            entry["형식"] = "true/false"
        elif item == "banner" and key == "size":
            entry["형식"] = "가로x세로 단위 포함 (예: 500x90cm)"
        if spec.get("type") == "multi":
            entry["여러 값"] = "값마다 항목을 따로 적는다"
        out.append(entry)
    return {"품목": p["label"], "필드": out}
