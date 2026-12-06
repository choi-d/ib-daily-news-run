"""카탈로그(JSON) 로더 – 파일 변경 시각 기준 캐시."""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

log = logging.getLogger(__name__)
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def load(path: Path) -> dict:
    key = str(path)
    mtime = path.stat().st_mtime
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
        with path.open(encoding="utf-8") as fp:
            data = json.load(fp)
        _cache[key] = (mtime, data)
        log.info("카탈로그 로드: %s", path.name)
        return data
