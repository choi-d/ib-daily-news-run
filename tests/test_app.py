import re

from app import db


def _seed(day="2026-11-19"):
    db.save_snapshot(day, {
        "report_date": day, "generated_at": day + "T07:30+09:00",
        "groups": {"us_stock": [{"key": "DJI", "name": "Dow Jones", "close": 1.0, "chg": -0.5, "d1": -1.0,
                                  "w1": None, "m1": None, "decimals": 2, "kind": "price", "source": "t"},
                                 {"key": "X", "name": "없는지표", "close": None, "decimals": 2, "kind": "price",
                                  "source": None}]},
        "chart": {"KOSPI": [["2026-10-01", 4000.0], ["2026-11-18", 4968.0]]},
        "econ": [], "diagnostics": {},
        "news": {"summary": [{"title": "<script>alert(1)</script>", "url": "https://a.com/x", "source": "s"}],
                 "major": [], "ib": {"ECM": [{"title": "유상증자", "url": "https://a.com/y", "source": "s"}]}},
    })


def test_index_empty(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Content-Security-Policy" in r.headers


def test_report_renders_and_escapes(client):
    _seed()
    r = client.get("/report/2026-11-19")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    assert "2026년 11월 19일 (목)" in html


def test_invalid_date_404(client):
    assert client.get("/report/2026-13-40").status_code == 404
    assert client.get("/report/..%2f..%2fetc").status_code == 404
    assert client.get("/export/pdf/abc").status_code == 404


def test_refresh_requires_csrf(client, monkeypatch):
    assert client.post("/api/refresh").status_code == 403
    _seed()
    page = client.get("/report/2026-11-19").get_data(as_text=True)
    token = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
    from app.services import refresh
    monkeypatch.setattr(refresh, "start_async", lambda app: True)
    r = client.post("/api/refresh", headers={"X-CSRF-Token": token})
    assert r.status_code == 202
    r2 = client.post("/api/refresh", headers={"X-CSRF-Token": token})
    assert r2.status_code == 429   # 쿨다운


def test_status(client):
    r = client.get("/api/status")
    assert r.status_code == 200 and "running" in r.get_json()
    assert r.headers["Cache-Control"] == "no-store"


def test_static_mode_renders_relative_links(app):
    _seed()
    app.config["STATIC_SITE"] = True
    html = app.test_client().get("/report/2026-11-19").get_data(as_text=True)
    assert 'href="static/css/report.css"' in html
    assert 'href="pdf/261119_IB_Daily_News_Run.pdf?v=' in html
    assert 'data-static="1"' in html
    assert "btn-refresh" not in html and "csrf-token" not in html
