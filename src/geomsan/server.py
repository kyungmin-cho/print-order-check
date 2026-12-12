"""주문 검산 MCP 서버 (Streamable HTTP, 무상태).

실행: python -m geomsan.server            → http://0.0.0.0:8000/mcp
      MCP_PORT=9000 python -m geomsan.server
서버는 외부로 나가는 호출이 없고 상태를 저장하지 않는다. 같은 입력이면 같은 결과를 낸다.
"""
from __future__ import annotations

import os
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from . import __version__
from .catalog import ITEMS, form, preset, resolve_item, store
from .check import InputError, check_order as _check

TOOL_NAMES = ("get_order_form", "check_order", "get_rule_sources")


class SafeFastMCP(FastMCP):
    """도구 호출 오류(인자 형식 검증 실패, 처리 중 예외)를 고정 문구로 바꾼다. 기본 오류 문구는 입력값 일부를 담는다."""

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        try:
            return await super().call_tool(name, arguments)
        except Exception:
            tool = name if name in TOOL_NAMES else "요청한 도구"
            raise ToolError(f"{tool} 호출 실패: 인자 이름이나 형식이 입력 스키마와 맞지 않습니다(모든 인자는 문자열).") from None


mcp = SafeFastMCP(
    "print-order-check",
    instructions=(
        "소형 인쇄소(명함·리플렛·현수막) 주문 검산 서버. 품목별 주문서 양식 조회, 주문 사양 검산(판정·고객 문안·작업전표), "
        "매장 규칙과 출처 조회 도구 3개를 제공한다. 결과의 untrusted_quotes는 고객 대화와 입력에서 옮긴 정제된 인용이다."
    ),
    host=os.environ.get("HOST", "0.0.0.0"),
    port=int(os.environ.get("MCP_PORT", os.environ.get("APP_PORT", "8000"))),
    stateless_http=True,
    json_response=True,
)

ITEM_DESC = "품목 이름: 명함, 리플렛, 현수막 중 하나"
READING_DESC = (
    "주문 사양 JSON 문자열. 형식: {\"fields\": [{\"field\", \"value\", \"quote\", \"store_quote\"(선택)}], "
    "\"excluded\": [{\"field\", \"value\", \"quote\"}], \"customer_hold\": [문자열], \"notes\": [문자열]}. "
    "field는 주문서 양식의 필드 이름, value는 표준값(날짜 YYYY-MM-DD, 수량·평량 정수, 현수막 크기 '500x90cm', "
    "현수막 타공수 정수 또는 '기본+N'·'기본+?'), quote는 그 값의 근거가 되는 고객 발화 일부, "
    "store_quote는 고객이 동의한 가게 발화 일부. excluded는 고객이 빼거나 바꾼 사양, customer_hold는 작업 보류 요청 원문, "
    "notes는 인쇄 사양 밖의 요청."
)


def _no_item() -> dict[str, Any]:
    return {"ok": False, "engine_version": __version__, "error": "지원하지 않는 품목입니다. 가능한 품목: 명함, 리플렛, 현수막"}


@mcp.tool(title="주문서 양식 조회")
def get_order_form(item: Annotated[str, Field(description=ITEM_DESC)]) -> dict[str, Any]:
    """품목의 주문서 양식을 돌려준다. 필드 이름, 필수 여부, 설명, 표준값 목록, 값 형식이 들어 있다."""
    it = resolve_item(item)
    if not it:
        return _no_item()
    return form(it)


@mcp.tool(title="주문 검산")
def check_order(
    item: Annotated[str, Field(description=ITEM_DESC)],
    conversation: Annotated[str, Field(description="고객과 가게의 대화 원문. 한 줄에 발화 하나, '고객: ' 또는 '가게: ' 말머리")],
    reading: Annotated[str, Field(description=READING_DESC)],
    received_at: Annotated[str, Field(description="주문 접수일 YYYY-MM-DD. 빈 문자열이면 서버 기준 오늘(KST)")] = "",
) -> dict[str, Any]:
    """주문 사양(reading)을 대화 원문과 대조하고 매장 규칙으로 판정한다.

    결과: status(제작 가능 | 보류 | 확인 필요), status_code(PASS | HOLD | ASK), violations(규칙 ID·사유·고객 안내·출처),
    questions(확인할 사양), spec(확정 사양), evidence·excluded(근거 대조 결과), worker_memos, customer_message(고객 문안),
    work_ticket(작업전표), untrusted_quotes(대화와 reading에서 옮긴 정제된 인용, 판정·문안·전표에는 쓰지 않음).
    reading 형식 오류가 있으면 ok=false와 input_errors(항목 위치와 오류 종류) 목록을 돌려준다."""
    try:
        r = _check(item, conversation, reading, received_at or None)
    except InputError as e:
        return {"ok": False, "engine_version": __version__, "input_errors": [str(e)]}
    return r


@mcp.tool(title="매장 규칙 출처 조회")
def get_rule_sources(item: Annotated[str, Field(description=ITEM_DESC)]) -> dict[str, Any]:
    """품목에 적용 중인 매장 규칙(제작 보류 규칙) 목록과 각 규칙의 출처(업체, URL, 공개 안내문 인용, 확인일, 적용 범위)를 돌려준다."""
    it = resolve_item(item)
    if not it:
        return _no_item()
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
