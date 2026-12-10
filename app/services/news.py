"""뉴스 / IB Deal 수집·정제·분류.

소스별로 RSS → HTML 목록 → Google News RSS(site: 검색) 순으로 폴백한다.
"""
from __future__ import annotations

import calendar
import html as htmllib
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus, urljoin, urlparse

import feedparser
from bs4 import BeautifulSoup

from .http_client import FetchError, HttpClient

log = logging.getLogger(__name__)

GOOGLE_NEWS = "https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"
_WS = re.compile(r"\s+")
_NORM = re.compile(r"[^0-9a-zA-Z가-힣]")
_SOURCE_SUFFIX = re.compile(r"\s+[-|ㅣ]\s+[^-|ㅣ]{1,30}$")


# ---------------------------------------------------------------- helpers
def safe_url(url: str | None) -> str | None:
    """http/https 만 허용 (javascript: 등 XSS 벡터 차단)."""
    if not url:
        return None
    url = url.strip()
    try:
        p = urlparse(url)
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    return url


def clean_title(title: str, strip_source: bool = False) -> str:
    t = htmllib.unescape(title or "")
    t = BeautifulSoup(t, "lxml").get_text(" ") if "<" in t else t
    t = _WS.sub(" ", t).strip()
    if strip_source:
        t = _SOURCE_SUFFIX.sub("", t).strip()
    return t[:200]


def _bigrams(title: str) -> frozenset[str]:
    s = _NORM.sub("", title.lower())
    return frozenset(s[i:i + 2] for i in range(len(s) - 1)) if len(s) > 1 else frozenset({s})


def _similar(a: frozenset, b: frozenset, threshold: float = 0.55) -> bool:
    if not a or not b:
        return False
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter) >= threshold


def dedupe(items: list[dict]) -> list[dict]:
    """유사 제목 묶기. 대표 기사에 coverage(보도 매체 수) 누적."""
    kept: list[dict] = []
    grams: list[frozenset] = []
    seen_urls: set[str] = set()
    for it in items:
        if it["url"] in seen_urls:
            continue
        g = _bigrams(it["title"])
        dup_idx = next((i for i, kg in enumerate(grams) if _similar(g, kg)), None)
        if dup_idx is not None:
            kept[dup_idx]["coverage"] = kept[dup_idx].get("coverage", 1) + 1
            continue
        seen_urls.add(it["url"])
        it.setdefault("coverage", 1)
        kept.append(it)
        grams.append(g)
    return kept


def _entry_time(entry) -> str | None:
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    if not st:
        return None
    try:
        return datetime.fromtimestamp(calendar.timegm(st), tz=timezone.utc).isoformat()
    except (OverflowError, ValueError, TypeError):
        return None


# ---------------------------------------------------------------- fetchers
def parse_rss(content: bytes, source: str, strip_source: bool = False) -> list[dict]:
    feed = feedparser.parse(content)
    out = []
    for e in feed.entries[:80]:
        url = safe_url(e.get("link"))
        title = clean_title(e.get("title", ""), strip_source)
        if not url or len(title) < 6:
            continue
        src = source
        if strip_source:  # Google News: <source> 태그에 실제 언론사명
            src_tag = e.get("source") or {}
            src = (src_tag.get("title") if isinstance(src_tag, dict) else None) or source
        out.append({"title": title, "url": url, "source": src, "published": _entry_time(e)})
    return out


def fetch_rss(client: HttpClient, url: str, source: str, strip_source: bool = False) -> list[dict]:
    items = parse_rss(client.get_bytes(url), source, strip_source)
    if not items:
        raise FetchError(f"RSS 항목 없음: {url}")
    return items


def parse_html_list(html: str, base_url: str, pattern: str, source: str, limit: int = 40) -> list[dict]:
    rx = re.compile(pattern)
    soup = BeautifulSoup(html, "lxml")
    out: list[dict] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"])
        if not rx.search(href) or href in seen:
            continue
        title = clean_title(a.get_text(" ", strip=True) or a.get("title", ""))
        if not (10 <= len(title) <= 150):
            continue
        url = safe_url(href)
        if not url:
            continue
        seen.add(href)
        out.append({"title": title, "url": url, "source": source, "published": None})
        if len(out) >= limit:
            break
    return out


def fetch_google(client: HttpClient, query: str, source: str = "Google News", when: str = "2d") -> list[dict]:
    q = quote_plus(f"{query} when:{when}")
    return fetch_rss(client, GOOGLE_NEWS.format(q=q), source, strip_source=True)


def fetch_ib_source(client: HttpClient, src: dict) -> tuple[list[dict], list[str]]:
    """IB 전문 매체 1곳: RSS → HTML → Google News."""
    errors: list[str] = []
    name = src["name"]
    for url in src.get("rss", []):
        try:
            items = fetch_rss(client, url, name)
            log.info("[뉴스] %s RSS %d건", name, len(items))
            return _tag(items, src), errors
        except Exception as exc:
            errors.append(f"{name} RSS: {exc}")
    for url in src.get("html", []):
        try:
            html = client.get_text(url)
            items = parse_html_list(html, url, src.get("link_pattern", "."), name)
            if items:
                log.info("[뉴스] %s HTML %d건", name, len(items))
                return _tag(items, src), errors
            errors.append(f"{name} HTML: 기사 링크 없음({url})")
        except Exception as exc:
            errors.append(f"{name} HTML: {exc}")
    if src.get("google"):
        try:
            items = fetch_google(client, src["google"], name)
            for it in items:  # 구글 결과는 원 매체명 유지
                it["source"] = it.get("source") or name
            log.info("[뉴스] %s Google %d건", name, len(items))
            return _tag(items, src), errors
        except Exception as exc:
            errors.append(f"{name} Google: {exc}")
    log.warning("[뉴스] %s 전체 실패: %s", name, errors)
    return [], errors


def _tag(items: list[dict], src: dict) -> list[dict]:
    for it in items:
        it["priority"] = src.get("priority", 5)
        it["ib_media"] = True
    return items


# ---------------------------------------------------------------- 분류/선정
class Classifier:
    def __init__(self, categories: list[dict]):
        self.categories = []
        for cat in categories:
            rules = []
            for kw, w in cat["keywords"].items():
                if re.fullmatch(r"[A-Za-z&]{1,4}", kw):  # 짧은 영문 약어는 단어 경계
                    rules.append((re.compile(rf"(?<![A-Za-z]){re.escape(kw)}(?![A-Za-z])"), w))
                else:
                    rules.append((re.compile(re.escape(kw), re.I), w))
            self.categories.append((cat["key"], rules))

    def classify(self, title: str) -> tuple[str | None, int]:
        scores: dict[str, int] = {}
        for key, rules in self.categories:
            s = sum(w for rx, w in rules if rx.search(title))
            if s:
                scores[key] = s
        if "수요예측" in title:
            ipo_cue = re.search(r"IPO|상장|공모주|공모가|청약", title)
            k = "IPO" if ipo_cue else "DCM"
            scores[k] = scores.get(k, 0) + 4
        if not scores:
            return None, 0
        key = max(scores, key=scores.get)
        return (key, scores[key]) if scores[key] >= 3 else (None, scores[key])


def _age_hours(it: dict, now: datetime) -> float | None:
    if not it.get("published"):
        return None
    try:
        return (now - datetime.fromisoformat(it["published"])).total_seconds() / 3600
    except ValueError:
        return None


def filter_recent(items: list[dict], hours: int, now: datetime) -> list[dict]:
    out = []
    for it in items:
        age = _age_hours(it, now)
        if age is None or -3 <= age <= hours:  # 날짜 없는 HTML 목록은 최신순으로 간주
            out.append(it)
    return out


KST = timezone(timedelta(hours=9))


def fresh_cutoff(now: datetime, hour: int) -> datetime:
    """'전일 밤' 기준 시각: 전날(KST) hour 시. 단, 이미 오늘 hour 시가 지났다면 오늘 hour 시."""
    local = now.astimezone(KST)
    cut = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    if cut > local:
        cut -= timedelta(days=1)
    return cut.astimezone(timezone.utc)


def filter_since(items: list[dict], since: datetime, now: datetime) -> list[dict]:
    """발행 시각이 since 이후인 기사만 (발행 시각을 알 수 없는 기사는 제외)."""
    max_age = (now - since).total_seconds() / 3600
    return [it for it in items
            if (age := _age_hours(it, now)) is not None and -3 <= age <= max_age]


def pick_fresh(items: list[dict], now: datetime, cutoffs: list[datetime], need: int) -> tuple[list[dict], float]:
    """가장 좁은(최신) 구간부터 시도해 need 건 이상 확보되는 첫 구간을 사용. (기사, 구간 시간)"""
    chosen: list[dict] = []
    hours = 1.0
    for since in cutoffs:
        chosen = filter_since(items, since, now)
        hours = max((now - since).total_seconds() / 3600, 1.0)
        if len(dedupe([dict(i) for i in chosen])) >= need:
            break
    return chosen, hours


_OVERSEAS = re.compile(
    r"뉴욕|나스닥|다우|S&P|월가|미국|美|미\s|연준|Fed|FOMC|파월|트럼프|백악관|유럽|ECB|유로|中|중국|日|일본|엔화|BOJ|"
    r"영국|독일|프랑스|홍콩|대만|인도|글로벌|국제유가|WTI|브렌트|달러화|DXY|엔비디아|테슬라|애플|브로드컴|퀄컴|"
    r"마이크로소프트|아마존|알파벳|메타|오픈AI|OpenAI|ADR|해외|세계")


_DOMESTIC = re.compile(r"코스피|코스닥|국내|韓|한국|원·달러|원달러|원/달러|환율|한은|금감원|금융위|기재부|국고채|서울")


def region(title: str, source: str = "") -> str:
    """해외/국내 분류: 국내 시장 키워드 우선 → 해외 키워드 → 해외 매체(Investing.com 등) → 국내."""
    if _DOMESTIC.search(title):
        return "국내"
    if _OVERSEAS.search(title) or source.startswith(("Investing.com", "TradingKey")):
        return "해외"
    return "국내"


class Seen:
    """이전 보고서에 이미 실린 기사(URL·유사 제목) — 다음 날 중복 게재 방지."""

    def __init__(self, items: list[dict] | None = None):
        items = items or []
        self.urls = {i.get("url") for i in items if i.get("url")}
        self.grams = [_bigrams(i.get("title", "")) for i in items if i.get("title")]

    def __contains__(self, it: dict) -> bool:
        if it.get("url") in self.urls:
            return True
        g = _bigrams(it["title"])
        return any(_similar(g, x) for x in self.grams)

    def drop(self, items: list[dict]) -> list[dict]:
        return [i for i in items if i not in self]


_TOPICS = [(k, re.compile(rx)) for k, rx in (
    ("us_eq", r"뉴욕증시|뉴욕마감|나스닥|다우|S&P|월가"), ("kospi", r"코스피|코스닥|국내 증시|韓증시"),
    ("fx", r"환율|원·달러|원달러|달러화|엔화|DXY"), ("rate", r"국채|금리|연준|FOMC|한은|기준금리"),
    ("oil", r"유가|WTI|브렌트"), ("crypto", r"비트코인|코인|가상자산"))]


def _topic(title: str) -> str | None:
    return next((k for k, rx in _TOPICS if rx.search(title)), None)


def _diverse(items: list[dict], n: int) -> tuple[list[dict], list[dict]]:
    """점수순 목록에서 같은 주제·유사 제목이 겹치지 않게 n건 선택 (부족하면 겹침 허용)."""
    picked: list[dict] = []
    topics: set[str] = set()
    grams: list[frozenset] = []
    for strict in (True, False):
        for it in items:
            if len(picked) >= n:
                break
            if it in picked:
                continue
            g = _bigrams(it["title"])
            t = _topic(it["title"])
            if strict and ((t and t in topics) or any(_similar(g, x, 0.35) for x in grams)):
                continue
            picked.append(it)
            grams.append(g)
            if t:
                topics.add(t)
    return picked, [i for i in items if i not in picked]


def compose_regions(items: list[dict], now: datetime, cutoffs: list[datetime],
                    quotas: dict[str, int], score) -> tuple[list[dict], list[dict]]:
    """해외/국내 비율대로 선정. 각 그룹은 최신 구간부터 필요 건수만큼 확보. (본문, 나머지)"""
    picked: list[dict] = []
    rest: list[dict] = []
    for rg, n in quotas.items():
        group = [i for i in items if region(i["title"], i.get("source", "")) == rg]
        chosen, fh = pick_fresh(group, now, cutoffs, n)
        chosen = dedupe(chosen)
        for i in chosen:
            i["region"] = rg
            i["_s"] = score(i, fh)
        chosen.sort(key=lambda i: -i["_s"])
        top, others = _diverse(chosen, n)
        picked += top
        rest += others
    short = sum(quotas.values()) - len(picked)
    rest.sort(key=lambda i: -i["_s"])
    if short > 0:  # 한쪽이 모자라면 다른 쪽에서 보충
        picked += rest[:short]
        rest = rest[short:]
    return picked, rest


def _recency(it: dict, hours: int, now: datetime) -> float:
    age = _age_hours(it, now)
    if age is None:
        return 0.35
    return max(0.0, 1.0 - age / max(hours, 1))


def _gather(client: HttpClient, jobs: list, workers: int) -> tuple[list[dict], list[str]]:
    items: list[dict] = []
    errors: list[str] = []

    def run(job):
        fn, args = job
        try:
            res = fn(client, *args)
            return (res if isinstance(res, tuple) else (res, []))
        except Exception as exc:
            return [], [f"{args[-1] if args else fn.__name__}: {exc}"]

    with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="news") as pool:
        for its, errs in pool.map(run, jobs):
            items.extend(its)
            errors.extend(errs)
    return items, errors


def collect_news(client: HttpClient, catalog: dict, cfg, now: datetime | None = None,
                 previous: list[dict] | None = None) -> dict:
    """previous: 이전 보고서에 실린 기사 목록(중복 게재 제외용)."""
    now = now or datetime.now(timezone.utc)
    seen = Seen(previous)
    kst_weekday = (now + timedelta(hours=9)).weekday()
    hours = cfg["NEWS_LOOKBACK_HOURS_WEEKEND"] if kst_weekday in (5, 6, 0) else cfg["NEWS_LOOKBACK_HOURS"]
    workers = cfg["FETCH_WORKERS"]
    errors: list[str] = []
    excl = [re.compile(x) for x in catalog.get("exclude_patterns", [])]

    def keep(items: list[dict]) -> list[dict]:
        return [i for i in items if not any(rx.search(i["title"]) for rx in excl)]

    # ---- 1) IB Deal ----
    ib_jobs = [(lambda c, s, _n: fetch_ib_source(c, s), (s, s["name"])) for s in catalog["ib_sources"]]
    ib_jobs += [(lambda c, q, _n: fetch_google(c, q, "Google News"), (q, f"Google:{q}"))
                for q in catalog.get("ib_keyword_queries", [])]
    ib_items, errs = _gather(client, ib_jobs, workers)
    errors += errs
    ib_items = dedupe(sorted(keep(filter_recent(ib_items, hours, now)),
                             key=lambda i: (-i.get("priority", 0), -_recency(i, hours, now))))
    ib_items = seen.drop(ib_items)
    clf = Classifier(catalog["ib_categories"])
    ib: dict[str, list[dict]] = {c["key"]: [] for c in catalog["ib_categories"]}
    for it in ib_items:
        cat, score = clf.classify(it["title"])
        if cat:
            it["category"] = cat
            # 최신성 우선: 최근 기사일수록 크게 가산, 관련도·매체 가중은 보조
            it["score"] = _recency(it, hours, now) * 10 + min(score, 10) * 0.3 \
                + it.get("priority", 0) * 0.1 + min(it.get("coverage", 1) - 1, 3) * 0.3
            ib[cat].append(it)
    for cat in ib:
        ib[cat].sort(key=lambda i: -i["score"])
        top, others = _diverse(ib[cat], 10)  # 같은 딜의 다른 매체 기사는 뒤로
        ib[cat] = (top + others)[:10]

    # ---- 2) 시황 Summary ----
    ms = catalog["market_sources"]
    jobs = [(lambda c, u, n: fetch_rss(c, u, n), (r["url"], r["name"])) for r in ms.get("rss", [])]
    jobs += [(lambda c, q, _n: fetch_google(c, q, "Google News", "1d"), (q, f"Google:{q}"))
             for q in ms.get("google", [])]
    mk_items, errs = _gather(client, jobs, workers)
    errors += errs
    must = ms.get("must_contain", [])
    # 당일자 또는 전일 밤(기본 18시 KST) 이후 기사만. 부족할 때만 단계적으로 범위를 넓힘.
    base = fresh_cutoff(now, cfg["NEWS_FRESH_FROM_HOUR"])
    cutoffs = [base, base - timedelta(hours=6), now - timedelta(hours=hours)]
    mk_items = seen.drop([i for i in keep(mk_items) if any(k in i["title"] for k in must)])
    quotas = {"해외": cfg["NEWS_OVERSEAS"], "국내": cfg["NEWS_DOMESTIC"]}
    summary, summary_rest = compose_regions(
        mk_items, now, cutoffs, quotas,
        lambda i, fh: _recency(i, fh, now) * 3 + min(i.get("coverage", 1), 4) * 0.3)

    # ---- 3) 주요 News ----
    mj = catalog["major_sources"]
    jobs = [(lambda c, u, n: fetch_rss(c, u, n), (r["url"], r["name"])) for r in mj.get("rss", [])]
    jobs += [(lambda c, q, _n: fetch_google(c, q, "Google News", "1d"), (q, f"Google:{q}"))
             for q in mj.get("google", [])]
    mj_items, errs = _gather(client, jobs, workers)
    errors += errs
    boost = mj.get("boost", [])
    used = [_bigrams(i["title"]) for i in summary]
    mj_items = [i for i in seen.drop(keep(mj_items))
                if not any(_similar(_bigrams(i["title"]), u) for u in used)]
    major, major_rest = compose_regions(
        mj_items, now, cutoffs, quotas,
        lambda i, fh: _recency(i, fh, now) * 3 + min(i.get("coverage", 1) - 1, 3) * 0.5
        + min(sum(1 for b in boost if b in i["title"]), 3) * 0.5)

    if errors:
        log.info("[뉴스] 일부 소스 실패 %d건 (폴백 처리됨)", len(errors))
    return {
        "summary": [_public(i) for i in (summary + summary_rest)[: cfg["NEWS_ITEMS_SUMMARY"] * 3]],
        "major": [_public(i) for i in (major + major_rest)[: cfg["NEWS_ITEMS_MAJOR"] * 3]],
        "ib": {k: [_public(i) for i in v] for k, v in ib.items()},
        "errors": errors[:50],
    }


def _public(it: dict) -> dict:
    """스냅샷 저장용 필드만 남김."""
    return {k: it.get(k) for k in ("title", "url", "source", "published", "category", "coverage", "region")}
