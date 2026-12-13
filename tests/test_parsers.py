from datetime import date

import pytest

from app.services import market_sources as ms
from app.services.econ import parse_calendar_html, pick_event
from app.services.http_client import FetchError
from app.services.market import compute_stats
from app.services.news import (Classifier, clean_title, dedupe, parse_html_list, parse_rss,
                               safe_url)
from app.filters import fmt_chg, fmt_num, fmt_pct, sign_class


def test_to_float():
    assert ms.to_float("1,234.56") == 1234.56
    assert ms.to_float("3.5%") == 3.5
    assert ms.to_float("-") is None
    assert ms.to_float(None) is None
    assert ms.to_float(7) == 7.0


def test_investing_history():
    payload = {"data": [
        {"rowDate": "Nov 18, 2026", "rowDateTimestamp": "2026-11-18T00:00:00Z", "last_closeRaw": 50197.78},
        {"rowDate": "Nov 17, 2026", "last_close": "50,759.42"},
    ]}
    s = ms.parse_investing_history(payload)
    assert s == [("2026-11-17", 50759.42), ("2026-11-18", 50197.78)]
    with pytest.raises(FetchError):
        ms.parse_investing_history({"data": []})


def test_investing_pair_id():
    html = '<html><script id="__NEXT_DATA__">{"x":{"instrument_id":"169"}}</script></html>'
    assert ms.parse_investing_pair_id(html) == 169
    assert ms.parse_investing_pair_id('<div data-pair-id="8849"></div>') == 8849
    assert ms.parse_investing_pair_id("<html></html>") is None


def test_yahoo_chart_and_yield_fix():
    payload = {"chart": {"result": [{
        "meta": {"gmtoffset": -18000},
        "timestamp": [1763485200, 1763571600],
        "indicators": {"quote": [{"close": [45.1, None]}]}}]}}
    s = ms.parse_yahoo_chart(payload, is_yield=True)
    assert len(s) == 1 and abs(s[0][1] - 4.51) < 1e-9


def test_naver():
    rows = [{"localTradedAt": "2026-11-18", "closePrice": "4,968.48"}, {"localTradedAt": "", "closePrice": "1"}]
    assert ms.parse_naver_prices(rows) == [("2026-11-18", 4968.48)]


def test_hankyung_overview_and_item():
    html = """<table><tr><td><a href="/rates-bonds/cp91">CP91일물</a></td><td>3.92</td><td>0.01</td>
      <td>+0.26%</td><td>2026.12.04</td></tr>
      <tr><td><a href="/rates-bonds/krc3y">회사채3년</a></td><td>4.41</td><td>-0.02</td><td>2026.12.04</td></tr></table>"""
    ov = ms.parse_hankyung_overview(html)
    assert ov["cp91"] == ("2026-12-04", 3.92) and ov["krc3y"] == ("2026-12-04", 4.41)
    item = "<div>거래일 2026.12.04</div><dl><dt>전일가</dt><dd>3.91</dd></dl>"
    assert ms.parse_hankyung_item(item) == ("2026-12-04", 3.91)
    assert ms._prev_business_day("2026-12-07") == "2026-12-04"


def test_naver_rate():
    html = """<table><tr><th>날짜</th></tr><tr><td class="date">2026.12.04</td><td class="num">4.41</td></tr>
      <tr><td class="date">2026.12.03</td><td class="num">4.43</td></tr></table>"""
    assert ms.parse_naver_rate(html) == [("2026-12-04", 4.41), ("2026-12-03", 4.43)]


def test_fred_csv():
    text = "observation_date,DGS2\n2026-11-17,4.80\n2026-11-18,.\n2026-11-19,4.79\n"
    assert ms.parse_fred_csv(text) == [("2026-11-17", 4.8), ("2026-11-19", 4.79)]


def test_compute_stats():
    series = [("2026-10-17", 100.0), ("2026-11-10", 110.0), ("2026-11-11", 108.0),
              ("2026-11-17", 120.0), ("2026-11-18", 126.0)]
    st = compute_stats(series, today=date(2026, 11, 19))
    assert st["close"] == 126.0
    assert st["chg"] == 6.0
    assert round(st["d1"], 4) == 5.0
    assert round(st["w1"], 4) == round((126 / 108 - 1) * 100, 4)
    assert round(st["m1"], 4) == 26.0
    assert st["stale"] is False
    assert compute_stats([("2026-11-18", 1.0)])["w1"] is None
    empty = compute_stats([])
    assert empty["close"] is None and empty["chg"] is None and empty["m1"] is None


def test_calendar_parse_and_pick():
    html = """
    <tr id="eventRowId_1" data-event-datetime="2026/12/10 08:30:00"><td class="event"><a> CPI (YoY)  (Nov)</a></td>
      <td id="eventActual_1">&nbsp;</td><td id="eventForecast_1"></td><td id="eventPrevious_1">3.0%</td></tr>
    <tr id="eventRowId_2" data-event-datetime="2026/11/13 08:30:00"><td class="event">CPI (YoY) (Oct)</td>
      <td id="eventActual_2">3.0%</td><td id="eventForecast_2">2.9%</td><td id="eventPrevious_2">2.8%</td></tr>
    <tr id="eventRowId_3" data-event-datetime="2026/11/13 08:30:00"><td class="event">Core CPI (YoY) (Oct)</td>
      <td id="eventActual_3">3.1%</td><td id="eventForecast_3"></td><td id="eventPrevious_3"></td></tr>
    """
    rows = parse_calendar_html(html)
    assert len(rows) == 3 and rows[0]["actual"] is None
    ev = pick_event(rows, r"^CPI \(YoY\)", date(2026, 12, 6))
    assert ev["status"] == "upcoming" and ev["date"] == "2026-12-10"
    ev2 = pick_event(rows, r"^CPI \(YoY\)", date(2026, 11, 20))
    assert ev2["status"] == "released" and ev2["actual"] == "3.0%"


def test_safe_url_blocks_js():
    assert safe_url("javascript:alert(1)") is None
    assert safe_url("data:text/html,x") is None
    assert safe_url("https://www.thebell.co.kr/a") == "https://www.thebell.co.kr/a"


def test_clean_title():
    assert clean_title("코스피 상승 &amp; 마감 - 연합뉴스", strip_source=True) == "코스피 상승 & 마감"
    assert clean_title("<b>굵게</b> 제목") == "굵게 제목"


def test_rss_parse():
    xml = b"""<?xml version="1.0"?><rss><channel>
      <item><title>Hello title one</title><link>https://a.com/1</link><pubDate>Thu, 19 Nov 2026 01:00:00 GMT</pubDate></item>
      <item><title>bad link item</title><link>javascript:alert(1)</link></item>
    </channel></rss>"""
    items = parse_rss(xml, "src")
    assert len(items) == 1 and items[0]["published"].startswith("2026-11-19")


def test_html_list():
    html = '<a href="/news/articleView.html?idxno=1">한국투자증권, 6500억원 유상증자 결정</a><a href="/about">회사 소개 페이지입니다만</a>'
    items = parse_html_list(html, "https://www.bloter.net/", r"articleView\.html\?idxno=", "블로터")
    assert len(items) == 1 and items[0]["url"].startswith("https://www.bloter.net/news/")


def test_classifier():
    cats = [
        {"key": "ECM", "keywords": {"유상증자": 5, "CB": 2}},
        {"key": "DCM", "keywords": {"회사채": 5, "차환": 4}},
        {"key": "IPO", "keywords": {"IPO": 5, "청약": 4}},
        {"key": "M&A", "keywords": {"인수": 4, "품고": 3}},
        {"key": "부동산", "keywords": {"부동산": 5, "PF": 5}},
    ]
    c = Classifier(cats)
    assert c.classify("한국투자증권, 6500억원 유상증자...발행어음·IMA 실탄 확보")[0] == "ECM"
    assert c.classify("빚 줄였는데 현금 더 말랐다…SK지오센트릭 차환 압박")[0] == "DCM"
    assert c.classify("'5G 특화망 전문기업' 유캐스트, 일반청약 돌입")[0] == "IPO"
    assert c.classify("메가커피, 해태htb 품고 버거킹 인수 겨눈다")[0] == "M&A"
    assert c.classify("금융권 해외 부동산 투자 줄었지만")[0] == "부동산"
    assert c.classify("KCB 신용평가 서비스 개편")[0] is None   # 약어 단어경계
    assert c.classify("LG CNS 수요예측 흥행, 상장 순항")[0] == "IPO"
    assert c.classify("SK 회사채 수요예측 흥행")[0] == "DCM"


def test_dedupe_counts_coverage():
    items = [{"title": "코스피 0.45% 오른 5090선 마감", "url": "u1"},
             {"title": "코스피, 0.45% 오른 5090선에 마감", "url": "u2"},
             {"title": "한화오션 VLCC 2척 수주", "url": "u3"}]
    out = dedupe(items)
    assert len(out) == 2 and out[0]["coverage"] == 2


def test_filters():
    assert fmt_num(50197.784, 2) == "50,197.78"
    assert fmt_chg(-561.64) == "-561.64" and fmt_chg(9.9) == "+9.90" and fmt_chg(-0.001) == "0.00"
    assert fmt_pct(None) == "N/A" and fmt_pct(0.42) == "+0.42%"
    assert sign_class(-1) == "down" and sign_class(0) == "flat" and sign_class(None) == "flat"


def test_investing_search_pick():
    payload = {"quotes": [
        {"id": 1, "description": "KODEX Korea Value-up ETF", "type": "ETF", "flag": "South_Korea"},
        {"id": 1234, "description": "Korea Value-up", "type": "Index", "flag": "South_Korea"},
    ]}
    assert ms.pick_investing_search(payload, "Value-up", "Korea") == 1234
    assert ms.pick_investing_search(payload, "Nothing") is None


def test_bok_base_rate_and_level_change():
    from app.services.econ import level_change, parse_bok_base_rate
    html = """<table><tr><th>연도</th></tr>
      <tr><td>2026</td><td>08월 27일</td><td>3.00</td></tr>
      <tr><td>2026</td><td>07월 16일</td><td>2.75</td></tr>
      <tr><td>2025</td><td>05월 29일</td><td>2.50</td></tr></table>"""
    rows = parse_bok_base_rate(html)
    assert rows[-1] == ("2026-08-27", 3.0)
    info = level_change(rows)
    assert info == {"date": "2026-08-27", "actual": 3.0, "previous": 2.75}
    daily = [("2026-10-28", 4.25), ("2026-10-29", 4.0), ("2026-10-30", 4.0)]
    assert level_change(daily) == {"date": "2026-10-29", "actual": 4.0, "previous": 4.25}


def test_fomc_and_bok_schedule():
    from app.services.econ import _next_after, parse_bok_meetings, parse_fomc_dates
    html = """<div class="panel panel-default"><div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>
      <div class="row fomc-meeting"><div class="fomc-meeting__month col-xs-5"><strong>October</strong></div>
        <div class="fomc-meeting__date col-xs-4">27-28</div></div>
      <div class="fomc-meeting--shaded row fomc-meeting"><div class="fomc-meeting--shaded fomc-meeting__month"><strong>December</strong></div>
        <div class="fomc-meeting__date">8-9*</div></div></div>
      <div class="panel panel-default"><div class="panel-heading"><h4><a>2027 FOMC Meetings</a></h4></div>
      <div class="row fomc-meeting"><div class="fomc-meeting__month"><strong>Apr/May</strong></div>
        <div class="fomc-meeting__date">30-1</div></div></div>"""
    dates = parse_fomc_dates(html)
    assert dates == ["2026-10-28", "2026-12-09", "2027-05-01"]
    assert _next_after(dates, date(2026, 12, 7)) == "2026-12-09"
    bok = """<table id="tableId"><tbody><tr><th scope="row">10월 22일(목)</th><td></td></tr>
      <tr><th scope="row">11월 26일(목)</th><td></td></tr></tbody></table>"""
    assert parse_bok_meetings(bok, 2026) == ["2026-10-22", "2026-11-26"]
    assert _next_after(parse_bok_meetings(bok, 2026), date(2026, 12, 7)) is None


def test_fresh_news_window():
    from datetime import datetime, timedelta, timezone
    from app.services.news import fresh_cutoff, filter_since, pick_fresh
    now = datetime(2026, 12, 8, 22, 10, tzinfo=timezone.utc)          # KST 12/9 07:10
    cut = fresh_cutoff(now, 18)
    assert cut == datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)     # KST 12/8 18:00
    mk = lambda t, h: {"title": t, "url": f"https://x/{t}", "source": "s",
                       "published": (now - timedelta(hours=h)).isoformat() if h is not None else None}
    items = [mk("밤사이 뉴욕증시 마감 기사", 1), mk("전일 오후 코스피 마감 기사", 15), mk("날짜 없는 기사", None)]
    got = [i["title"] for i in filter_since(items, cut, now)]
    assert got == ["밤사이 뉴욕증시 마감 기사"]
    # 부족하면 다음 구간으로 확장
    chosen, _ = pick_fresh(items, now, [cut, now - timedelta(hours=30)], need=2)
    assert len(chosen) == 2


def test_hankyung_chart_history():
    data = [["2026-11-07", 3.8, 3.8, 3.8, 3.8], ["20261110", 3.81, 3.81, 3.81, 3.81],
            ["2026-12-02", 3.9, 3.9, 3.9, "3.90"], ["bad", 1, 1, 1, 1], ["2026-12-03", 1, 1]]
    assert ms.parse_hankyung_chart(data, "2026-11-08") == [("2026-11-10", 3.81), ("2026-12-02", 3.9)]
    assert ms.parse_hankyung_chart({"x": 1}, "2026-01-01") == []


def test_region_seen_and_compose():
    from datetime import datetime, timedelta, timezone
    from app.services.news import region, Seen, compose_regions
    assert region("뉴욕증시, 기술주 강세에 상승 마감") == "해외"
    assert region("코스피, 기관 매수에 5350선 마감") == "국내"
    assert region("[마켓뷰] 코스피, 美증시 급락에 약세 전망") == "국내"
    assert region("실적 발표: Comtech 매출 부진", "Investing.com 한국어") == "해외"
    now = datetime(2026, 12, 10, 22, 10, tzinfo=timezone.utc)
    mk = lambda t, h, u=None: {"title": t, "url": u or f"https://x/{abs(hash(t))}", "source": "s",
                               "published": (now - timedelta(hours=h)).isoformat()}
    prev = [mk("SK, 회사채에 1.6조 뭉칫돈…단기차입 부담 덜어", 30, "https://ib/1")]
    seen = Seen(prev)
    assert mk("다른 제목", 1, "https://ib/1") in seen
    assert mk("SK, 회사채에 1.6조 뭉칫돈…단기차입 부담 덜어", 1) in seen
    assert mk("롯데, 공모채 수요예측 흥행", 1) not in seen
    items = [mk("뉴욕증시 3% 급락 마감", 1), mk("[뉴욕마감] 나스닥 3.03% 하락", 1.2),
             mk("국제유가 2% 하락…WTI 70달러", 2), mk("엔비디아 5% 급락", 3),
             mk("코스피 5350 마감", 6), mk("원·달러 환율 1.3원 상승 마감", 7), mk("코스닥 외국인 순매수", 8),
             mk("국고채 금리 일제히 상승", 9)]
    cut = [now - timedelta(hours=13), now - timedelta(hours=30)]
    picked, rest = compose_regions(items, now, cut, {"해외": 2, "국내": 3}, lambda i, fh: -float(i["published"][11:13]))
    regions = [i["region"] for i in picked]
    assert regions == ["해외", "해외", "국내", "국내", "국내"]
    # 같은 주제(뉴욕증시)는 해외 2건에 중복되지 않음
    assert sum(1 for i in picked[:2] if "뉴욕" in i["title"] or "나스닥" in i["title"]) == 1


def test_econ_val_three_decimals():
    from app.filters import econ_val
    assert econ_val("3.25%") == "3.250%"
    assert econ_val("-6K") == "-6.000K"
    assert econ_val("55.4") == "55.400"
    assert econ_val("1,234.5K") == "1,234.500K"
    assert econ_val(None) == "-"
    assert econ_val("N/A") == "N/A"
