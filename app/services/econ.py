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
    return f"{value:.1f}%"


def fred_event(client: HttpClient, ev: dict) -> dict | None:
    spec = ev.get("fred")
    if not spec:
        return None
    series = ms.fetch_fred(client, spec["series"], 800)
    if len(series) < 14:
        return None
    vals = [v for _, v in series]
    tr = spec["transform"]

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
        rows = fetch_investing_calendar(client, today - timedelta(days=45), today + timedelta(days=14))
        log.info("[지표] investing 캘린더 %d건", len(rows))
    except Exception as exc:
        errors.append(f"investing 캘린더: {exc}")
        log.warning("[지표] investing 캘린더 실패 → FRED 폴백: %s", exc)

    out: list[dict] = []
    for ev in events:
        item = pick_event(rows, ev["investing_pattern"], today) if rows else None
        if item:
            item["source"] = "investing"
        else:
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
                                                    "status", "source", "ref_month")})
        out.append(base)
    return out, errors
