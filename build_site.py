"""정적 웹페이지 빌드 (GitHub Pages 등 '링크'로 공유하는 용도).

    python build_site.py                 # 수집 → site/ 폴더에 HTML + PDF 생성
    python build_site.py --no-refresh    # 수집 없이 저장된 데이터로만 생성

결과물 구조
    site/index.html            최신 보고서
    site/YYYY-MM-DD.html       날짜별 보고서 (최근 N일)
    site/pdf/YYMMDD_IB_Daily_News_Run.pdf
    site/static/...            CSS/JS
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from datetime import date
from pathlib import Path

from app import create_app, db

log = logging.getLogger("build_site")


def build(out: Path, refresh: bool, keep: int) -> int:
    app = create_app(start_scheduler=False)
    app.config["STATIC_SITE"] = True

    if refresh:
        from app.services.refresh import run_refresh
        with app.app_context():
            if not run_refresh(app.config):
                log.error("수집 실패 – 저장된 데이터로 계속 진행합니다.")

    removed = db.prune_snapshots(max(keep, 1) * 3)
    if removed:
        log.info("오래된 스냅샷 %d건 정리", removed)
    dates = db.list_snapshot_dates(keep)
    if not dates:
        log.error("보고서 데이터가 없습니다. 네트워크/소스 상태를 확인하세요.")
        return 1

    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "pdf").mkdir(parents=True)
    shutil.copytree(Path(app.static_folder), tmp / "static")
    (tmp / ".nojekyll").write_text("", encoding="utf-8")

    pdf_fail = 0
    with app.test_client() as c:
        for i, d in enumerate(dates):
            r = c.get(f"/report/{d}")
            if r.status_code != 200:
                log.error("HTML 생성 실패 %s (%s)", d, r.status_code)
                continue
            html = r.get_data()
            (tmp / f"{d}.html").write_bytes(html)
            if i == 0:
                (tmp / "index.html").write_bytes(html)
                snap = db.load_snapshot(d)
                (tmp / "latest.json").write_text(json.dumps(
                    {"report_date": d, "updated_at": snap[1] if snap else None}), encoding="utf-8")
            p = c.get(f"/export/pdf/{d}")
            if p.status_code == 200 and p.mimetype == "application/pdf":
                (tmp / "pdf" / f"{date.fromisoformat(d):%y%m%d}_IB_Daily_News_Run.pdf").write_bytes(p.get_data())
            else:
                pdf_fail += 1
                log.warning("PDF 생성 실패 %s (%s)", d, p.status_code)

    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    log.info("정적 사이트 생성 완료: %s (보고서 %d개, PDF 실패 %d)", out, len(dates), pdf_fail)
    return 0 if pdf_fail == 0 else 2


def main() -> int:
    ap = argparse.ArgumentParser(description="정적 웹페이지 빌드")
    ap.add_argument("--out", default="site")
    ap.add_argument("--no-refresh", action="store_true")
    ap.add_argument("--keep", type=int, default=30, help="사이트에 남길 최근 보고서 수")
    a = ap.parse_args()
    return build(Path(a.out).resolve(), not a.no_refresh, a.keep)


if __name__ == "__main__":
    sys.exit(main())
