"""시장 지표 수집 및 등락 계산."""
from __future__ import annotations

import bisect
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from .. import db
from . import market_sources as ms
from .http_client import FetchError, HttpClient

log = logging.getLogger(__name__)


def _shift_month(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    m += 1
    # 말일 보정
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    return date(y, m, 28)


def _value_on_or_before(dates: list[str], values: list[float], target: str) -> float | None:
    i = bisect.bisect_right(dates, target) - 1
    return values[i] if i >= 0 else None


def _pct(cur: float, base: float | None) -> float | None:
    if base in (None, 0):
        return None
    return (cur - base) / abs(base) * 100.0


def compute_stats(series: list[tuple[str, float]], today: date | None = None,
                  stale_days: int = 6) -> dict:
    """종가/전일비/1D/1W/1M 계산. series 는 날짜 오름차순."""
    if not series:
        return {"close": None, "as_of": None, "chg": None, "d1": None, "w1": None, "m1": None,
                "stale": False}
    dates = [d for d, _ in series]
    values = [v for _, v in series]
    last_d, last_v = dates[-1], values[-1]
    prev_v = values[-2] if len(values) >= 2 else None
    last_date = date.fromisoformat(last_d)
    w_base = _value_on_or_before(dates, values, (last_date - timedelta(days=7)).isoformat())
    m_base = _value_on_or_before(dates, values, _shift_month(last_date, -1).isoformat())
    # 기준일이 히스토리 시작 이전이면 계산 불가 처리
    if dates[0] > (last_date - timedelta(days=7)).isoformat():
        w_base = None
    if dates[0] > _shift_month(last_date, -1).isoformat():
        m_base = None
    today = today or date.today()
    return {
        "close": last_v,
        "as_of": last_d,
        "chg": (last_v - prev_v) if prev_v is not None else None,
        "d1": _pct(last_v, prev_v),
        "w1": _pct(last_v, w_base),
        "m1": _pct(last_v, m_base),
        "stale": (today - last_date).days > stale_days,
    }


def _fetch_one(client: HttpClient, ind: dict, cfg) -> tuple[str, str | None, list[str]]:
    """지표 1개를 소스 우선순위대로 시도. (key, 성공소스, 오류목록)"""
    errors: list[str] = []
    is_yield = ind.get("kind") == "yield"
    days = cfg["HISTORY_DAYS"]
    for src in ind.get("sources", []):
        label = ms.describe(src)
        try:
            t = src["type"]
            if t == "investing":
                series = ms.fetch_investing(client, src, days)
            elif t == "yahoo":
                series = ms.fetch_yahoo(client, src, days, is_yield)
            elif t == "naver":
                series = ms.fetch_naver(client, src, days)
            elif t == "hankyung":
                series = ms.fetch_hankyung(client, {**src, "_key": ind["key"]}, days)
            elif t == "naver_rate":
                series = ms.fetch_naver_rate(client, src, days)
            elif t == "fred":
                series = ms.fetch_fred(client, src["series"], days)
            else:
                raise FetchError(f"알 수 없는 소스 유형: {t}")
            if not series:
                raise FetchError("빈 데이터")
            db.upsert_quotes(ind["key"], series, t)
            log.info("[시세] %s ← %s (%d건, 최근 %s=%s)", ind["key"], label, len(series),
                     series[-1][0], series[-1][1])
            return ind["key"], t, errors
        except Exception as exc:  # 개별 소스 실패는 다음 소스로 폴백
            msg = f"{label}: {exc}"
            errors.append(msg)
            log.warning("[시세] %s 실패 → 폴백 (%s)", ind["key"], msg)
    return ind["key"], None, errors


def collect_market(client: HttpClient, catalog: dict, cfg) -> dict:
    """모든 지표를 병렬 수집 → DB 저장 → 그룹별 표 데이터 반환."""
    indicators = catalog["indicators"]
    source_used: dict[str, str | None] = {}
    errors: dict[str, list[str]] = {}
    workers = max(1, min(cfg["FETCH_WORKERS"], len(indicators)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="mkt") as pool:
        for key, used, errs in pool.map(lambda i: _fetch_one(client, i, cfg), indicators):
            source_used[key] = used
            if errs and not used:
                errors[key] = errs
    return build_tables(catalog, source_used, errors)


def build_tables(catalog: dict, source_used: dict | None = None, errors: dict | None = None,
                 today: date | None = None) -> dict:
    """DB 히스토리로부터 그룹별 표/차트 데이터 생성 (수집 실패 지표도 과거 값으로 표시)."""
    today = today or date.today()
    since = (today - timedelta(days=400)).isoformat()
    source_used = source_used or {}
    groups: dict[str, list[dict]] = {g["key"]: [] for g in catalog["groups"]}
    for ind in catalog["indicators"]:
        hist = db.get_history(ind["key"], since)
        row = {
            "key": ind["key"],
            "name": ind["name"],
            "decimals": ind.get("decimals", 2),
            "kind": ind.get("kind", "price"),
            "source": source_used.get(ind["key"]),
        }
        row.update(compute_stats(hist, today))
        if row["source"] is None and row.get("close") is not None:
            row["source"] = "cache"
        groups.setdefault(ind["group"], []).append(row)

    chart_cfg = catalog.get("chart", {})
    start = _shift_month(today, -int(chart_cfg.get("months", 6))).isoformat()
    chart = {k: db.get_history(k, start) for k in chart_cfg.get("keys", [])}
    return {"groups": groups, "chart": chart, "errors": errors or {}}
