"""주문 검산 MCP 서버 (Streamable HTTP, 무상태).

실행: python -m geomsan.server            → http://0.0.0.0:8000/mcp
      MCP_PORT=9000 python -m geomsan.server
서버는 외부로 나가는 호출이 없고 상태를 저장하지 않는다. 같은 입력이면 같은 결과를 낸다.
"""
from __future__ import annotations

import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import __version__
from .catalog import ITEMS, form, preset, resolve_item, store
from .check import InputError, check_order as _check

mcp = FastMCP(
    "print-order-check",
    instructions=(
        "소형 인쇄소(명함·리플렛·현수막) 카톡 주문 검산 도구. 고객 대화를 읽어 사양을 reading으로 정리한 뒤 check_order를 부른다. "
        "판정(status), 고객 문안(customer_message), 작업전표(work_ticket)는 도구가 정하며 고치지 않고 전한다."
    ),
    host=os.environ.get("HOST", "0.0.0.0"),
    port=int(os.environ.get("MCP_PORT", os.environ.get("APP_PORT", "8000"))),
    stateless_http=True,
    json_response=True,
)


@mcp.tool()
def get_order_form(item: str) -> dict[str, Any]:
    """품목(명함·리플렛·현수막)의 주문서 양식을 돌려준다. 필드 이름, 필수 여부, 표준값, 값 형식이 있다.
    check_order의 reading을 쓰기 전에 품목마다 한 번 확인한다."""
    it = resolve_item(item)
    if not it:
        return {"error": f"지원하지 않는 품목입니다: {item}. 가능한 품목: 명함, 리플렛, 현수막"}
    return form(it)


@mcp.tool()
def check_order(item: str, conversation: str, reading: str, received_at: str = "") -> dict[str, Any]:
    """인쇄 주문 대화를 매장 규칙으로 검산해 판정·고객 문안·작업전표를 낸다.

    item: 명함 | 리플렛 | 현수막
    conversation: 고객과 가게의 카톡 원문을 고치지 말고 그대로. 한 줄에 말풍선 하나, '고객: ...' 또는 '가게: ...'로 시작.
    reading: 대화 전체(회신 포함)를 읽고 정리한 최종 주문 사양 JSON 문자열.
      {"fields": [{"field": "용지", "value": "아트지", "quote": "아트지 300g으로"}, ...],
       "excluded": [{"field": "후가공", "value": "박", "quote": "금박은 빼 주세요"}],
       "customer_hold": ["고객이 작업을 멈춰 달라고 한 원문"],
       "notes": ["디자인 파일 따로 보냄", "가격 문의"]}
      - fields: 고객이 최종으로 원하는 값만. quote는 그 값을 말한 고객 문장의 일부를 글자 그대로 복사한다.
        후가공·마감처럼 여러 값이면 값마다 항목을 따로 적는다. 고객이 말하지 않은 사양은 적지 않는다(추측 금지).
        번호나 '네 그걸로요'처럼 가게 제안에 동의한 경우 store_quote에 그 가게 문장 일부를 함께 넣는다.
      - excluded: 고객이 빼거나 다른 것으로 바꾼 사양. quote는 빼거나 바꾸는 말이 든 고객 문장.
      - 날짜는 YYYY-MM-DD, 수량·평량은 정수, 현수막 크기는 '500x90cm'처럼 단위 포함.
      - 현수막 타공수: 총 개수는 정수, 「기본에 N개 더」는 '기본+N', 개수가 불분명하면 '기본+?'.
    received_at: 주문 접수일 YYYY-MM-DD(모르면 비움 → 오늘).

    돌려주는 것: status(제작 가능 | 보류 | 확인 필요), violations(규칙 ID·사유·출처), questions, customer_message, work_ticket.
    input_errors가 오면 reading을 고쳐 다시 부른다."""
    try:
        r = _check(item, conversation, reading, received_at or None)
    except InputError as e:
        return {"ok": False, "engine_version": __version__, "input_errors": [str(e)]}
    return r


@mcp.tool()
def get_rule_sources(item: str) -> dict[str, Any]:
    """품목에 적용 중인 매장 규칙(제작 보류 규칙)과 출처(업체, URL, 원문 인용, 확인일)를 돌려준다.
    고객이나 작업자가 보류 근거를 물을 때 쓴다."""
    it = resolve_item(item)
    if not it:
        return {"error": f"지원하지 않는 품목입니다: {item}"}
    rules = {r["id"]: r for r in preset(it)["rules"]}
    out = []
    for rid in store()["active_rules"][it]:
        r = rules[rid]
        s = r.get("source", {})
        out.append({"rule_id": rid, "rule": r.get("message"), "vendor": s.get("vendor"), "url": s.get("url"),
                    "quote": s.get("quote"), "checked": s.get("checked"), "scope": r.get("scope")})
    return {"item": preset(it)["label"], "store": store()["name"], "rules": out, "engine_version": __version__}


def main() -> None:
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
