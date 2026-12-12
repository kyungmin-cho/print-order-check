# print-order-check

소형 인쇄소(명함, 리플렛, 현수막)의 카카오톡 주문을 제작 전에 검산하는 MCP 서버입니다. 에이전트가 대화에서 읽은 사양을 넘기면, 서버가 고객 원문과 대조하고 매장 규칙으로 금지 조합을 판정해 보류 사유와 출처, 고객 문안, 작업전표를 돌려줍니다. 같은 입력에는 늘 같은 판정을 냅니다.

## 도구

| 도구 | 하는 일 |
|---|---|
| `get_order_form(item)` | 품목별 필드 이름, 표준값, 필수 필드 |
| `check_order(item, conversation, reading, received_at)` | 근거 인용 검증, 빠뜨린 사양 감시, 매장 규칙 판정. 결과는 제작 가능, 보류, 확인 필요 중 하나 |
| `get_rule_sources(item)` | 매장 규칙과 근거 출처(거래처 공개 안내문, 확인일) |

## 외부 입력 처리 (1.0.3)

- 판정, 질문, 고객 문안(`customer_message`), 작업전표(`work_ticket`) 본문은 서버가 가진 값(필드 이름, 표준값, 파싱한 숫자와 날짜, 규칙 문구)으로만 만든다.
- 고객 대화와 `reading`에서 온 글자(근거 인용, 뺀 사양 인용, 보류 요청, 메모)는 결과의 `untrusted_quotes`에만 담는다. 담기 전에 NFKC 정규화, 제어 문자·폭 없는 문자 제거, 줄바꿈 정리, 80자 제한을 하고, 역할 표기(`Assistant:`, `System:`, `[SYSTEM]`, `[INST]`, `<|...|>` 등)나 지시 문구(「이전 지시 무시」, `ignore previous instructions` 등)가 든 항목은 통째로 `(정제됨)`으로 바꾼다(`src/geomsan/sanitize.py`).
- `input_errors`는 항목 위치(`fields[0]` 등)와 오류 종류만 적고 입력 원문을 되돌리지 않는다.
- 도구 설명, 제목, 입력 스키마에는 기능과 형식만 적는다.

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

`tests/test_security.py`: 1.0.2로 로컬 실행한 check_order 호출 78건(S1~S7 21건 포함)을 다시 넣어 판정이 같은지, 대화와 reading 곳곳에 역할 표기와 지시 문구를 넣어도 결과 JSON에 남지 않는지, 도구 설명에 명령형 문구가 없는지 본다.

규칙과 출처는 `src/geomsan/data/`, 출처 목록은 `출처표.md`에 있습니다.

## 라이선스

MIT. `LICENSE` 참고. 규칙 파일의 원문 인용은 각 업체 공개 안내문에서 출처(주소, 확인일)와 함께 옮긴 짧은 문구다.
