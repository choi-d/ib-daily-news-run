"""외부 HTTP 호출 공용 클라이언트.

- curl_cffi 가 설치돼 있으면 Chrome TLS 지문을 모사해(investing.com Cloudflare 대응) 요청하고,
  없으면 requests 로 폴백한다.
- 스레드별 세션을 만들고 close() 시 전부 닫아 소켓/메모리 누수를 막는다.
- 응답 크기 상한, 타임아웃, 재시도(지수 백오프)를 적용한다.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any

import requests

log = logging.getLogger(__name__)

try:
    from curl_cffi import requests as cffi_requests  # type: ignore

    HAS_CFFI = True
except Exception:  # pragma: no cover
    cffi_requests = None
    HAS_CFFI = False

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
BASE_HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}


class FetchError(Exception):
    """외부 데이터 조회 실패."""


class HttpStatusError(FetchError):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} ({url})")
        self.status = status


class HttpClient:
    def __init__(self, timeout: int = 15, max_bytes: int = 8 * 1024 * 1024, retries: int = 2):
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.retries = retries
        self._local = threading.local()
        self._sessions: list[Any] = []
        self._lock = threading.Lock()

    # -- 세션 관리 --
    def _session(self, impersonate: bool):
        attr = "cffi" if (impersonate and HAS_CFFI) else "req"
        sess = getattr(self._local, attr, None)
        if sess is None:
            if attr == "cffi":
                sess = cffi_requests.Session(impersonate="chrome")
            else:
                sess = requests.Session()
            sess.headers.update(BASE_HEADERS)
            setattr(self._local, attr, sess)
            with self._lock:
                self._sessions.append(sess)
        return sess

    def close(self) -> None:
        with self._lock:
            sessions, self._sessions = self._sessions, []
        for s in sessions:
            try:
                s.close()
            except Exception:  # pragma: no cover
                log.debug("세션 종료 중 오류", exc_info=True)

    def __enter__(self) -> "HttpClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- 요청 --
    def request(self, method: str, url: str, *, impersonate: bool = False, **kwargs) -> Any:
        if not url.startswith(("https://", "http://")):
            raise FetchError(f"허용되지 않은 URL 스킴: {url}")
        kwargs.setdefault("timeout", self.timeout)
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                resp = self._session(impersonate).request(method, url, **kwargs)
                status = resp.status_code
                if status >= 400:
                    raise HttpStatusError(status, url)
                if len(resp.content) > self.max_bytes:
                    raise FetchError(f"응답이 너무 큽니다({len(resp.content)} bytes)")
                return resp
            except HttpStatusError as exc:
                last_exc = exc
                if exc.status != 429 and exc.status < 500:
                    break  # 4xx 는 재시도해도 의미 없음
            except FetchError as exc:
                last_exc = exc
                break
            except Exception as exc:  # 네트워크 오류 등
                last_exc = exc
            if attempt < self.retries:
                time.sleep(0.6 * (2 ** attempt) + random.random() * 0.4)
        raise FetchError(f"{method} {url} 실패: {last_exc}")

    def get_text(self, url: str, **kwargs) -> str:
        resp = self.request("GET", url, **kwargs)
        enc = resp.encoding
        if not enc or enc.lower() in {"iso-8859-1", "ascii"}:
            # 국내 언론사 일부는 charset 미표기 → 내용으로 판별
            try:
                return resp.content.decode("utf-8")
            except UnicodeDecodeError:
                return resp.content.decode("cp949", errors="replace")
        return resp.text

    def get_json(self, url: str, **kwargs) -> Any:
        resp = self.request("GET", url, **kwargs)
        try:
            return resp.json()
        except Exception as exc:
            raise FetchError(f"JSON 파싱 실패: {url}: {exc}") from exc

    def get_bytes(self, url: str, **kwargs) -> bytes:
        return self.request("GET", url, **kwargs).content
