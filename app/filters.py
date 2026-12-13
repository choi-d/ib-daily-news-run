"""Jinja2 표시용 필터 (숫자 포맷, 등락 색상)."""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

WEEKDAYS = "월화수목금토일"


def fmt_num(v, decimals: int = 2) -> str:
    if v is None:
        return "-"
    try:
        return f"{float(v):,.{int(decimals)}f}"
    except (TypeError, ValueError):
        return "-"


def fmt_chg(v, decimals: int = 2) -> str:
    if v is None:
        return "-"
    s = f"{float(v):,.{int(decimals)}f}"
    if float(s.replace(",", "")) == 0:
        return s.lstrip("-")
    return s if v < 0 else f"+{s}"


def fmt_pct(v) -> str:
    if v is None:
        return "N/A"
    s = f"{float(v):.2f}"
    if float(s) == 0:
        return "0.00%"
    return f"{s}%" if v < 0 else f"+{s}%"


def sign_class(v) -> str:
    if v is None:
        return "flat"
    try:
        r = round(float(v), 6)
    except (TypeError, ValueError):
        return "flat"
    return "up" if r > 0 else "down" if r < 0 else "flat"


def ko_date(iso: str | None) -> str:
    if not iso:
        return ""
    d = date.fromisoformat(iso[:10])
    return f"{d.year}년 {d.month}월 {d.day}일 ({WEEKDAYS[d.weekday()]})"


def md(iso: str | None) -> str:
    if not iso:
        return "-"
    d = date.fromisoformat(iso[:10])
    return f"{d.month}/{d.day}"


def hm(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return iso


def kst(iso: str | None) -> str:
    """ISO 시각(타임존 포함) → KST 'YYYY-MM-DD HH:MM'."""
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(KST).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return iso


_ECON_NUM = re.compile(r"^\s*([+-]?)(\d[\d,]*(?:\.\d+)?)\s*([%A-Za-z]*)\s*$")


def econ_val(v, decimals: int = 3) -> str:
    """경제지표 값 표시: '3.25%' → '3.250%', '-6K' → '-6.000K', '55.4' → '55.400'. 숫자가 아니면 원문 유지."""
    if v is None or str(v).strip() == "":
        return "-"
    m = _ECON_NUM.match(str(v))
    if not m:
        return str(v)
    try:
        num = float(m.group(2).replace(",", ""))
    except ValueError:
        return str(v)
    return f"{m.group(1)}{num:,.{int(decimals)}f}{m.group(3)}"


def register_filters(app) -> None:
    app.jinja_env.filters.update(fmt_num=fmt_num, fmt_chg=fmt_chg, fmt_pct=fmt_pct,
                                 sign_class=sign_class, ko_date=ko_date, md=md, hm=hm, kst=kst, econ_val=econ_val)
