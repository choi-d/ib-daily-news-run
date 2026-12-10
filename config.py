"""애플리케이션 설정.

모든 값은 환경변수(.env)로 덮어쓸 수 있다. 비밀값(SECRET_KEY, API KEY)은
코드에 하드코딩하지 않는다.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:  # .env 로드 (선택)
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:  # pragma: no cover - python-dotenv 미설치 시 무시
    pass


def _env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _load_secret_key(data_dir: Path) -> str:
    """SECRET_KEY 를 환경변수 → data/.secret_key 파일 순으로 로드, 없으면 생성."""
    env_key = os.getenv("SECRET_KEY")
    if env_key:
        return env_key
    key_file = data_dir / ".secret_key"
    try:
        if key_file.exists():
            return key_file.read_text(encoding="utf-8").strip()
        data_dir.mkdir(parents=True, exist_ok=True)
        key = secrets.token_hex(32)
        key_file.write_text(key, encoding="utf-8")
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
        return key
    except OSError:
        return secrets.token_hex(32)


class Config:
    DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
    LOG_DIR = Path(os.getenv("LOG_DIR", BASE_DIR / "logs"))
    DB_PATH = DATA_DIR / "ib_daily.sqlite3"
    CATALOG_DIR = BASE_DIR / "app" / "catalog"

    SECRET_KEY = _load_secret_key(DATA_DIR)

    # ---- 보고서 표기 ----
    ORG_NAME = os.getenv("ORG_NAME", "IB Daily News Run")
    BRAND_MARK = os.getenv("BRAND_MARK", "CMD")
    BRAND_NAME = os.getenv("BRAND_NAME", "Capital Markets Daily")
    REPORT_TITLE = os.getenv("REPORT_TITLE", "Daily Snapshot")

    # 정적 사이트의 '수동 갱신' 버튼이 연결될 저장소 (Actions 에서는 자동 설정)
    REPO_URL = os.getenv("REPO_URL", (f"https://github.com/{os.environ['GITHUB_REPOSITORY']}"
                                      if os.getenv("GITHUB_REPOSITORY") else ""))

    # ---- 스케줄 ----
    TIMEZONE = os.getenv("TIMEZONE", "Asia/Seoul")
    SCHEDULER_ENABLED = _env_bool("SCHEDULER_ENABLED", True)
    SCHEDULE_HOUR = _env_int("SCHEDULE_HOUR", 7)
    SCHEDULE_MINUTE = _env_int("SCHEDULE_MINUTE", 30)
    SCHEDULE_DAYS = os.getenv("SCHEDULE_DAYS", "mon-sun")
    REFRESH_ON_STARTUP = _env_bool("REFRESH_ON_STARTUP", True)
    REFRESH_COOLDOWN_SEC = _env_int("REFRESH_COOLDOWN_SEC", 60)

    # ---- 외부 API ----
    HTTP_TIMEOUT = _env_int("HTTP_TIMEOUT", 15)
    HTTP_MAX_BYTES = _env_int("HTTP_MAX_BYTES", 8 * 1024 * 1024)
    FETCH_WORKERS = _env_int("FETCH_WORKERS", 8)
    HISTORY_DAYS = _env_int("HISTORY_DAYS", 220)  # 6개월 차트 + 1M 비교용

    # ---- 뉴스 ----
    NEWS_LOOKBACK_HOURS = _env_int("NEWS_LOOKBACK_HOURS", 30)
    NEWS_LOOKBACK_HOURS_WEEKEND = _env_int("NEWS_LOOKBACK_HOURS_WEEKEND", 54)  # 토·일·월
    # 시황·주요 News: 전일 이 시각(KST) 이후 기사만 사용 (당일자 + 전일 밤)
    NEWS_FRESH_FROM_HOUR = _env_int("NEWS_FRESH_FROM_HOUR", 18)
    NEWS_OVERSEAS = _env_int("NEWS_OVERSEAS", 2)    # 시황·주요 News 해외 기사 수
    NEWS_DOMESTIC = _env_int("NEWS_DOMESTIC", 3)    # 시황·주요 News 국내 기사 수
    NEWS_ITEMS_SUMMARY = NEWS_OVERSEAS + NEWS_DOMESTIC
    NEWS_ITEMS_MAJOR = NEWS_OVERSEAS + NEWS_DOMESTIC

    # ---- PDF ----
    PDF_ENGINE = os.getenv("PDF_ENGINE", "playwright")  # playwright | browser
    CHROME_EXECUTABLE = os.getenv("CHROME_EXECUTABLE", "")  # 비우면 Playwright 기본 Chromium

    # ---- 보안 ----
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", False)
    MAX_CONTENT_LENGTH = 64 * 1024
    JSON_AS_ASCII = False
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
