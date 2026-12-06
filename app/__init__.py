"""Flask 애플리케이션 팩토리."""
from __future__ import annotations

import logging
import secrets
import threading
from logging.handlers import RotatingFileHandler

from flask import Flask, abort, jsonify, request, session

from config import Config

from . import db
from .filters import register_filters

CSP = ("default-src 'self'; "
       "style-src 'self' https://cdn.jsdelivr.net; "
       "font-src 'self' https://cdn.jsdelivr.net data:; "
       "img-src 'self' data:; script-src 'self'; connect-src 'self'; "
       "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")


def _setup_logging(app: Flask) -> None:
    log_dir = app.config["LOG_DIR"]
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(threadName)s %(name)s: %(message)s")
    root = logging.getLogger()
    if any(getattr(h, "_ibdaily", False) for h in root.handlers):
        return
    root.setLevel(app.config.get("LOG_LEVEL", "INFO"))
    fh = RotatingFileHandler(log_dir / "app.log", maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    fh._ibdaily = True  # type: ignore[attr-defined]
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    sh._ibdaily = True  # type: ignore[attr-defined]
    root.addHandler(fh)
    root.addHandler(sh)
    for noisy in ("urllib3", "apscheduler.executors", "werkzeug"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def csrf_token() -> str:
    tok = session.get("_csrf")
    if not tok:
        tok = secrets.token_urlsafe(32)
        session["_csrf"] = tok
    return tok


def create_app(config_object=Config, start_scheduler: bool = True) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object)
    _setup_logging(app)
    db.init_db(app.config["DB_PATH"])
    register_filters(app)
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.context_processor
    def _static_ctx():
        static_mode = bool(app.config.get("STATIC_SITE"))

        def asset(path: str) -> str:
            from flask import url_for
            return f"static/{path}" if static_mode else url_for("static", filename=path)
        return {"static_mode": static_mode, "asset": asset}

    @app.before_request
    def _csrf_protect():
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            sent = request.headers.get("X-CSRF-Token", "")
            if not sent or not secrets.compare_digest(sent, session.get("_csrf", "")):
                abort(403, description="CSRF 토큰이 유효하지 않습니다.")

    @app.after_request
    def _security_headers(resp):
        resp.headers.setdefault("Content-Security-Policy", CSP)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(405)
    @app.errorhandler(429)
    def _http_err(err):
        code = getattr(err, "code", 500)
        if request.path.startswith(("/api/", "/export/")):
            return jsonify(ok=False, error=getattr(err, "description", "오류")), code
        from flask import render_template
        return render_template("error.html", code=code, message=getattr(err, "description", "")), code

    @app.errorhandler(Exception)
    def _unhandled(err):
        from werkzeug.exceptions import HTTPException
        if isinstance(err, HTTPException):
            return err
        app.logger.exception("처리되지 않은 오류: %s", err)
        if request.path.startswith(("/api/", "/export/")):
            return jsonify(ok=False, error="서버 내부 오류"), 500
        from flask import render_template
        return render_template("error.html", code=500, message="서버 내부 오류가 발생했습니다."), 500

    from .routes.main import bp as main_bp
    app.register_blueprint(main_bp)

    if start_scheduler:
        from .services.scheduler import init_scheduler
        init_scheduler(app)
        if app.config.get("REFRESH_ON_STARTUP") and not app.config.get("TESTING"):
            _refresh_if_missing(app)
    return app


def _refresh_if_missing(app: Flask) -> None:
    """오늘자 스냅샷이 없으면 기동 직후 백그라운드로 1회 수집."""
    from .services.refresh import report_date_today, start_async
    today = report_date_today(app.config["TIMEZONE"])
    if db.load_snapshot(today) is None:
        logging.getLogger(__name__).info("오늘(%s) 스냅샷이 없어 기동 시 갱신을 시작합니다.", today)
        threading.Timer(2.0, lambda: start_async(app)).start()
