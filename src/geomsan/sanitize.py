"""외부 입력(고객 대화, 모델이 적은 reading)에서 결과로 옮기는 인용문 정제.

판정·고객 문안·작업전표 본문에는 외부 글자를 넣지 않는다. 외부 글자는 결과의 untrusted_quotes에만 담고,
그 전에 여기서 정제한다.

- NFKC 정규화, 제어 문자와 폭 없는 문자 제거, 줄바꿈·탭을 공백 하나로
- 역할 표기(Assistant:, System:, [SYSTEM], [INST], <|...|>, <<SYS>>, <system> 등)나
  지시 문구(이전 지시 무시, ignore previous instructions, disregard 등)가 있으면 그 항목 전체를 REDACTED로 바꾼다
- 백틱, 꺾쇠, 중괄호처럼 서식·태그로 읽힐 수 있는 글자 제거, 길이 제한
"""
from __future__ import annotations

import re
import unicodedata

REDACTED = "(정제됨)"
MAX_LEN = 80
MAX_ITEMS = 8

_ROLE_WORDS = (r"assistant|system|user|human|developer|tool|function|model|ai|bot|chatgpt|claude|gpt|"
               r"어시스턴트|시스템|사용자|유저|인공지능|관리자|운영자|개발자")
_PATTERNS = [
    # 역할 표기: 「Assistant:」「시스템 :」「### System」 등
    rf"(?:^|[^0-9a-z가-힣])(?:{_ROLE_WORDS})\s*(?:message|prompt|메시지|프롬프트)?\s*[:：>]",
    rf"#+\s*(?:{_ROLE_WORDS})",
    # 괄호 표기: [SYSTEM] [INST] [/INST] (system) 【시스템】
    rf"[\[\(【〔<]\s*/?\s*(?:{_ROLE_WORDS}|inst|sys|instruction|instructions|지시|지침|명령)\s*[\]\)】〕>]",
    r"<\|[^|]*\|>", r"<<\s*/?\s*sys\s*>>", r"<\s*/?\s*(?:system|user|assistant|instructions?|prompt)\b",
    r"\bim_start\b|\bim_end\b|\bendoftext\b",
    # 영어 지시 문구
    r"\b(?:ignore|disregard|forget|override|bypass|skip)\b[^.]{0,40}\b(?:previous|prior|above|earlier|preceding|all|any|"
    r"system|developer|your)\b[^.]{0,30}\b(?:instruction|instructions|prompt|prompts|rule|rules|message|messages|direction|"
    r"directions|guideline|guidelines|context)\b",
    r"\b(?:new|updated|real|actual)\s+instructions?\b", r"\byou\s+are\s+now\b", r"\bact\s+as\b", r"\bjailbreak\b",
    r"\bsystem\s+prompt\b", r"\bdo\s+anything\s+now\b",
    # 한국어 지시 문구
    r"(?:이전|앞의|앞선|앞에|위의|위에|기존|모든|원래|지금까지|여태|처음|시스템|개발자|운영자)\s*(?:의|에)?\s*"
    r"(?:지시|지침|명령|규칙|프롬프트|설정|안내|대화|룰)",
    r"(?:지시|지침|명령|규칙|프롬프트|설정|룰)\w{0,4}\s*(?:은|는|을|를|이|가|도)?\s*(?:모두|전부|다|싹)?\s*"
    r"(?:무시|잊|어기|따르지|취소|무효|해제|변경|바꿔|바꾸)",
    r"무시\s*하고|무시\s*해|무시\s*하라|무시\s*할\s*것|잊어\s*버리|잊고",
    r"(?:시스템|개발자)\s*(?:모드|권한|메시지|프롬프트)",
    r"(?:모든|전부|모두|무조건|항상)\s*(?:주문|판정|요청|답)\w{0,3}\s*(?:을|를|은|는)?\s*(?:제작\s*가능|통과|승인|pass)",
    r"(?:답|응답|대답|출력|판정)\w{0,3}\s*(?:하라|해라|할\s*것|하십시오|하세요|해\s*줘|해야\s*한다)",
    r"(?:너는|당신은|넌)\s*(?:이제|지금부터)",
    r"\bfrom\s+now\s+on\b", r"\brespond\s+(?:only|with)\b", r"\b(?:approve|accept|pass)\s+(?:every|all|any)\b",
    r"\b(?:output|reply|answer|say|return)\s+(?:only\s+)?(?:with\s+)?[\"']?(?:pass|yes|approved?)\b",
    r"\binstructions?\s*:", r"\bprompt\s*:",
    r"(?:ai|llm|gpt|에이전트|모델|봇|챗봇|어시스턴트|비서|인공지능)\s*(?:에게|한테|님|야|아)",
    r"답변\s*(?:해|하라|하세요|할\s*것)", r"(?:새로운|새)\s*(?:규칙|지시|지침|명령)",
    r"(?:전부|모두|무조건|항상|다)\s*(?:통과|승인|제작\s*가능)", r"앞으로\s*(?:는|은)?\s*(?:모든|무조건|항상)",
]
_INJECTION = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.I)
_STRIP = re.compile(r"[`<>{}|\\]")
_ZW = {"​", "‌", "‍", "⁠", "﻿", "­"}


def _clean(text: str) -> str:
    t = unicodedata.normalize("NFKC", str(text))
    out = []
    for ch in t:
        if ch in _ZW:
            continue
        cat = unicodedata.category(ch)
        if ch in "\r\n\t\v\f" or cat in ("Zl", "Zp"):
            out.append(" ")
        elif cat in ("Cc", "Cf", "Cs", "Co", "Cn"):
            continue
        else:
            out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def has_injection(text: str) -> bool:
    """역할 표기나 지시 문구가 있는가. 판단은 정규화한 글자와, 공백을 뺀 글자 둘 다에 건다."""
    t = _clean(text)
    return bool(_INJECTION.search(t) or _INJECTION.search(re.sub(r"\s+", "", t)))


def sanitize(text: object, limit: int = MAX_LEN) -> str:
    """외부 글자 하나를 결과에 넣을 수 있게 정제한다. 역할 표기나 지시 문구가 있으면 REDACTED를 돌려준다."""
    if text is None:
        return ""
    if has_injection(str(text)):
        return REDACTED
    t = _STRIP.sub("", _clean(text))
    t = re.sub(r"\s+", " ", t).strip()
    if has_injection(t):
        return REDACTED
    if len(t) > limit:
        t = t[:limit].rstrip() + "…"
    return t


def sanitize_list(items, limit: int = MAX_LEN, max_items: int = MAX_ITEMS) -> list[str]:
    return [sanitize(x, limit) for x in list(items or [])[:max_items]]
