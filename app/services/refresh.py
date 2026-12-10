"""일일 갱신 작업 오케스트레이션 (시세 → 경제지표 → 뉴스 → 스냅샷 저장)."""
from __future__ import annotations

import logging
import threading
import time
import traceback
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .. import db
from . import catalog as catalog_mod
from .econ import collect_econ
from .http_client import HttpClient
from .market import collect_market
from .news import collect_news

log = logging.getLogger(__name__)

_run_lock = threading.Lock()
_state_lock = threading.Lock()
_state: dict = {"running": False, "started_at": None, "finished_at": None,
                "last_error": None, "last_report_date": None, "last_duration": None}


def status() -> dict:
    with _state_lock:
        return dict(_state)


def _set(**kw) -> None:
    with _state_lock:
        _state.update(kw)


def report_date_today(tz_name: str) -> str:
    return datetime.now(ZoneInfo(tz_name)).date().isoformat()


def _previous_news(report_date: str, days: int = 2) -> list[dict]:
    """직전 보고서(최대 days개)에 실린 기사 — 같은 기사가 다음 날 다시 실리지 않게 제외용."""
    out: list[dict] = []
    try:
        for d in [x for x in db.list_snapshot_dates(10) if x < report_date][:days]:
            snap = db.load_snapshot(d)
            if not snap:
                continue
            news = snap[0].get("news") or {}
            out += (news.get("summary") or [])[:5] + (news.get("major") or [])[:5]
            for items in (news.get("ib") or {}).values():
                out += items or []
    except Exception:  # 이전 보고서 조회 실패는 수집에 영향 없음
        log.exception("이전 보고서 기사 목록 조회 실패")
    return out


def run_refresh(cfg) -> bool:
    """동기 실행. 이미 실행 중이면 False."""
    if not _run_lock.acquire(blocking=False):
        log.info("갱신 작업이 이미 실행 중이라 건너뜁니다.")
        return False
    t0 = time.monotonic()
    _set(running=True, started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), last_error=None)
    try:
        tz = ZoneInfo(cfg["TIMEZONE"])
        now_local = datetime.now(tz)
        report_date = now_local.date().isoformat()
        ind_cat = catalog_mod.load(cfg["CATALOG_DIR"] / "indicators.json")
        news_cat = catalog_mod.load(cfg["CATALOG_DIR"] / "news_sources.json")
        log.info("===== 일일 갱신 시작 (%s) =====", report_date)

        with HttpClient(timeout=cfg["HTTP_TIMEOUT"], max_bytes=cfg["HTTP_MAX_BYTES"]) as client:
            market = _safe("시세", lambda: collect_market(client, ind_cat, cfg),
                           {"groups": {}, "chart": {}, "errors": {}})
            econ, econ_err = _safe("경제지표", lambda: collect_econ(client, ind_cat, now_local.date()),
                                   ([], ["경제지표 수집 실패"]))
            previous = _previous_news(report_date)
            news = _safe("뉴스", lambda: collect_news(client, news_cat, cfg, previous=previous),
                         {"summary": [], "major": [], "ib": {}, "errors": ["뉴스 수집 실패"]})

        # 같은 날짜 기존 스냅샷이 있으면 이번에 비어버린 섹션은 기존 값 유지
        prev = db.load_snapshot(report_date)
        if prev:
            old = prev[0]
            for sec in ("summary", "major"):
                if not news.get(sec) and old.get("news", {}).get(sec):
                    news[sec] = old["news"][sec]
            for cat, items in (old.get("news", {}).get("ib") or {}).items():
                if not news.get("ib", {}).get(cat) and items:
                    news.setdefault("ib", {})[cat] = items
            if all(e.get("status") == "na" for e in econ) and old.get("econ"):
                econ = old["econ"]

        payload = {
            "report_date": report_date,
            "generated_at": now_local.isoformat(timespec="minutes"),
            "groups": market["groups"],
            "chart": market["chart"],
            "econ": econ,
            "news": news,
            "diagnostics": {
                "market_errors": market.get("errors", {}),
                "econ_errors": econ_err,
                "news_errors": news.get("errors", []),
            },
        }
        db.save_snapshot(report_date, payload)
        dur = round(time.monotonic() - t0, 1)
        n_ok = sum(1 for rows in market["groups"].values() for r in rows if r.get("close") is not None)
        log.info("===== 일일 갱신 완료: %s (%.1fs, 지표 %d개 표시) =====", report_date, dur, n_ok)
        _set(last_report_date=report_date, last_duration=dur)
        return True
    except Exception as exc:
        log.error("일일 갱신 실패: %s\n%s", exc, traceback.format_exc())
        _set(last_error=str(exc)[:300])
        return False
    finally:
        _set(running=False, finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        _run_lock.release()


def _safe(label: str, fn, default):
    try:
        return fn()
    except Exception:
        log.exception("[%s] 수집 단계 오류 (기본값으로 진행)", label)
        return default


def start_async(app) -> bool:
    """백그라운드 스레드로 갱신 시작. 이미 실행 중이면 False."""
    if status()["running"]:
        return False
    cfg = app.config

    def _target():
        with app.app_context():
            run_refresh(cfg)

    threading.Thread(target=_target, name="daily-refresh", daemon=True).start()
    return True
