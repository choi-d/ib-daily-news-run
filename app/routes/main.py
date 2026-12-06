"""화면/API 라우트."""
from __future__ import annotations

import logging
import os
import re
import time
from datetime import date
from urllib.parse import quote

from flask import (Blueprint, Response, abort, current_app, jsonify, redirect,
                   render_template, url_for)

from .. import db
from ..services import catalog as catalog_mod
from ..services import pdf as pdf_service
from ..services import refresh as refresh_service
from ..services.chart import render_dual_axis
from ..services.scheduler import next_run_time

log = logging.getLogger(__name__)
bp = Blueprint("main", __name__)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_last_manual = {"t": 0.0}

IB_ORDER = ["ECM", "DCM", "IPO", "M&A", "부동산"]
_ROW_FIELDS = ("close", "chg", "d1", "w1", "m1", "as_of", "stale", "source", "kind", "decimals")


def _valid_date(s: str) -> str:
    if not _DATE_RE.match(s or ""):
        abort(404)
    try:
        date.fromisoformat(s)
    except ValueError:
        abort(404)
    return s


def _view_model(report_date: str) -> dict | None:
    snap = db.load_snapshot(report_date)
    if not snap:
        return None
    payload, updated_at = snap
    cfg = current_app.config
    ind_cat = catalog_mod.load(cfg["CATALOG_DIR"] / "indicators.json")
    names = {i["key"]: i["name"] for i in ind_cat["indicators"]}
    chart_svg = render_dual_axis(payload.get("chart") or {}, names)
    news = payload.get("news") or {}
    ib = news.get("ib") or {}
    ib_rows = [(k, (ib.get(k) or [None])[0]) for k in IB_ORDER]
    groups = payload.get("groups") or {}
    for rows in groups.values():  # 일부 값이 빠진 행도 안전하게 표시
        for r in rows:
            for f in _ROW_FIELDS:
                r.setdefault(f, None)
    return {
        "p": payload,
        "updated_at": updated_at,
        "groups": groups,
        "chart_svg": chart_svg,
        "summary": (news.get("summary") or [])[: cfg["NEWS_ITEMS_SUMMARY"]],
        "major": (news.get("major") or [])[: cfg["NEWS_ITEMS_MAJOR"]],
        "summary_more": (news.get("summary") or [])[cfg["NEWS_ITEMS_SUMMARY"]:],
        "major_more": (news.get("major") or [])[cfg["NEWS_ITEMS_MAJOR"]:],
        "ib_rows": ib_rows,
        "ib_all": [(k, ib.get(k) or []) for k in IB_ORDER],
        "econ": payload.get("econ") or [],
        "diag": payload.get("diagnostics") or {},
    }


@bp.get("/")
def index():
    latest = db.latest_snapshot_date()
    if latest:
        return redirect(url_for("main.report", report_date=latest))
    return render_template("empty.html", status=refresh_service.status(), next_run=next_run_time())


@bp.get("/report/<report_date>")
def report(report_date: str):
    report_date = _valid_date(report_date)
    vm = _view_model(report_date)
    if vm is None:
        abort(404, description=f"{report_date} 보고서가 없습니다.")
    return render_template("report.html", vm=vm, dates=db.list_snapshot_dates(),
                           next_run=next_run_time())


@bp.get("/export/pdf/<report_date>")
def export_pdf(report_date: str):
    report_date = _valid_date(report_date)
    vm = _view_model(report_date)
    if vm is None:
        abort(404, description="보고서가 없습니다.")
    cfg = current_app.config
    css_path = os.path.join(current_app.static_folder, "css", "report.css")
    with open(css_path, encoding="utf-8") as fp:
        inline_css = fp.read()
    html = render_template("report_pdf.html", vm=vm, inline_css=inline_css)
    try:
        pdf = pdf_service.render_pdf(html, cache_key=(report_date, vm["updated_at"]),
                                     executable=cfg.get("CHROME_EXECUTABLE", ""))
    except pdf_service.PdfUnavailable as exc:
        log.warning("서버 PDF 엔진 사용 불가 → 브라우저 인쇄로 폴백: %s", exc)
        return jsonify(ok=False, fallback="print", error=str(exc)), 503
    except Exception:
        log.exception("PDF 생성 실패")
        return jsonify(ok=False, fallback="print", error="PDF 생성 중 오류가 발생했습니다."), 500
    d = date.fromisoformat(report_date)
    filename = f"{d:%y%m%d}_IB Daily News Run.pdf"
    resp = Response(pdf, mimetype="application/pdf")
    resp.headers["Content-Disposition"] = (
        f"attachment; filename=\"{d:%y%m%d}_IB_Daily_News_Run.pdf\"; filename*=UTF-8''{quote(filename)}")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.post("/api/refresh")
def api_refresh():
    cfg = current_app.config
    now = time.monotonic()
    wait = cfg["REFRESH_COOLDOWN_SEC"] - (now - _last_manual["t"])
    if wait > 0 and _last_manual["t"]:
        return jsonify(ok=False, error=f"{int(wait)+1}초 후 다시 시도하세요."), 429
    started = refresh_service.start_async(current_app._get_current_object())
    if not started:
        return jsonify(ok=False, error="이미 갱신 중입니다."), 409
    _last_manual["t"] = now
    return jsonify(ok=True), 202


@bp.get("/api/status")
def api_status():
    st = refresh_service.status()
    st["next_run"] = next_run_time()
    st["latest_report"] = db.latest_snapshot_date()
    return jsonify(st)


@bp.get("/healthz")
def healthz():
    return jsonify(ok=True)
