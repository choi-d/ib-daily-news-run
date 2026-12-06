"""미국 주요 경제지표(발표일/실제/예측/이전).

1순위: investing.com 경제 캘린더 (실제·예측·이전 모두 제공)
2순위: FRED 시계열(실제·이전만, 예측 없음, ISM 미제공)
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from . import market_sources as ms
from .http_client import FetchError, HttpClient

log = logging.getLogger(__name__)

CAL_URL = "https://www.investing.com/economic-calendar/Service/getCalendarFilteredData"
UPCOMING_WINDOW_DAYS = 7


def _cell_text(td) -> str | None:
    if td is None:
        return None
    txt = td.get_text(" ", strip=True).replace("\xa0", " ").strip()
    return txt or None


def parse_calendar_html(html: str) -> list[dict]:
    """getCalendarFilteredData 응답의 data(HTML 테이블 행) 파싱."""
    soup = BeautifulSoup(f"<table>{html}</table>", "lxml")
    rows: list[dict] = []
    for tr in soup.find_all("tr", id=re.compile(r"^eventRowId_")):
        eid = tr["id"].split("_", 1)[1]
        dt_raw = tr.get("data-event-datetime") or ""
        try:
            d = datetime.strptime(dt_raw.strip(), "%Y/%m/%d %H:%M:%S").date()
        except ValueError:
            continue
        name_td = tr.find("td", class_="event")
        name = _cell_text(name_td)
        if not name:
            continue
        rows.append({
            "event_id": eid,
            "date": d.isoformat(),
            "name": re.sub(r"\s+", " ", name),
            "actual": _cell_text(tr.find("td", id=f"eventActual_{eid}")),
            "forecast": _cell_text(tr.find("td", id=f"eventForecast_{eid}")),
            "previous": _cell_text(tr.find("td", id=f"eventPrevious_{eid}")),
        })
    return rows


def fetch_investing_calendar(client: HttpClient, start: date, end: date) -> list[dict]:
    rows: list[dict] = []
    cur = start
    while cur <= end:  # 2주 단위로 나눠 페이지네이션 회피
        chunk_end = min(cur + timedelta(days=13), end)
        form = [
            ("country[]", "5"),          # 미국
            ("importance[]", "2"), ("importance[]", "3"),
            ("timeZone", "8"),           # 미 동부시간 기준 발표일
            ("timeFilter", "timeOnly"),
            ("currentTab", "custom"),
            ("dateFrom", cur.isoformat()),
            ("dateTo", chunk_end.isoformat()),
            ("submitFilters", "1"),
            ("limit_from", "0"),
        ]
        resp = client.request(
            "POST", CAL_URL, data=urlencode(form), impersonate=True,
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": "https://www.investing.com/economic-calendar/",
                "Origin": "https://www.investing.com",
                "Accept": "application/json, text/javascript, */*; q=0.01",
            },
        )
        try:
            payload = resp.json()
        except Exception as exc:
            raise FetchError(f"캘린더 JSON 파싱 실패: {exc}") from exc
        rows.extend(parse_calendar_html(payload.get("data") or ""))
        cur = chunk_end + timedelta(days=1)
    if not rows:
        raise FetchError("캘린더 데이터 없음")
    return rows


def pick_event(rows: list[dict], pattern: str, today: date) -> dict | None:
    """이벤트별로 '7일 이내 예정' 우선, 없으면 '가장 최근 발표' 선택."""
    rx = re.compile(pattern, re.I)
    matched = sorted((r for r in rows if rx.search(r["name"])), key=lambda r: r["date"])
    if not matched:
        return None
    t = today.isoformat()
    horizon = (today + timedelta(days=UPCOMING_WINDOW_DAYS)).isoformat()
    upcoming = [r for r in matched if r["date"] >= t and not r["actual"]]
    if upcoming and upcoming[0]["date"] <= horizon:
        return {**upcoming[0], "status": "upcoming"}
    released = [r for r in matched if r["actual"]]
    if released:
        return {**released[-1], "status": "released"}
    return {**(upcoming[0] if upcoming else matched[-1]), "status": "upcoming"}


def _fmt_fred(value: float, transform: str) -> str:
    if transform == "diff":
        return f"{value:,.0f}K"
    if transform == "level":
        return f"{value:.2f}%"
    return f"{value:.1f}%"


def level_change(series: list[tuple[str, float]]) -> dict | None:
    """정책금리처럼 계단형 시계열 → 현재값·직전값·변경일."""
    if not series:
        return None
    cur_d, cur = series[-1]
    change_d, prev = series[0][0], None
    for d, v in reversed(series):
        if v != cur:
            prev = v
            break
        change_d = d
    return {"date": change_d, "actual": cur, "previous": prev}


BOK_RATE_URL = "https://www.bok.or.kr/portal/singl/baseRate/list.do"
_KR_MD = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")


def parse_bok_base_rate(html: str) -> list[tuple[str, float]]:
    """한국은행 홈페이지 '기준금리 추이' 표 → [(변경일, 금리)] 오름차순."""
    soup = BeautifulSoup(html, "lxml")
    out: list[tuple[str, float]] = []
    for tr in soup.find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(cells) < 3:
            continue
        ym = re.fullmatch(r"(\d{4})", cells[0])
        md = _KR_MD.search(cells[1])
        rate = ms.to_float(cells[2])
        if ym and md and rate is not None and 0 <= rate < 30:
            out.append((f"{ym.group(1)}-{int(md.group(1)):02d}-{int(md.group(2)):02d}", rate))
    return sorted(set(out))


BOK_MTG_URL = "https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do"
FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}


def parse_bok_meetings(html: str, year: int) -> list[str]:
    """한국은행 '통화정책방향 결정회의 일정' 표 → 회의일 목록."""
    out = []
    for th in BeautifulSoup(html, "lxml").select("table th[scope=row]"):
        m = _KR_MD.search(th.get_text(" ", strip=True))
        if m:
            out.append(f"{year}-{int(m.group(1)):02d}-{int(m.group(2)):02d}")
    return sorted(set(out))


def parse_fomc_dates(html: str) -> list[str]:
    """연준 FOMC 일정 페이지 → 결정(회의 마지막)일 목록."""
    soup = BeautifulSoup(html, "lxml")
    out = []
    for head in soup.find_all(string=re.compile(r"(\d{4}) FOMC Meetings")):
        year = int(re.search(r"(\d{4})", head).group(1))
        panel = head.find_parent("div", class_=re.compile("panel")) or head.find_parent("div")
        if panel is None:
            continue
        panel = panel.find_parent("div", class_=re.compile("panel")) or panel
        for row in panel.select("div.fomc-meeting"):
            mon = row.select_one(".fomc-meeting__month")
            day = row.select_one(".fomc-meeting__date")
            if not mon or not day:
                continue
            mon_txt = mon.get_text(" ", strip=True).split("/")[-1].strip().lower()
            days = re.findall(r"\d{1,2}", day.get_text(" ", strip=True))
            if mon_txt not in _MONTHS or not days:
                continue
            m = _MONTHS[mon_txt]
            # "Apr/May 30-1" 처럼 월이 걸치면 마지막 월·마지막 날짜가 결정일
            out.append(f"{year}-{m:02d}-{int(days[-1]):02d}")
    return sorted(set(out))


def _next_after(dates: list[str], today: date) -> str | None:
    t = today.isoformat()
    return next((d for d in dates if d >= t), None)


def bok_policy(client: HttpClient, today: date) -> dict:
    html = client.get_text(BOK_RATE_URL, params={"dataSeCd": "01", "menuNo": "200643"})
    info = level_change(parse_bok_base_rate(html))
    if not info:
        raise FetchError("한국은행 기준금리 표를 찾지 못했습니다")
    meetings: list[str] = []
    for y in (today.year, today.year + 1):
        try:
            mh = client.get_text(BOK_MTG_URL, params={"mtgSe": "A", "menuNo": "200755", "pYear": y})
            meetings += parse_bok_meetings(mh, y)
        except FetchError as exc:
            log.info("한국은행 회의일정(%s) 조회 실패: %s", y, exc)
    return {"date": _next_after(sorted(meetings), today), "last_date": info["date"],
            "actual": f"{info['actual']:.2f}%", "forecast": None,
            "previous": f"{info['previous']:.2f}%" if info["previous"] is not None else None,
            "status": "policy", "source": "bok.or.kr"}


def fed_policy(client: HttpClient, ev: dict, rows: list[dict], today: date) -> dict:
    """현재·직전 금리: FRED(DFEDTARU) → investing 최근 결정. 다음 회의: 연준 홈페이지 → investing."""
    out = {"date": None, "last_date": None, "actual": None, "forecast": None, "previous": None,
           "status": "policy", "source": None}
    rx = re.compile(ev["investing_pattern"], re.I)
    fed_rows = sorted((r for r in rows if rx.search(r["name"])), key=lambda r: r["date"])
    try:
        info = level_change(ms.fetch_fred(client, ev["fred"]["series"], 1500))
        if info:
            out.update(last_date=info["date"], actual=f"{info['actual']:.2f}%",
                       previous=f"{info['previous']:.2f}%" if info["previous"] is not None else None,
                       source="fred")
    except Exception as exc:
        log.info("FRED 정책금리 실패 → investing 사용: %s", exc)
    if out["actual"] is None:
        done = [r for r in fed_rows if r["actual"]]
        if done:
            out.update(last_date=done[-1]["date"], actual=done[-1]["actual"],
                       previous=done[-1]["previous"], source="investing")
    try:
        out["date"] = _next_after(parse_fomc_dates(client.get_text(FOMC_URL)), today)
    except Exception as exc:
        log.info("연준 FOMC 일정 조회 실패: %s", exc)
    upcoming = [r for r in fed_rows if r["date"] >= today.isoformat() and not r["actual"]]
    if upcoming:
        out["date"] = out["date"] or upcoming[0]["date"]
        if upcoming[0]["date"] == out["date"]:
            out["forecast"] = upcoming[0]["forecast"]
    if out["actual"] is None and out["date"] is None:
        raise FetchError("미국 기준금리 데이터 없음")
    if out["source"] is None:
        out["source"] = "federalreserve.gov"
    return out


def fred_event(client: HttpClient, ev: dict) -> dict | None:
    spec = ev.get("fred")
    if not spec:
        return None
    tr = spec["transform"]
    series = ms.fetch_fred(client, spec["series"], 1500 if tr == "level" else 800)
    if tr == "level":
        info = level_change(series)
        if not info:
            return None
        return {"date": info["date"], "actual": _fmt_fred(info["actual"], tr), "forecast": None,
                "previous": _fmt_fred(info["previous"], tr) if info["previous"] is not None else None,
                "status": "released", "source": "fred"}
    if len(series) < 14:
        return None
    vals = [v for _, v in series]

    def at(i: int) -> float:
        if tr == "yoy":
            return (vals[i] / vals[i - 12] - 1) * 100
        if tr == "mom":
            return (vals[i] / vals[i - 1] - 1) * 100
        return vals[i] - vals[i - 1]  # diff (천명)

    last_d = series[-1][0]
    return {
        "date": last_d,
        "ref_month": int(last_d[5:7]),
        "actual": _fmt_fred(at(-1), tr),
        "forecast": None,
        "previous": _fmt_fred(at(-2), tr),
        "status": "released",
        "source": "fred",
    }


def collect_econ(client: HttpClient, catalog: dict, today: date | None = None) -> tuple[list[dict], list[str]]:
    today = today or date.today()
    events = catalog.get("economic_events", [])
    errors: list[str] = []
    rows: list[dict] = []
    try:
        rows = fetch_investing_calendar(client, today - timedelta(days=60), today + timedelta(days=14))
        log.info("[지표] investing 캘린더 %d건", len(rows))
    except Exception as exc:
        errors.append(f"investing 캘린더: {exc}")
        log.warning("[지표] investing 캘린더 실패 → FRED 폴백: %s", exc)

    out: list[dict] = []
    for ev in events:
        item = None
        if ev.get("policy"):
            try:
                item = bok_policy(client, today) if ev["policy"] == "bok" else fed_policy(client, ev, rows, today)
            except Exception as exc:
                errors.append(f"{ev['name']}: {exc}")
                log.warning("[지표] %s 실패: %s", ev["name"], exc)
        elif rows and ev.get("investing_pattern"):
            item = pick_event(rows, ev["investing_pattern"], today)
            if item:
                item["source"] = "investing"
        if not item and not ev.get("policy"):
            try:
                item = fred_event(client, ev)
            except Exception as exc:
                errors.append(f"FRED {ev['key']}: {exc}")
                log.warning("[지표] FRED %s 실패: %s", ev["key"], exc)
                item = None
        base = {"key": ev["key"], "name": ev["name"], "date": None, "actual": None,
                "forecast": None, "previous": None, "status": "na", "source": None}
        if item:
            base.update({k: item.get(k) for k in ("date", "actual", "forecast", "previous",
                                                    "status", "source", "ref_month", "last_date")})
        out.append(base)
    return out, errors
