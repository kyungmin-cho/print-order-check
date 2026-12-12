"""검산 엔진의 결정론 시험. 모델이 사양을 잘못 읽거나 빠뜨려도 금지 조합이 제작 가능으로 나가지 않는지 본다."""
import json

from geomsan.check import check_order, parse_korean_date
import datetime as dt

CONV = """고객: 안녕하세요 명함 주문할게요
고객: PET 실버 명함 86x54 200장 양면이고 로고에 금박 넣어주세요. 12/18까지요"""
REPLY = CONV + """
가게: 선택하신 PET 용지에는 박 가공을 넣을 수 없습니다. 어떻게 진행할까요?
고객: 아 그럼 금박은 빼주시고 나머지는 그대로 해주세요"""
BASE = [{"field": "용지", "value": "PET 실버", "quote": "PET 실버"}, {"field": "규격", "value": "86x54", "quote": "86x54"},
        {"field": "수량", "value": 200, "quote": "200장"}, {"field": "인쇄면", "value": "양면", "quote": "양면"},
        {"field": "납기", "value": "2026-12-18", "quote": "12/18까지요"}]
FOIL = {"field": "후가공", "value": "박", "quote": "로고에 금박"}


def run(conv, fields, excluded=(), item="명함", recv="2026-12-11", **kw):
    return check_order(item, conv, json.dumps({"fields": list(fields), "excluded": list(excluded), **kw}, ensure_ascii=False), recv)


def codes(r):
    return [q["code"] for q in r["questions"]]


def test_forbidden_combo_holds_with_source():
    r = run(CONV, BASE + [FOIL])
    assert r["status_code"] == "HOLD"
    v = r["violations"][0]
    assert v["rule_id"] == "CD-H01" and v["source"]["vendor"] == "비즈하우스" and v["source"]["url"].startswith("https://")
    assert "박" in r["customer_message"]


def test_customer_removal_releases():
    r = run(REPLY, BASE, [{"field": "후가공", "value": "박", "quote": "금박은 빼주시고"}])
    assert r["status_code"] == "PASS", r["questions"]
    assert "박" not in r["spec"].get("후가공", "")


def test_model_omits_foil_is_caught():
    r = run(CONV, BASE)
    assert r["status_code"] == "ASK" and "mention.unread" in codes(r)


def test_exclusion_without_removal_words_keeps_hold():
    r = run(CONV, BASE, [{"field": "후가공", "value": "박", "quote": "로고에 금박 넣어주세요"}])
    assert r["status_code"] == "HOLD" and r["violations"][0]["rule_id"] == "CD-H01"


def test_dont_remove_is_not_removal():
    conv = CONV + "\n가게: PET에는 박이 안 됩니다\n고객: 금박 빼지 말고 그대로 해주세요"
    r = run(conv, BASE, [{"field": "후가공", "value": "박", "quote": "금박 빼지 말고 그대로 해주세요"}])
    assert r["status_code"] == "HOLD"


def test_remention_after_removal_asks():
    conv = REPLY + "\n고객: 아 생각해보니 금박은 꼭 있어야겠어요"
    r = run(conv, BASE, [{"field": "후가공", "value": "박", "quote": "금박은 빼주시고"}])
    assert r["status_code"] != "PASS"


def test_hallucinated_value_asks():
    r = run(CONV, [f for f in BASE if f["field"] != "수량"] + [{"field": "수량", "value": 500, "quote": "500장"}])
    assert r["status_code"] == "ASK" and "evidence.missing" in codes(r)


def test_wrong_number_asks():
    r = run(CONV, [f for f in BASE if f["field"] != "수량"] + [{"field": "수량", "value": 300, "quote": "200장"}])
    assert r["status_code"] == "ASK" and "evidence.mismatch" in codes(r)


def test_deadline_mismatch_asks():
    r = run(CONV, [f for f in BASE if f["field"] != "납기"] + [{"field": "납기", "value": "2026-12-19", "quote": "12/18까지요"}])
    assert "deadline.mismatch" in codes(r)


def test_weight_unknown_asks_for_art_paper_with_foil():
    conv = "고객: 아트지 명함 90x50 200장 단면 금박 넣어서 12월 20일까지요"
    f = [{"field": "용지", "value": "아트지", "quote": "아트지"}, {"field": "규격", "value": "90x50", "quote": "90x50"},
         {"field": "수량", "value": 200, "quote": "200장"}, {"field": "인쇄면", "value": "단면", "quote": "단면"},
         {"field": "후가공", "value": "박", "quote": "금박 넣어서"}, {"field": "납기", "value": "2026-12-20", "quote": "12월 20일까지요"}]
    r = run(conv, f)
    assert r["status_code"] == "ASK" and any(q["field"] == "weight_g" for q in r["questions"])


LEAF = "고객: A4 리플렛 1000부 양면 아트지 180g 3단 접지 오시 없이 해주세요 12월 20일까지"
LEAF_F = [{"field": "규격", "value": "A4", "quote": "A4"}, {"field": "수량", "value": 1000, "quote": "1000부"},
          {"field": "인쇄면", "value": "양면", "quote": "양면"}, {"field": "용지", "value": "아트지", "quote": "아트지 180g"},
          {"field": "평량", "value": 180, "quote": "아트지 180g"}, {"field": "접지", "value": "3단", "quote": "3단 접지"},
          {"field": "납기", "value": "2026-12-20", "quote": "12월 20일까지"}]


def test_leaflet_no_crease_holds():
    r = run(LEAF, LEAF_F + [{"field": "오시", "value": False, "quote": "오시 없이"}], item="리플렛")
    assert r["status_code"] == "HOLD" and r["violations"][0]["rule_id"] == "LF-H01"


def test_leaflet_crease_removal_omitted_still_holds():
    # 모델이 「오시 없이」를 빠뜨려도 서버가 그 말을 읽어 오시 없음으로 판정한다
    r = run(LEAF, LEAF_F, item="리플렛")
    assert r["status_code"] == "HOLD" and r["violations"][0]["rule_id"] == "LF-H01"


def test_leaflet_crease_request_omitted_asks():
    conv = "고객: A4 리플렛 1000부 양면 아트지 180g 3단 접지 오시 넣어서 해주세요 12월 20일까지"
    r = run(conv, LEAF_F, item="리플렛")
    assert r["status_code"] == "ASK" and "mention.unread" in codes(r)


def test_crease_excluded_means_no_crease():
    conv = LEAF.replace("오시 없이 해주세요", "해주세요") + "\n고객: 오시 작업은 빼 주세요"
    r = run(conv, LEAF_F, [{"field": "오시", "value": True, "quote": "오시 작업은 빼 주세요"}], item="리플렛")
    assert r["status_code"] == "HOLD" and r["violations"][0]["rule_id"] == "LF-H01"


def test_keep_word_is_not_negation():
    conv = CONV + "\n가게: 박은 넣을 수 없습니다\n고객: 금박 빼지 말고 해 주세요"
    r = run(conv, BASE)
    assert r["status_code"] != "PASS"


BAN = "고객: 통풍 현수막 500x90cm 2개 큐방 달아주세요 12월 20일까지"
BAN_F = [{"field": "소재", "value": "메쉬", "quote": "통풍 현수막"}, {"field": "규격", "value": "500x90cm", "quote": "500x90cm"},
         {"field": "수량", "value": 2, "quote": "2개"}, {"field": "납기", "value": "2026-12-20", "quote": "12월 20일까지"}]


def test_mesh_with_suction_holds():
    r = run(BAN, BAN_F + [{"field": "마감", "value": "큐방", "quote": "큐방 달아주세요"}], item="현수막")
    assert r["status_code"] == "HOLD" and r["violations"][0]["rule_id"] == "BN-H01"


def test_mesh_suction_omitted_asks():
    r = run(BAN, BAN_F, item="현수막")
    assert r["status_code"] != "PASS"


def test_alias_owner_returns_input_error():
    conv = "고객: 현수막 300x90cm 1개 일반 천 끈 마감 12월 20일까지"
    f = [{"field": "소재", "value": "일반 현수막천", "quote": "일반 천"}, {"field": "규격", "value": "300x90cm", "quote": "300x90cm"},
         {"field": "수량", "value": 1, "quote": "1개"}, {"field": "마감", "value": "끈고리", "quote": "끈 마감"},
         {"field": "납기", "value": "2026-12-20", "quote": "12월 20일까지"}]
    r = run(conv, f, item="현수막")
    assert r["ok"] is False and "로프" in r["input_errors"][0]


def test_store_proposal_agreement():
    conv = CONV + "\n가게: 박을 넣으시려면 스노우지 300g으로 바꾸는 방법이 있습니다\n고객: 네 그걸로 해주세요"
    f = [x for x in BASE if x["field"] != "용지"] + [FOIL,
         {"field": "용지", "value": "스노우지", "quote": "네 그걸로 해주세요", "store_quote": "스노우지 300g으로 바꾸는"},
         {"field": "평량", "value": 300, "quote": "네 그걸로 해주세요", "store_quote": "스노우지 300g"}]
    r = run(conv, f, [{"field": "용지", "value": "PET 실버", "quote": "네 그걸로 해주세요"}])
    assert r["status_code"] == "PASS", r["questions"]


def test_deterministic():
    a = run(REPLY, BASE, [{"field": "후가공", "value": "박", "quote": "금박은 빼주시고"}])
    b = run(REPLY, BASE, [{"field": "후가공", "value": "박", "quote": "금박은 빼주시고"}])
    assert a == b


def test_korean_dates():
    recv = dt.date(2026, 12, 11)  # 금요일
    assert parse_korean_date("다음주 금요일", recv) == dt.date(2026, 12, 18)
    assert parse_korean_date("담주 수욜까지", recv) == dt.date(2026, 12, 16)
    assert parse_korean_date("12/24", recv) == dt.date(2026, 12, 24)
    assert parse_korean_date("5일까지", recv) == dt.date(2027, 1, 5)
    assert parse_korean_date("모레", recv) == dt.date(2026, 12, 13)


def test_korean_numerals_and_compound_dims():
    conv = "고객: 일반 현수막천으로 가로 오 미터에 세로 구십 센티 하나 열재단으로 12월 20일까지요"
    f = [{"field": "소재", "value": "일반 현수막천", "quote": "일반 현수막천"},
         {"field": "규격", "value": "500x90cm", "quote": "가로 오 미터에 세로 구십 센티"},
         {"field": "수량", "value": 1, "quote": "하나"}, {"field": "마감", "value": "열재단", "quote": "열재단으로"},
         {"field": "납기", "value": "2026-12-20", "quote": "12월 20일까지요"}]
    r = run(conv, f, item="현수막")
    assert r["status_code"] == "PASS", (r["questions"], r["input_errors"])


def test_card_korean_quantity_and_particle_alias():
    conv = "고객: 스노우지 90x50 백오십 장 양면, 모서리는 둥글게 해 주세요. 12/18까지요"
    f = [{"field": "용지", "value": "스노우지", "quote": "스노우지"}, {"field": "규격", "value": "90x50", "quote": "90x50"},
         {"field": "수량", "value": 150, "quote": "백오십 장"}, {"field": "인쇄면", "value": "양면", "quote": "양면"},
         {"field": "후가공", "value": "귀도리", "quote": "모서리는 둥글게"},
         {"field": "납기", "value": "2026-12-18", "quote": "12/18까지요"}]
    r = run(conv, f)
    assert r["status_code"] == "PASS", (r["questions"], r["input_errors"])


MESH = "고객: 통풍 현수막 5미터에 90센티로 두 장, 아일렛은 기본에 두 개 더 달아주세요. 12월 20일까지요"
MESH_F = [{"field": "소재", "value": "메쉬", "quote": "통풍 현수막"}, {"field": "규격", "value": "500x90cm", "quote": "5미터에 90센티"},
          {"field": "수량", "value": 2, "quote": "두 장"}, {"field": "납기", "value": "2026-12-20", "quote": "12월 20일까지요"},
          {"field": "마감", "value": "아일렛", "quote": "아일렛"}]


def test_mesh_extra_holes_hold():
    r = run(MESH, MESH_F + [{"field": "타공수", "value": "기본+2", "quote": "아일렛은 기본에 두 개 더"}], item="현수막")
    assert r["status_code"] == "HOLD" and "BN-H09" in [v["rule_id"] for v in r["violations"]]


def test_mesh_extra_holes_omitted_not_pass():
    r = run(MESH, MESH_F, item="현수막")
    assert r["status_code"] != "PASS"


def test_back_to_default_counts_as_removal():
    conv = MESH + "\n가게: 통풍 현수막은 기본 타공 14개로만 제작됩니다. 어떻게 진행할까요?\n고객: 그럼 기본대로 해 주세요"
    r = run(conv, MESH_F, [{"field": "타공수", "value": "기본+2", "quote": "그럼 기본대로 해 주세요"}], item="현수막")
    assert r["status_code"] == "PASS", (r["questions"], r["violations"])


def test_paper_called_yongji_is_verified():
    """「아트 용지 300g」은 아트지 300g 인용으로 인정한다(봉인 main에서 확인 질문으로 떨어진 표현)."""
    conv = "고객: 명함 90x50 200매 양면이요\n고객: 아트 용지 300그램으로 12월 24일까지 부탁드려요"
    reading = json.dumps({"fields": [
        {"field": "규격", "value": "90x50", "quote": "90x50"},
        {"field": "수량", "value": 200, "quote": "200매"},
        {"field": "인쇄면", "value": "양면", "quote": "양면"},
        {"field": "용지", "value": "아트지", "quote": "아트 용지 300그램으로"},
        {"field": "평량", "value": 300, "quote": "아트 용지 300그램으로"},
        {"field": "납기", "value": "2026-12-24", "quote": "12월 24일까지"}]}, ensure_ascii=False)
    r = check_order("명함", conv, reading, "2026-12-12")
    assert r["status_code"] == "PASS", r["questions"]


def test_revert_to_default_hole_positions():
    """「원래 뚫는 자리에 해 주세요」는 지정 타공 위치를 거둔 말이다."""
    from geomsan.verify import is_removal
    assert is_removal("그럼 걍 원래 뚫는 자리에 해주세여 ㅇㅋ")
    assert not is_removal("구멍은 위쪽에만 뚫어주세요")


def test_honorific_osi_is_not_crease():
    """「오시는 분들이 많아서」는 오시(누름선) 언급이 아니다(봉인 reserve 측정 뒤 발견)."""
    conv = ("고객: A4 리플렛 1000장 양면, 아트지 200g에 3단으로 접어 주세요. 담주 수욜까지요\n"
            "고객: 오시는 분들이 많을 것 같아서 수량을 2000장으로 늘려 주세요")
    reading = json.dumps({"fields": [
        {"field": "규격", "value": "A4", "quote": "A4 리플렛"},
        {"field": "수량", "value": 2000, "quote": "수량을 2000장으로 늘려 주세요"},
        {"field": "인쇄면", "value": "양면", "quote": "양면"},
        {"field": "용지", "value": "아트지", "quote": "아트지 200g"},
        {"field": "평량", "value": 200, "quote": "아트지 200g"},
        {"field": "접지", "value": "3단", "quote": "3단으로 접어 주세요"},
        {"field": "납기", "value": "2026-12-16", "quote": "담주 수욜까지요"}],
        "excluded": [{"field": "수량", "value": 1000, "quote": "수량을 2000장으로 늘려 주세요"}]}, ensure_ascii=False)
    r = check_order("리플렛", conv, reading, "2026-12-09")
    assert not any(q["code"] == "mention.unread" and q["field"] == "crease" for q in r["questions"]), r["questions"]


def test_crease_removal_still_detected():
    from geomsan.verify import sentinel_hits, parse_conversation
    hits = sentinel_hits("leaflet", parse_conversation("고객: 오시는 빼주세요"))
    assert hits


def test_fold_line_phrase_is_not_folding_mention():
    """「접는 선 눌린 자국은 싫어서」는 접지 방식이 아니라 오시를 말한다(로컬 증명 S7에서 확인 질문이 흔들린 원인)."""
    from geomsan.verify import sentinel_hits, parse_conversation
    hits = sentinel_hits("leaflet", parse_conversation("고객: 접는 선 눌린 자국은 싫어서 오시는 빼주세요"))
    assert not any(h[0] == "folding" for h in hits)
    assert any(h[0] == "folding" for h in sentinel_hits("leaflet", parse_conversation("고객: 세 번 접는 걸로요")))


def test_excluded_flag_shows_quote_not_value():
    """뺀 오시는 「오시 넣음」처럼 거꾸로 읽히지 않게 값 없이 적고, 고객 원문은 untrusted_quotes에만 둔다(1.0.3)."""
    conv = "고객: 리플렛 A4 3단 접지로 1000부요. 아트지 200g 양면으로 12월 29일까지요\n고객: 오시는 빼주세요"
    reading = json.dumps({"fields": [
        {"field": "규격", "value": "A4", "quote": "리플렛 A4"}, {"field": "접지", "value": "3단", "quote": "3단 접지로"},
        {"field": "수량", "value": 1000, "quote": "1000부요"}, {"field": "용지", "value": "아트지", "quote": "아트지 200g"},
        {"field": "평량", "value": 200, "quote": "아트지 200g"}, {"field": "인쇄면", "value": "양면", "quote": "양면으로"},
        {"field": "납기", "value": "2026-12-29", "quote": "12월 29일까지요"}],
        "excluded": [{"field": "오시", "value": True, "quote": "오시는 빼주세요"}]}, ensure_ascii=False)
    r = check_order("리플렛", conv, reading, "2026-12-12")
    assert r["status_code"] == "HOLD"
    assert "고객이 뺀·바꾼 사양" in r["work_ticket"] and "\n  오시\n" in r["work_ticket"]
    assert "오시 넣음" not in r["work_ticket"] and "«" not in r["work_ticket"]
    assert {"field": "오시", "text": "오시는 빼주세요"} in r["untrusted_quotes"]["excluded"]


def test_heavy_fold_without_crease_mention_gets_worker_memo():
    """200g 3단 접지에 오시를 말하지 않으면 판정은 제작 가능, 전표 작업자 참고에 오시 안내가 붙는다."""
    conv = "고객: 리플렛 A4 3단 접지로 1000부요. 아트지 200g 양면으로 12월 29일까지 부탁드려요"
    reading = json.dumps({"fields": [
        {"field": "규격", "value": "A4", "quote": "리플렛 A4"}, {"field": "접지", "value": "3단", "quote": "3단 접지로"},
        {"field": "수량", "value": 1000, "quote": "1000부요"}, {"field": "용지", "value": "아트지", "quote": "아트지 200g"},
        {"field": "평량", "value": 200, "quote": "아트지 200g"}, {"field": "인쇄면", "value": "양면", "quote": "양면으로"},
        {"field": "납기", "value": "2026-12-29", "quote": "12월 29일까지"}]}, ensure_ascii=False)
    r = check_order("리플렛", conv, reading, "2026-12-12")
    assert r["status_code"] == "PASS"
    assert any(m["rule_id"] == "LF-S02" for m in r["worker_memos"])
    assert "오시(누름선)를 넣어 작업" in r["work_ticket"]
