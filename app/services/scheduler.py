"""APScheduler 기반 일일 자동 갱신."""
from __future__ import annotations

import atexit
import logging
import os
import threading

log = logging.getLogger(__name__)
_scheduler = None
_lock = threading.Lock()


def init_scheduler(app) -> None:
    global _scheduler
    cfg = app.config
    if not cfg.get("SCHEDULER_ENABLED", True) or cfg.get("TESTING"):
        log.info("스케줄러 비활성화")
        return
    # Flask 디버그 리로더의 부모 프로세스에서는 시작하지 않음(중복 실행 방지)
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    with _lock:
        if _scheduler is not None:
            return
        try:
            from apscheduler.schedulers.background import BackgroundScheduler
            from apscheduler.triggers.cron import CronTrigger
        except ImportError:
            log.error("APScheduler 미설치 - 자동 갱신이 동작하지 않습니다.")
            return
        from .refresh import run_refresh

        def job():
            with app.app_context():
                run_refresh(app.config)

        sched = BackgroundScheduler(timezone=cfg["TIMEZONE"], daemon=True)
        sched.add_job(job, CronTrigger(day_of_week=cfg["SCHEDULE_DAYS"], hour=cfg["SCHEDULE_HOUR"],
                                       minute=cfg["SCHEDULE_MINUTE"], timezone=cfg["TIMEZONE"]),
                      id="daily_refresh", max_instances=1, coalesce=True,
                      misfire_grace_time=3600, replace_existing=True)
        sched.start()
        _scheduler = sched
        atexit.register(lambda: sched.shutdown(wait=False))
        log.info("스케줄러 시작: %s %02d:%02d (%s)", cfg["SCHEDULE_DAYS"], cfg["SCHEDULE_HOUR"],
                 cfg["SCHEDULE_MINUTE"], cfg["TIMEZONE"])


def next_run_time() -> str | None:
    if _scheduler is None:
        return None
    job = _scheduler.get_job("daily_refresh")
    return job.next_run_time.isoformat(timespec="minutes") if job and job.next_run_time else None
