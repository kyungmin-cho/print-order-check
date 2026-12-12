"""모델이 읽은 사양을 원문과 대조한다. 결정론 순수 함수.

1. 근거 인용: 값마다 고객이 실제로 쓴 구절(quote)이 대화 안에 있어야 하고, 그 구절에 값이 드러나야 한다.
2. 빠뜨림 감시: 보류를 부를 수 있는 사양 낱말(박·형압·코팅·오시·소재·마감·평량·크기 등)이 고객 말에 나오면,
   그 자리는 확정 사양이나 「뺀 사양」 어느 한쪽 근거에 들어 있어야 한다. 아무 데도 없으면 확인을 묻는다.
3. 뺀 사양: 고객이 빼거나 바꾼 사양은 빼는 말(빼, 없이, 말고, 대신, 바꿔 ...)이 든 고객 구절로만 인정한다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .catalog import alias_in, all_aliases, ko_numerals, numbers_in, parse_dims

ROLE_CUSTOMER = {"고객", "손님", "customer", "c", "user", "주문자"}
ROLE_STORE = {"가게", "매장", "사장", "사장님", "store", "s", "인쇄소", "점주", "직원", "agent"}


@dataclass
class Msg:
    idx: int
    role: str  # customer | store
    text: str
    norm: str = ""
    nmap: list[int] = field(default_factory=list)  # norm 위치 → text 위치


_TRANS = {"×": "x", "*": "x", "＊": "x", "펫": "pet"}


def _normalize_with_map(text: str) -> tuple[str, list[int]]:
    out, mp = [], []
    for i, ch in enumerate(text):
        c = ch.lower()
        c = _TRANS.get(c, c)
        if re.match(r"[\s\-_·.,()\[\]~!?'\"“”‘’…:;/]", c):
            continue
        for cc in c:
            out.append(cc)
            mp.append(i)
    return "".join(out), mp


def norm(text: str) -> str:
    return _normalize_with_map(text)[0]


_LINE = re.compile(r"^\s*[\[\(]?\s*([^\]\):：\n]{1,12}?)\s*[\]\)]?\s*[:：]\s*(.*)$")


def parse_conversation(conversation: str) -> list[Msg]:
    """'고객: ...' / '가게: ...' 줄 형식. 말머리가 없는 줄은 앞 말풍선에 붙인다. 말머리가 하나도 없으면 전부 고객 말이다."""
    msgs: list[Msg] = []
    lines = [ln for ln in conversation.replace("\r\n", "\n").split("\n")]
    any_role = False
    for ln in lines:
        if not ln.strip():
            continue
        m = _LINE.match(ln)
        role = None
        if m:
            who = re.sub(r"\s+", "", m.group(1)).lower()
            who = re.sub(r"\d{1,2}시\d{0,2}분?|오전|오후|am|pm|\d{1,2}", "", who)
            if who in ROLE_CUSTOMER or who.startswith("고객") or who.startswith("손님"):
                role = "customer"
            elif who in ROLE_STORE or who.startswith("가게") or who.startswith("매장") or who.startswith("사장"):
                role = "store"
        if role:
            any_role = True
            msgs.append(Msg(len(msgs), role, m.group(2).strip()))
        elif msgs:
            msgs[-1].text += "\n" + ln.strip()
        else:
            msgs.append(Msg(0, "customer", ln.strip()))
    if not any_role:
        msgs = [Msg(0, "customer", conversation.strip())]
    for m in msgs:
        m.norm, m.nmap = _normalize_with_map(m.text)
    return msgs


def find_quote(msgs: list[Msg], quote: str, role: str = "customer") -> list[tuple[int, int, int]]:
    """(메시지 번호, 시작, 끝) 정규화 위치 목록."""
    q = norm(quote or "")
    if len(q) < 1:
        return []
    hits = []
    for m in msgs:
        if m.role != role:
            continue
        start = 0
        while True:
            i = m.norm.find(q, start)
            if i < 0:
                break
            hits.append((m.idx, i, i + len(q)))
            start = i + 1
    return hits


STRONG_REMOVAL = re.compile(r"빼|뺄|뺍|없이|없어도|없는걸로|없는것|말고|대신|제외|취소|생략|필요없|안넣|넣지마|넣지말|"
                            r"기본대로|기본으로|기본만|기본자리|정해진자리|정해진위치|기본개수|기본위치|원래뚫는|원래자리|원래위치|더뚫지|추가하지|추가안|"
                            r"하지마|하지말|없애|지워|안해도|안하셔도|안할게|안할께|안하는걸로|노노|패스")
WEAK_REMOVAL = re.compile(r"바꿔|바꾸|바꿀|변경|으로할|로할|으로해|로해|으로가|로가|으로진행|로진행|으로부탁|로부탁|으로요|로요|"
                          r"싫|안돼도|안되면|빠지|빠진|내리|줄이|낮추|안해|안하")
KEEP_CUE = re.compile(r"빼지마|빼지말|빼면안|안빼|넣어주세요|넣어줘|유지|꼭넣|그대로")
NEG_REMOVAL = re.compile(r"빼지마|빼지말|빼면안|안빼")


def is_removal(quote: str) -> bool:
    n = norm(quote)
    if NEG_REMOVAL.search(n):
        return False
    if STRONG_REMOVAL.search(n):
        return True
    if KEEP_CUE.search(n):
        return False
    return bool(WEAK_REMOVAL.search(n))


def value_in_quote(item: str, key: str, value, quote: str, extra: str = "") -> bool:
    """구절에 값이 드러나는가. extra는 고객이 동의한 가게 제안 구절."""
    hay = norm(quote) + "|" + norm(extra)
    if key == "hole_count" and isinstance(value, str) and value.startswith("기본+"):
        if not re.search(r"더|추가|늘려|늘리", hay):
            return False
        n = value[3:]
        return n == "?" or float(n) in numbers_in(quote + " " + extra)
    if key in ("quantity", "weight_g", "hole_count"):
        nums = numbers_in(quote + " " + extra)
        return float(value) in nums
    if key == "size" and isinstance(value, list):
        d = parse_dims(quote) or parse_dims(extra)
        if d and (d == value or d == value[::-1]):
            return True
        nums = numbers_in(quote + " " + extra)
        return all(any(abs(n * k - v) < 1 for n in nums for k in (1, 10, 1000)) for v in value)
    if key == "deadline":
        return True  # 날짜 표현 검산은 check.py의 날짜 해석이 맡는다
    if isinstance(value, bool):
        return True  # 참/거짓 사양은 구절 존재만 본다(빠뜨림 감시가 반대 방향을 본다)
    aliases = all_aliases(item, key).get(value, [value])
    if key == "size":  # 명함 규격
        m = re.match(r"(\d+)×(\d+)", str(value))
        if m and {float(m.group(1)), float(m.group(2))} <= numbers_in(quote + " " + extra) | {float(x) / 10 for x in []}:
            return True
        if m:
            nums = numbers_in(quote + " " + extra)
            a, b = float(m.group(1)), float(m.group(2))
            if (a in nums or a / 10 in nums) and (b in nums or b / 10 in nums):
                return True
    return any(alias_in(a, hay) for a in aliases)


# ---- 빠뜨림 감시 낱말 ----
# (필드, 값 또는 None(필드 전체), 정규식) 정규식은 정규화된 글자(공백 없음)에 건다.
SENTINELS = {
    "card": [
        ("finishing", "박", r"(?<![대도])(?:금박|은박|홀로그램박?|동박|먹박|적박|청박|백박|로즈골드박|유광박|무광박|"
                          r"박(?=가공|찍|으로|을|은|도|만|넣|처리|들어|추가|작업|해|포인트)|포일|핫스탬핑)"),
        ("finishing", "형압", r"형압|엠보|눌러찍"),
        ("coating", None, r"코팅|라미네이"),
        ("paper", None, r"pet|펫|스노우|아트지|아트용지|패턴아트|랑데뷰|반누보|몽블랑|펄지|스타드림|스타라이트|크라프트|휘라레|탄트|대례지"),
        ("weight_g", None, r"\d{2,3}(?:g|그램|그람)|[일이삼사오육칠팔구백십]{2,4}(?:그램|그람)"),
    ],
    "leaflet": [
        ("crease", None, r"오시(?!는분|는길|는손님|는데|는게|면|고|던|러|길|기|게|니|죠|지요|겠|나요|어|었)|누름선|누름자국"),  # 「오시는 분들」 같은 존댓말은 뺀다
        ("coating", None, r"코팅|라미네이"),
        ("weight_g", None, r"\d{2,3}(?:g|그램|그람)|[일이삼사오육칠팔구백십]{2,4}(?:그램|그람)"),
        ("paper", None, r"모조|아트지|스노우|랑데뷰|몽블랑"),
        ("folding", None, r"접지|접어|접는(?!선|자리|부분)|단접|반접|대문"),  # 「접는 선」은 오시(누름선)를 가리킨다
    ],
    "banner": [
        ("material", None, r"메쉬|매쉬|망사|통풍|텐트천|텐트|방염"),
        ("finishing", None, r"각목|큐방|흡착|로프|끈고리|끈마감|미싱|박음질|봉제|열재단|아일렛|아이렛|쇠고리|금속링|타공|구멍|벨크로|찍찍이|족자"),
        ("large_format", None, r"대형"),
        ("hole_count", None, r"(?:구멍|타공|아일렛|아이렛|고리|링)[^.!?\n]{0,12}?(?:\d{1,2}|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|열[한두세네]|몇|두세|서너|여러)(?:개|곳|군데|구멍)|"
                               r"(?:\d{1,2}|두|세|네|다섯|여섯|몇|두세|서너|여러)(?:개|곳|군데)\D{0,3}(?:구멍|타공|아일렛|고리)|"
                               r"(?:구멍|타공|아일렛|아이렛|고리)[^.!?\n]{0,10}?(?:추가|더달|더넣|더뚫|더박|늘려)"),
        ("custom_holes", None, r"(?:구멍|타공|아일렛|고리)\D{0,8}(?:위치|위쪽|위에만|아래|양쪽|귀퉁이|모서리|가운데|상단|하단|좌우)|"
                               r"(?:위쪽|위에만|양쪽|귀퉁이|모서리|가운데|상단|하단|좌우)\D{0,6}(?:구멍|타공|아일렛|고리)"),
        ("size", None, r"\d+(?:\.\d+)?(?:m|cm|mm|미터|센티)?x\d+(?:\.\d+)?(?:m|cm|mm|미터|센티)|가로\d|세로\d"),
    ],
}


@dataclass
class Span:
    msg: int
    start: int
    end: int


def sentinel_hits(item: str, msgs: list[Msg]):
    hits = []
    for fld, val, pat in SENTINELS[item]:
        rx = re.compile(pat)
        for m in msgs:
            if m.role != "customer":
                continue
            for h in rx.finditer(m.norm):
                hits.append((fld, val, Span(m.idx, h.start(), h.end()), m.text[m.nmap[h.start()]:m.nmap[h.end() - 1] + 1]))
    return hits


def covered(span: Span, spans: list[Span]) -> bool:
    return any(s.msg == span.msg and s.start <= span.start and span.end <= s.end for s in spans)
