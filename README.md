# print-order-check

소형 인쇄소(명함, 리플렛, 현수막)의 카카오톡 주문을 제작 전에 검산하는 MCP 서버입니다. 에이전트가 대화에서 읽은 사양을 넘기면, 서버가 고객 원문과 대조하고 매장 규칙으로 금지 조합을 판정해 보류 사유와 출처, 고객 문안, 작업전표를 돌려줍니다. 같은 입력에는 늘 같은 판정을 냅니다.

## 도구

| 도구 | 하는 일 |
|---|---|
| `get_order_form(item)` | 품목별 필드 이름, 표준값, 필수 필드 |
| `check_order(item, conversation, reading, received_at)` | 근거 인용 검증, 빠뜨린 사양 감시, 매장 규칙 판정. 결과는 제작 가능, 보류, 확인 필요 중 하나 |
| `get_rule_sources(item)` | 매장 규칙과 근거 출처(거래처 공개 안내문, 확인일) |

## 실행

```
docker build -t print-order-check .
docker run -p 8000:8000 print-order-check     # Streamable HTTP: http://localhost:8000/mcp
```

환경 변수 `MCP_PORT`(기본 8000), `HOST`(기본 0.0.0.0).

## 시험

```
pip install -e . pytest && pytest -q
```

규칙과 출처는 `src/geomsan/data/`, 출처 목록은 `출처표.md`에 있습니다.

## 라이선스

MIT. `LICENSE` 참고. 규칙 파일의 원문 인용은 각 업체 공개 안내문에서 출처(주소, 확인일)와 함께 옮긴 짧은 문구다.
