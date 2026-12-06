"""서버 실행 진입점.

    python run.py            # 운영 모드(waitress) – 기본 127.0.0.1:5000
    python run.py --dev      # 개발 모드(Flask 내장 서버, 디버그)
"""
from __future__ import annotations

import argparse
import logging
import os

from app import create_app

app = create_app()
log = logging.getLogger("run")


def main() -> None:
    parser = argparse.ArgumentParser(description="IB Daily News Run 서버")
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "5000")))
    parser.add_argument("--dev", action="store_true", help="Flask 개발 서버(디버그)")
    args = parser.parse_args()

    if args.dev:
        app.run(host=args.host, port=args.port, debug=True, use_reloader=False, threaded=True)
        return
    try:
        from waitress import serve
    except ImportError:
        log.warning("waitress 미설치 → Flask 내장 서버로 실행합니다(운영 비권장).")
        app.run(host=args.host, port=args.port, threaded=True)
        return
    log.info("서버 시작: http://%s:%d", args.host, args.port)
    serve(app, host=args.host, port=args.port, threads=8)


if __name__ == "__main__":
    main()
