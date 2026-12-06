"""관리 명령.

    python manage.py refresh          # 즉시 1회 수집(스케줄러 없이)
    python manage.py check-sources    # 모든 지표·뉴스 소스 개별 접속 점검(설치 직후 권장)
    python manage.py seed-demo        # 오프라인 데모 데이터(첨부 PDF 수치 기반) 생성
"""
from __future__ import annotations

import argparse
import random
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app import create_app, db
from app.services import catalog as catalog_mod


def cmd_refresh(app) -> int:
    from app.services.refresh import run_refresh
    with app.app_context():
        ok = run_refresh(app.config)
    print("완료" if ok else "실패 – logs/app.log 확인")
    return 0 if ok else 1


def cmd_check(app) -> int:
    from app.services import market_sources as ms
    from app.services.econ import fetch_investing_calendar
    from app.services.http_client import HttpClient
    from app.services.news import fetch_google, fetch_ib_source, fetch_rss

    cfg = app.config
    ind = catalog_mod.load(cfg["CATALOG_DIR"] / "indicators.json")
    news = catalog_mod.load(cfg["CATALOG_DIR"] / "news_sources.json")
    fails = 0
    with HttpClient(timeout=cfg["HTTP_TIMEOUT"]) as c:
        print("=== 시세 소스 ===")
        for i in ind["indicators"]:
            for s in i["sources"]:
                try:
                    t = s["type"]
                    if t == "investing":
                        ser = ms.fetch_investing(c, s, 40)
                    elif t == "yahoo":
                        ser = ms.fetch_yahoo(c, s, 40, i.get("kind") == "yield")
                    elif t == "naver":
                        ser = ms.fetch_naver(c, s, 40)
                    elif t == "hankyung":
                        ser = ms.fetch_hankyung(c, s)
                    elif t == "naver_rate":
                        ser = ms.fetch_naver_rate(c, s, 40)
                    else:
                        ser = ms.fetch_fred(c, s["series"], 40)
                    print(f"  OK   {i['name']:<12} {ms.describe(s):<55} {ser[-1][0]} {ser[-1][1]:,.4f}")
                except Exception as exc:
                    fails += 1
                    print(f"  FAIL {i['name']:<12} {ms.describe(s):<55} {str(exc)[:90]}")
        print("=== 미국 경제지표 캘린더 (investing) ===")
        try:
            rows = fetch_investing_calendar(c, date.today() - timedelta(days=10), date.today() + timedelta(days=7))
            print(f"  OK   {len(rows)}건")
        except Exception as exc:
            fails += 1
            print(f"  FAIL {exc}")
        print("=== IB 전문 매체 ===")
        for s in news["ib_sources"]:
            items, errs = fetch_ib_source(c, s)
            print(f"  {'OK  ' if items else 'FAIL'} {s['name']:<8} {len(items)}건  {'; '.join(errs)[:160]}")
            fails += 0 if items else 1
        print("=== 일반 경제 뉴스 RSS ===")
        for grp in ("market_sources", "major_sources"):
            for r in news[grp]["rss"]:
                try:
                    print(f"  OK   {r['name']:<8} {len(fetch_rss(c, r['url'], r['name']))}건 {r['url']}")
                except Exception as exc:
                    fails += 1
                    print(f"  FAIL {r['name']:<8} {r['url']} {str(exc)[:80]}")
        try:
            print(f"  OK   Google News {len(fetch_google(c, '코스피'))}건")
        except Exception as exc:
            fails += 1
            print(f"  FAIL Google News {exc}")
    print(f"\n실패 {fails}건 (지표별로 하나의 소스만 성공하면 보고서에는 정상 표시됩니다)")
    return 0


DEMO_CLOSE = {
    "DJI": 50197.78, "IXIC": 24429.89, "SPX": 7323.52, "SOX": 9652.80, "RUT": 2716.22, "VIX": 24.56,
    "KOSPI": 4968.48, "KOSPI200": 770.74, "KOSDAQ": 650.06, "KOSDAQ150": 1064.21, "KVALUEUP": 2404.11,
    "SX5E": 6151.85, "FTSE": 10551.17, "SSEC": 3587.83, "HSI": 23294.75, "HSCEI": 7836.27,
    "N225": 59024.28, "TWII": 40194.91, "KTB2Y": 3.735, "KTB3Y": 3.736, "KTB10Y": 3.975,
    "CORP_AA": 4.409, "CP91": 3.84, "UST2Y": 4.792, "UST5Y": 4.872, "UST10Y": 5.067,
    "USDKRW": 1332.46, "EURKRW": 1462.30, "JPYKRW": 8.35, "EURUSD": 1.10, "USDJPY": 159.35,
    "WTI": 83.26, "BRENT": 91.95, "NATGAS": 3.37, "GOLD": 3741.90, "COPPER": 5.67,
}


def cmd_seed_demo(app) -> int:
    from app.services.market import build_tables
    cfg = app.config
    ind = catalog_mod.load(cfg["CATALOG_DIR"] / "indicators.json")
    rnd = random.Random(42)
    today = datetime.now(ZoneInfo(cfg["TIMEZONE"])).date()
    days = [today - timedelta(days=i) for i in range(1, 230)]
    days = sorted(d for d in days if d.weekday() < 5)
    for key, last in DEMO_CLOSE.items():
        vol = 0.004 if key.startswith(("KTB", "CORP", "CP", "UST")) else 0.011
        vals = [last]
        for _ in range(len(days) - 1):
            vals.append(vals[-1] / (1 + rnd.gauss(0.0004, vol)))
        vals.reverse()
        db.upsert_quotes(key, [(d.isoformat(), round(v, 4)) for d, v in zip(days, vals)], "demo")
    with app.app_context():
        market = build_tables(ind, {k: "demo" for k in DEMO_CLOSE}, {}, today)

    def n(title, src="데모"):
        return {"title": title, "url": "https://example.com/", "source": src, "published": None}

    payload = {
        "report_date": today.isoformat(),
        "generated_at": datetime.now(ZoneInfo(cfg["TIMEZONE"])).isoformat(timespec="minutes"),
        "groups": market["groups"], "chart": market["chart"],
        "econ": [
            {"key": "CPI", "name": "소비자물가지수(CPI, YoY)", "date": "2026-12-10", "actual": None, "forecast": None, "previous": None, "status": "upcoming", "source": "demo"},
            {"key": "PPI", "name": "생산자물가지수(PPI, MoM)", "date": "2026-11-13", "actual": "1.3%", "forecast": "0.5%", "previous": "0.4%", "status": "released", "source": "demo"},
            {"key": "PCE", "name": "개인소비지출(PCE, YoY)", "date": "2026-11-25", "actual": "3.6%", "forecast": "3.6%", "previous": "3.4%", "status": "released", "source": "demo"},
            {"key": "ISM", "name": "ISM 제조업 PMI", "date": "2026-12-01", "actual": "55.5", "forecast": "54.6", "previous": "54.5", "status": "released", "source": "demo"},
            {"key": "NFP", "name": "비농업고용지수(NFP)", "date": "2026-12-04", "actual": "165K", "forecast": "65K", "previous": "29K", "status": "released", "source": "demo"},
        ],
        "news": {
            "summary": [n("코스피 0.45% 오른 5090선…코스닥 0.83% 상승"), n("삼성전자 0.10%↑ SK하이닉스 0.17%↑ 출발"),
                        n("수능날엔 주가 떨어진다?…10년치 코스피 성적표 살펴보니"), n("'9000 광풍' 코인판된 증시에 뺨 맞은 진짜 코인판"),
                        n("한달 만에 27% '폭락의 눈물'…CEO 리스크까지 겹친 엔비디아 앞날은")],
            "major": [n("수능일 주식시장 1시간 늦게 개장…정규장 오전 10시~오후 4시30분"), n("에버포스(Everforth, Inc.), 선순위 채권 발행 계획 철회 발표"),
                      n("머스크는 공화당이 참패한 후 중간선거 지출 규모를 보고 \"꽤 어리석게 느껴졌다\"고 말했다."),
                      n("한화오션, 오세아니아 선주와 3642억원 규모 VLCC 2척 수주"), n("한투 '독점 글로벌 리서치' 누적조회수 1000만회 돌파")],
            "ib": {"ECM": [n("한국투자증권, 6500억원 유상증자...발행어음·IMA 실탄 확보", "더벨")],
                   "DCM": [n("빚 줄였는데 현금 더 말랐다…SK지오센트릭 차환 압박", "딜사이트")],
                   "IPO": [n("'5G 특화망 전문기업' 유캐스트, 일반청약 돌입", "IB토마토")],
                   "M&A": [n("'F&B 큰손' 메가커피, 해태htb 품고 버거킹 겨눈다", "블로터")],
                   "부동산": [n("금융권 해외 부동산 투자 줄었지만…기한이익상실 5600억 늘어", "뉴스톰")]},
            "errors": [],
        },
        "diagnostics": {"market_errors": {}, "econ_errors": ["데모 데이터입니다 – 실제 수집 시 덮어써집니다."], "news_errors": []},
    }
    db.save_snapshot(today.isoformat(), payload)
    print(f"데모 스냅샷 생성: {today}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="IB Daily News Run 관리 명령")
    parser.add_argument("command", choices=["refresh", "check-sources", "seed-demo"])
    args = parser.parse_args()
    app = create_app(start_scheduler=False)
    return {"refresh": cmd_refresh, "check-sources": cmd_check, "seed-demo": cmd_seed_demo}[args.command](app)


if __name__ == "__main__":
    sys.exit(main())
