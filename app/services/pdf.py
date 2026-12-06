"""HTML → PDF (Playwright/Chromium headless).

- 브라우저는 요청마다 띄우고 반드시 닫는다(프로세스/메모리 누수 방지).
- 동시에 1건만 렌더링(Lock) + 최근 결과 소량 LRU 캐시.
- 렌더링 중 외부 네트워크는 웹폰트 CDN 외 전부 차단.
"""
from __future__ import annotations

import logging
import threading
from collections import OrderedDict

log = logging.getLogger(__name__)

_lock = threading.Lock()
_cache: "OrderedDict[tuple, bytes]" = OrderedDict()
_CACHE_MAX = 4
ALLOWED_PREFIXES = ("data:", "about:", "https://cdn.jsdelivr.net/")


class PdfUnavailable(Exception):
    pass


def playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


def render_pdf(html: str, cache_key: tuple | None = None, executable: str = "") -> bytes:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise PdfUnavailable("playwright 미설치") from exc

    with _lock:
        if cache_key and cache_key in _cache:
            _cache.move_to_end(cache_key)
            return _cache[cache_key]
        try:
            with sync_playwright() as p:
                launch_kw = {"headless": True}
                if executable:
                    launch_kw["executable_path"] = executable
                browser = p.chromium.launch(**launch_kw)
                try:
                    ctx = browser.new_context(java_script_enabled=False)
                    page = ctx.new_page()

                    def _guard(route):
                        url = route.request.url
                        if url.startswith(ALLOWED_PREFIXES):
                            route.continue_()
                        else:
                            route.abort()

                    page.route("**/*", _guard)
                    page.set_content(html, wait_until="load", timeout=30000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=8000)
                    except Exception:
                        log.debug("웹폰트 로딩 대기 시간 초과 → 시스템 폰트로 진행")
                    page.emulate_media(media="print")
                    pdf = page.pdf(format="A4", print_background=True, prefer_css_page_size=True,
                                   margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
                    ctx.close()
                finally:
                    browser.close()
        except PdfUnavailable:
            raise
        except Exception as exc:
            msg = str(exc)
            if "Executable doesn't exist" in msg or "playwright install" in msg:
                raise PdfUnavailable("Chromium 미설치: 'playwright install chromium' 실행 필요") from exc
            raise
        if cache_key:
            _cache[cache_key] = pdf
            while len(_cache) > _CACHE_MAX:
                _cache.popitem(last=False)
    return pdf
