"""시세 데이터 소스 어댑터.

각 함수는 (date 'YYYY-MM-DD', close float) 튜플 리스트(오름차순)를 반환하고,
실패 시 FetchError 를 던진다. 호출부(market.py)가 순서대로 폴백한다.

우선순위: investing.com → (Yahoo Finance / 네이버 증권·금리 / 한경 데이터센터 / FRED)
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
import threading
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

from bs4 import BeautifulSoup

from .. import db
from .http_client import FetchError, HttpClient

log = logging.getLogger(__name__)

Series = list[tuple[str, float]]

_NUM_RE = re.compile(r"[^0-9.\-]")


def to_float(val) -> float | None:
    """'1,234.56', '3.5%', 1234 → float. 변환 불가 시 None."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = _NUM_RE.sub("", str(val).strip())
    if s in {"", "-", ".", "-."}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _clean(series: Series) -> Series:
    """날짜 중복 제거(마지막 값 우선) + 오름차순 정렬."""
    merged = {d: c for d, c in series if c is not None}
    if not merged:
        raise FetchError("유효한 데이터가 없습니다")
    return sorted(merged.items())


# =====================================================================
# investing.com
# =====================================================================
INVESTING_WEB = "https://www.investing.com"
INVESTING_API = "https://api.investing.com/api/financialdata/historical/{pid}"
_PID_PATTERNS = (
    re.compile(r'"instrument_id"\s*:\s*"?(\d+)'),
    re.compile(r'"instrumentId"\s*:\s*"?(\d+)'),
    re.compile(r'data-pair-id="(\d+)"'),
    re.compile(r'"pair_?[iI]d"\s*:\s*"?(\d+)'),
)


def parse_investing_pair_id(html: str) -> int | None:
    """종목 페이지 HTML 에서 pair id 추출."""
    soup = BeautifulSoup(html, "lxml")
    script = soup.find("script", id="__NEXT_DATA__")
    candidates = [script.string] if script and script.string else []
    candidates.append(html)
    for text in candidates:
        for pat in _PID_PATTERNS:
            m = pat.search(text)
            if m:
                return int(m.group(1))
    return None


INVESTING_SEARCH = "https://api.investing.com/api/search/v2/search"


def pick_investing_search(payload, query: str, country: str | None = None) -> int | None:
    """검색 결과에서 지수(Index) 중 이름이 query 를 포함하는 첫 항목의 id."""
    q = query.lower()
    for item in (payload or {}).get("quotes") or []:
        desc = f"{item.get('description', '')} {item.get('symbol', '')}".lower()
        if q not in desc:
            continue
        if country and country.lower() not in str(item.get("flag", "")).lower() + \
                str(item.get("exchange", "")).lower() + desc:
            continue
        if str(item.get("type", "")).lower().startswith("ind") and str(item.get("id", "")).isdigit():
            return int(item["id"])
    return None


def investing_pair_id(client: HttpClient, src: dict) -> int:
    slug = src["slug"]
    cache_key = f"investing_pid:{slug}"
    cached = db.meta_get(cache_key)
    if cached and cached.isdigit():
        return int(cached)
    if src.get("pair_id"):
        return int(src["pair_id"])
    pid = None
    try:
        pid = parse_investing_pair_id(client.get_text(f"{INVESTING_WEB}/{slug}", impersonate=True))
    except FetchError as exc:
        if not src.get("search"):
            raise
        log.info("investing 페이지 조회 실패(%s) → 검색으로 재시도: %s", slug, exc)
    if not pid and src.get("search"):
        data = client.get_json(INVESTING_SEARCH, params={"q": src["search"]}, impersonate=True,
                               headers={"domain-id": "www", "Origin": INVESTING_WEB})
        pid = pick_investing_search(data, src["search"], src.get("search_country"))
    if not pid:
        raise FetchError(f"investing pair id 해석 실패: {slug}")
    db.meta_set(cache_key, str(pid))
    log.info("investing pair id 해석: %s → %s", slug, pid)
    return pid


def parse_investing_history(payload) -> Series:
    rows = (payload or {}).get("data") or []
    out: Series = []
    for r in rows:
        d = None
        ts = r.get("rowDateTimestamp")
        if isinstance(ts, str) and len(ts) >= 10:
            d = ts[:10]
        elif r.get("rowDate"):
            try:
                d = datetime.strptime(r["rowDate"], "%b %d, %Y").date().isoformat()
            except ValueError:
                d = None
        close = to_float(r.get("last_closeRaw", r.get("last_close")))
        if d and close is not None:
            out.append((d, close))
    return _clean(out)


def fetch_investing(client: HttpClient, src: dict, days: int) -> Series:
    pid = investing_pair_id(client, src)
    end = date.today() + timedelta(days=1)
    start = end - timedelta(days=days)
    url = INVESTING_API.format(pid=pid)
    params = {
        "start-date": start.isoformat(),
        "end-date": end.isoformat(),
        "time-frame": "Daily",
        "add-missing-rows": "false",
    }
    headers = {
        "domain-id": "www",
        "Origin": INVESTING_WEB,
        "Referer": f"{INVESTING_WEB}/{src['slug']}-historical-data",
        "Accept": "application/json, text/plain, */*",
    }
    return parse_investing_history(client.get_json(url, params=params, headers=headers, impersonate=True))


# =====================================================================
# Yahoo Finance (v8 chart API, 키 불필요)
# =====================================================================
YAHOO_HOSTS = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")


def parse_yahoo_chart(payload, is_yield: bool = False) -> Series:
    result = (((payload or {}).get("chart") or {}).get("result") or [None])[0]
    if not result:
        raise FetchError("Yahoo 응답에 결과가 없습니다")
    offset = int((result.get("meta") or {}).get("gmtoffset") or 0)
    stamps = result.get("timestamp") or []
    closes = (((result.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    out: Series = []
    for ts, c in zip(stamps, closes):
        if c is None:
            continue
        d = datetime.fromtimestamp(int(ts) + offset, tz=timezone.utc).date().isoformat()
        val = float(c)
        if is_yield and val > 25:  # 과거 Yahoo ^TNX 등 x10 표기 보정
            val /= 10
        out.append((d, val))
    return _clean(out)


def fetch_yahoo(client: HttpClient, src: dict, days: int, is_yield: bool = False) -> Series:
    rng = "1y" if days > 180 else "6mo"
    last: Exception | None = None
    for host in YAHOO_HOSTS:
        url = f"{host}/v8/finance/chart/{quote(src['symbol'], safe='')}"
        try:
            data = client.get_json(url, params={"range": rng, "interval": "1d"})
            return parse_yahoo_chart(data, is_yield)
        except FetchError as exc:
            last = exc
    raise FetchError(f"Yahoo 실패({src['symbol']}): {last}")


# =====================================================================
# 네이버 증권 (국내 지수)
# =====================================================================
NAVER_INDEX_API = "https://m.stock.naver.com/api/index/{code}/price"


def parse_naver_prices(rows) -> Series:
    out: Series = []
    for r in rows or []:
        d = (r.get("localTradedAt") or "")[:10]
        c = to_float(r.get("closePrice"))
        if d and c is not None:
            out.append((d, c))
    return out


def fetch_naver(client: HttpClient, src: dict, days: int) -> Series:
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    last: Exception | None = None
    for code in src.get("codes", []):
        try:
            out: Series = []
            for page in range(1, 6):  # 최대 300 거래일
                rows = client.get_json(
                    NAVER_INDEX_API.format(code=quote(code, safe="")),
                    params={"pageSize": 60, "page": page},
                    headers={"Referer": "https://m.stock.naver.com/"},
                )
                part = parse_naver_prices(rows)
                if not part:
                    break
                out.extend(part)
                if min(d for d, _ in part) <= cutoff:
                    break
            return _clean(out)
        except FetchError as exc:
            last = exc
    raise FetchError(f"네이버 실패({src.get('codes')}): {last}")


# =====================================================================
# 한국경제 데이터센터 (국내 금리: CP91·회사채3년 AA-·국고채)
#  - 목록 페이지 1회 조회로 여러 금리의 최신 종가/거래일 확보
#  - 종목 페이지의 '전일가'로 전일비 계산용 직전 값 보완
# =====================================================================
HK_BASE = "https://datacenter.hankyung.com/rates-bonds"
_DATE_DOT = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})")
_DEC = re.compile(r"(?<![\d.])-?\d{1,3}(?:,\d{3})*\.\d+(?![\d.])")
_hk_lock = threading.Lock()


def _iso(m: re.Match) -> str:
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def parse_hankyung_overview(html: str) -> dict[str, tuple[str, float]]:
    """목록 페이지 → {code: (거래일, 종가)}"""
    soup = BeautifulSoup(html, "lxml")
    out: dict[str, tuple[str, float]] = {}
    for a in soup.find_all("a", href=True):
        m = re.search(r"/rates-bonds/([a-z0-9]+)/?(?:[?#]|$)", a["href"])
        if not m:
            continue
        code = m.group(1)
        if code in out:
            continue
        node = a.find_parent("tr")
        if node is None:  # div 기반 레이아웃 대비: 상위 3단계까지 탐색
            node = a
            for _ in range(3):
                node = node.parent or node
                if _DATE_DOT.search(node.get_text(" ")):
                    break
        text = node.get_text(" ", strip=True)
        dm = _DATE_DOT.search(text)
        nums = [to_float(x) for x in _DEC.findall(_DATE_DOT.sub(" ", text))]
        nums = [x for x in nums if x is not None]
        if dm and nums:
            out[code] = (_iso(dm), nums[0])
    return out


def parse_hankyung_item(html: str) -> tuple[str | None, float | None]:
    """종목 페이지 → (거래일, 전일가)"""
    text = BeautifulSoup(html, "lxml").get_text(" ", strip=True)
    dm = re.search(r"거래일\s*:?\s*(\d{4})\.(\d{2})\.(\d{2})", text)
    pm = re.search(r"전일가\s*:?\s*(-?[\d,]+\.\d+)", text)
    return (_iso(dm) if dm else None), (to_float(pm.group(1)) if pm else None)


def parse_hankyung_chart(data, since: str) -> Series:
    """차트 데이터 [[YYYY-MM-DD|YYYYMMDD, o, h, l, c], ...] → [(date, close)] (since 이후)"""
    out: Series = []
    if not isinstance(data, list):
        return out
    for row in data:
        if not isinstance(row, (list, tuple)) or len(row) < 5:
            continue
        d = str(row[0]).strip()
        if len(d) == 8 and d.isdigit():
            d = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) or d < since:
            continue
        c = to_float(row[4])
        if c is not None:
            out.append((d, c))
    return out


def fetch_hankyung_history(client: HttpClient, src: dict, days: int) -> Series:
    """1W·1M 비교용 과거 일별 값 (한경 데이터센터 차트 데이터)."""
    symbol = src.get("chart_symbol") or src["code"].upper()
    since = (date.today() - timedelta(days=days)).isoformat()
    data = client.get_json(f"{HK_BASE}/data/koreaChart", params={"symbol": symbol},
                           headers={"Referer": f"{HK_BASE}/{quote(src['code'])}",
                                    "X-Requested-With": "XMLHttpRequest"})
    return parse_hankyung_chart(data, since)


def _prev_business_day(iso: str) -> str:
    d = date.fromisoformat(iso) - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def fetch_hankyung(client: HttpClient, src: dict, days: int = 0) -> Series:
    """최신값(목록 페이지)·전일값(종목 페이지)은 그대로 사용하고, 그 이전 과거값만 차트 데이터로 보완."""
    code = src["code"]
    with _hk_lock:  # 같은 수집 회차에서 목록 페이지는 1번만 요청
        cache = getattr(client, "_hk_overview", None)
        if cache is None:
            try:
                cache = parse_hankyung_overview(client.get_text(HK_BASE))
            except FetchError as exc:
                log.warning("한경 데이터센터 목록 조회 실패: %s", exc)
                cache = {}
            client._hk_overview = cache  # type: ignore[attr-defined]
    if code not in cache:
        raise FetchError(f"한경 데이터센터에 {code} 없음")
    d, close = cache[code]
    out: Series = [(d, close)]
    try:
        item_d, prev = parse_hankyung_item(client.get_text(f"{HK_BASE}/{quote(code)}"))
        if prev is not None and (item_d in (None, d)):
            # 이미 DB에 직전 영업일 실제값이 있으면 그 값을 우선(덮어쓰지 않음)
            prev_day = _prev_business_day(d)
            have = db.get_history(src.get("_key", ""), prev_day, prev_day) if src.get("_key") else []
            if not have:
                out.insert(0, (prev_day, prev))
    except FetchError as exc:
        log.info("한경 %s 전일가 조회 실패(종가만 사용): %s", code, exc)
    if days > 0:
        try:
            first = min(x[0] for x in out)
            hist = [x for x in fetch_hankyung_history(client, src, days) if x[0] < first]
            out = hist + out
        except Exception as exc:  # 과거값 보완 실패는 최신값 수집에 영향 없음
            log.info("한경 %s 과거값 조회 실패: %s", code, exc)
    return _clean(out)


# =====================================================================
# 네이버 금융 시장금리 (회사채3년 AA-, 국고채3년, CD91 등 일별 시세)
# =====================================================================
NAVER_RATE_URL = "https://finance.naver.com/marketindex/interestDailyQuote.naver"


def parse_naver_rate(html: str) -> Series:
    soup = BeautifulSoup(html, "lxml")
    out: Series = []
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 2:
            continue
        dm = _DATE_DOT.search(tds[0].get_text(strip=True))
        v = to_float(tds[1].get_text(strip=True))
        if dm and v is not None:
            out.append((_iso(dm), v))
    return out


def fetch_naver_rate(client: HttpClient, src: dict, days: int) -> Series:
    cutoff = (date.today() - timedelta(days=min(days, 60))).isoformat()
    out: Series = []
    for page in range(1, 8):
        part = parse_naver_rate(client.get_text(
            NAVER_RATE_URL, params={"marketindexCd": src["code"], "page": page},
            headers={"Referer": "https://finance.naver.com/marketindex/"}))
        if not part:
            break
        out.extend(part)
        if min(d for d, _ in part) <= cutoff:
            break
    return _clean(out)


# =====================================================================
# FRED (CSV 다운로드, 키 불필요)
# =====================================================================
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"


def parse_fred_csv(text: str) -> Series:
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header or len(header) < 2:
        raise FetchError("FRED CSV 형식 오류")
    out: Series = []
    for row in reader:
        if len(row) < 2:
            continue
        v = to_float(row[1]) if row[1] != "." else None
        if v is not None and re.match(r"\d{4}-\d{2}-\d{2}$", row[0]):
            out.append((row[0], v))
    return _clean(out)


def fetch_fred(client: HttpClient, series_id: str, days: int) -> Series:
    start = date.today() - timedelta(days=days)
    text = client.get_text(FRED_CSV, params={"id": series_id, "cosd": start.isoformat()})
    return parse_fred_csv(text)


def describe(src: dict) -> str:
    t = src.get("type")
    detail = src.get("slug") or src.get("symbol") or src.get("series") or src.get("code") or \
        json.dumps(src.get("codes"), ensure_ascii=False)
    return f"{t}:{detail}"
