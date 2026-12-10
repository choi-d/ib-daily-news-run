# IB Daily News Run (Daily Snapshot 자동화 웹페이지)

매일 아침 **시장 지표 · 미국 경제지표 · 시황/주요 뉴스 · IB Deal Update** 를 자동 수집해
기존 「IB Daily News Run」 PDF 와 동일한 A4 1페이지 레이아웃으로 보여주고, **PDF 로 다운로드**하는 Flask 프로젝트입니다.

두 가지 방식으로 쓸 수 있습니다.
- **웹페이지 링크(권장):** GitHub Actions 가 매일 07:30 에 수집 → 정적 페이지를 빌드 → GitHub Pages 에 게시. `https://<계정>.github.io/<저장소>/` 링크만 공유하면 됩니다. (서버·PC 상시 구동 불필요)
- **로컬 실행:** `python run.py` 로 PC 에서 Flask 서버 실행 (수동 갱신 버튼 사용 가능)

---

## 1. 주요 기능

| 기능 | 설명 |
|---|---|
| 자동 갱신 | 매일 07:30(KST) 자동 수집 (APScheduler, `.env` 로 시각 변경). 앱 기동 시 오늘자 보고서가 없으면 즉시 1회 수집 |
| 수동 갱신 | 상단 **[지금 갱신]** 버튼 (CSRF 보호 + 60초 쿨다운) |
| 시장 지표 36종 | 종가 / 전일비 / 1D / 1W / **1M**(원본 PDF의 N/A 를 실제 계산) |
| 국내 증시 차트 | KOSPI·KOSDAQ 6개월 이중축 라인 차트(서버 SVG – 화면/PDF 동일) |
| 미국 경제지표 | CPI·PPI·PCE·ISM·NFP 의 발표일/실제/예측/이전, 7일 이내 예정 발표는 Upcoming 표시 |
| 뉴스 | 시황 Summary·주요 News 각 5건 = **해외 2 + 국내 3** (같은 주제 중복 배제) — **당일자·전일 18시(KST) 이후 기사만** 사용(부족할 때만 범위 확대), **직전 2개 보고서에 실린 기사는 제외**, 최신성 우선 정렬 |
| IB Deal Update | 더벨·IB토마토·딜사이트·블로터·벤처스퀘어·뉴스톰 + 키워드 검색 → ECM/DCM/IPO/M&A/부동산 자동 분류 |
| PDF 다운로드 | 서버(Playwright/Chromium)에서 A4 PDF 생성 → `YYMMDD_IB Daily News Run.pdf`. 엔진이 없으면 브라우저 인쇄로 자동 폴백 |
| 보고서 보관 | 날짜별 스냅샷 저장, 상단 날짜 선택으로 과거 보고서 열람/재다운로드 |
| 진단 패널 | 소스별 실패/폴백 내역을 화면 하단에서 확인 |

---

## 2. 폴더 구조 (Flask)

```
ib_daily_news/
├── run.py                  # 서버 실행 (waitress 운영 / --dev 개발)
├── manage.py               # refresh / check-sources / seed-demo
├── build_site.py           # 정적 웹페이지(+PDF) 빌드 → site/
├── .github/workflows/daily.yml  # 매일 07:30 자동 수집·GitHub Pages 게시
├── config.py               # 설정 (환경변수 .env 로 덮어쓰기)
├── requirements.txt
├── .env.example
├── setup_windows.bat  run_windows.bat  run.sh
├── app/
│   ├── __init__.py         # 앱 팩토리, 로깅, 보안헤더, CSRF, 에러핸들러
│   ├── db.py               # SQLite (시세 히스토리 / 일자별 스냅샷 / 캐시)
│   ├── filters.py          # 숫자·등락 표시 필터
│   ├── catalog/
│   │   ├── indicators.json     # ★ 지표·소스 우선순위 정의 (코드 수정 없이 편집 가능)
│   │   └── news_sources.json   # ★ 뉴스 소스·IB 분류 키워드 정의
│   ├── routes/main.py      # 화면 / API / PDF
│   ├── services/
│   │   ├── http_client.py  # 공용 HTTP (curl_cffi 브라우저 지문, 재시도, 크기제한)
│   │   ├── market_sources.py  # investing / Yahoo / 네이버 / 한경 데이터센터 / FRED 어댑터
│   │   ├── market.py       # 병렬 수집 + 1D/1W/1M 계산
│   │   ├── econ.py         # 미국 경제지표 캘린더
│   │   ├── news.py         # 뉴스 수집·중복제거·IB 분류
│   │   ├── chart.py        # SVG 차트
│   │   ├── pdf.py          # Playwright PDF
│   │   ├── refresh.py      # 일일 갱신 오케스트레이션
│   │   └── scheduler.py    # 자동 갱신 스케줄
│   ├── templates/          # base / report / report_pdf / _sheet / _table / empty / error
│   └── static/css, js
├── data/                   # SQLite DB, secret key (자동 생성)
├── logs/                   # app.log (5MB × 5 로테이션)
└── tests/                  # pytest (파서·계산·보안 테스트)
```

---

## 3. 설치 & 실행

**필요:** Python 3.10 이상, 인터넷 연결

### Windows
1. `setup_windows.bat` 더블클릭 (가상환경 + 패키지 + PDF용 Chromium 설치)
2. `run_windows.bat` 실행 → 브라우저에서 http://127.0.0.1:5000

### macOS / Linux
```bash
./run.sh            # 최초 실행 시 자동 설치
```

### 수동 설치
```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
copy .env.example .env          # macOS/Linux: cp
python run.py                   # http://127.0.0.1:5000
```

### 설치 직후 꼭 한 번: 소스 접속 점검
```bash
python manage.py check-sources
```
지표·뉴스 소스를 **하나씩** 호출해 OK/FAIL 과 최신값을 출력합니다. 지표별로 소스 하나만 OK 면 보고서는 정상입니다.
(사내망 방화벽 등으로 특정 사이트가 막혀 있는지 여기서 바로 확인할 수 있습니다.)

### 기타 명령
```bash
python manage.py refresh     # 지금 즉시 1회 수집 (스케줄러와 별개)
python manage.py seed-demo   # 인터넷 없이 화면 확인용 데모 데이터(첨부 PDF 수치) 생성
python -m pytest -q          # 테스트
```

---

## 4. 웹페이지 링크로 운영하기 (GitHub Pages)

1. 이 폴더 전체를 GitHub 저장소에 올립니다 (`.github/workflows/daily.yml` 포함).
2. 첫 실행 후 생기는 `gh-pages` 브랜치가 게시됩니다. 링크가 열리지 않으면 **Settings → Pages → Source: Deploy from a branch → `gh-pages` / `(root)`** 로 지정하세요.
3. **Actions** 탭 → *Daily News Run* → **Run workflow** 로 첫 실행 (약 3~5분).
4. 완료 후 `https://<계정>.github.io/<저장소>/` 가 보고서 링크입니다. 이후 매일 07:30(KST) 자동 갱신.

- 날짜별 보고서: `.../YYYY-MM-DD.html`, PDF: 페이지 상단 **PDF 다운로드** (`pdf/YYMMDD_IB_Daily_News_Run.pdf`)
- 1W/1M 계산용 시세 히스토리는 `data/ib_daily.sqlite3` 로 저장소에 자동 커밋됩니다.
- 무료 계정의 GitHub Pages 는 **공개 페이지**입니다(링크를 아는 누구나 열람). 비공개가 필요하면 유료 플랜 또는 사내 서버를 사용하세요.
- GitHub 예약 실행은 혼잡 시 수~수십 분 늦게 시작될 수 있습니다.
- 로컬에서 정적 페이지만 만들려면: `python build_site.py` → `site/` 폴더.

## 5. 데이터 소스 & 폴백 순서

**원칙: investing.com 을 1순위로, 실패하거나 제공하지 않는 지표는 다른 공개 소스로 자동 폴백. (API 키가 필요한 소스는 쓰지 않습니다.)**
순서는 `app/catalog/indicators.json` 의 `sources` 배열 순서이며 자유롭게 바꿀 수 있습니다.

| 구분 | 지표 | 1순위 | 폴백 |
|---|---|---|---|
| US | Dow, Nasdaq, S&P500, 필라델피아 반도체, Russell2000, VIX | investing.com | Yahoo Finance |
| 국내 | KOSPI, KOSDAQ | investing.com | 네이버 증권 → Yahoo |
| 국내 | 코스피200 | investing.com | 네이버 증권 → Yahoo |
| 국내 | 코스닥150 | investing.com | 네이버 증권 |
| 국내 | K-밸류업(코리아 밸류업) | **네이버 증권** (지수코드 `KVALUE`, investing 미제공) | – |
| Global | STOXX50, FTSE100, 상해, 항셍, 홍콩H, Nikkei, 대만 | investing.com | Yahoo Finance |
| 금리 | 국고채 3년 | investing.com | 한경 데이터센터 → 네이버 금융 금리 |
| 금리 | 국고채 10년 | investing.com | 한경 데이터센터 |
| 금리 | 국고채 2년 | investing.com | – (investing 실패 시 마지막 저장값) |
| 금리 | 회사채 3년(AA-) | **한경 데이터센터** (investing 미제공) | 네이버 금융 금리(IRR_CORP03Y) |
| 금리 | CP 91일 | **한경 데이터센터** (investing 미제공) | – |
| 금리 | US 2Y / 5Y / 10Y | investing.com | Yahoo(5Y·10Y) → FRED |
| 환율 | 달러/원, 유로/원, 엔/원, 유로/달러, 달러/엔 | investing.com | Yahoo Finance |
| 원자재 | WTI, Brent, 천연가스, 금, 구리 | investing.com | Yahoo Finance (선물) |
| 기준금리 | 한국 기준금리 (+다음 금통위 일정) | 한국은행 홈페이지 기준금리 추이·결정회의 일정 표 (API 키 불필요) | – |
| 기준금리 | 미국 기준금리(상단, +다음 FOMC 일정) | 금리: FRED `DFEDTARU` / 일정: 연준 홈페이지 / 예측: investing.com | investing.com 경제캘린더 |
| 경제지표 | CPI·PPI·PCE·ISM·NFP | investing.com 경제캘린더 | FRED (실제·이전값, 예측 없음 / ISM 제외) |

- **investing.com 수집 방식:** 종목 페이지 slug → pair id 확인(캐시) → `api.investing.com` 일별 히스토리 API.
  Cloudflare 차단을 피하려고 `curl_cffi` 로 Chrome 브라우저 TLS 지문을 사용합니다.
- 한경 데이터센터는 최신 종가·전일가만 제공하므로 회사채·CP 의 1W/1M 은 수집이 1주/1개월 누적된 뒤부터 표시됩니다(그 전엔 N/A).
- 1W/1M 은 수집한 일별 히스토리(약 7개월)로 직접 계산하고 SQLite 에 누적 저장합니다.
  모든 소스가 실패해도 **마지막으로 저장된 값**을 표시하며, 기준일이 6일 이상 지난 지표는 이름 옆에 `*` 가 붙습니다.
  표의 각 행에 마우스를 올리면 출처와 기준일이 보입니다.

### 뉴스 소스 (`app/catalog/news_sources.json`)

| 섹션 | 소스 |
|---|---|
| IB Deal Update | 더벨, IB토마토, 딜사이트, 블로터, 벤처스퀘어, 뉴스톰 (각각 RSS → 목록페이지 → Google News `site:` 검색 순 폴백) + 키워드 검색(유상증자, 회사채 수요예측, IPO 청약, M&A, 부동산 PF) |
| 시황 Summary | 연합뉴스 마켓, 한국경제 증권, 매일경제 증권 RSS + Google News(코스피 마감/뉴욕증시/환율) |
| 주요 News | 연합뉴스 경제, 한국경제 경제, 매일경제 경제, 연합인포맥스 RSS + Google News |

- IB 분류는 제목 키워드 가중치 점수로 결정합니다(`ib_categories`). 예: `유상증자`→ECM, `차환`→DCM, `청약`→IPO, `품고/인수`→M&A, `PF/리츠`→부동산. `수요예측`은 상장 관련어가 있으면 IPO, 없으면 DCM.
- 보고서에는 분류별 1순위만, 화면 하단 **"IB Deal 전체 기사"** 에 분류별 상위 10건을 보여줍니다.
- 수집 기간: 최근 30시간(토·일·월요일은 54시간).

---

## 6. 설정 (`.env`)

| 키 | 기본값 | 설명 |
|---|---|---|
| `SCHEDULE_HOUR` / `SCHEDULE_MINUTE` | 7 / 30 | 자동 갱신 시각(KST) |
| `SCHEDULE_DAYS` | mon-sun | 실행 요일 (cron 형식) |
| `HOST` / `PORT` | 127.0.0.1 / 5000 | 사내 공유 시 `HOST=0.0.0.0` (방화벽·접근통제 필수) |
| `ORG_NAME` / `BRAND_MARK` / `BRAND_NAME` | IB Daily News Run / CMD / Capital Markets Daily | 보고서 상단 표기 |
| `CHROME_EXECUTABLE` | (없음) | Playwright Chromium 대신 설치된 Chrome 경로 사용 시 |
| `NEWS_LOOKBACK_HOURS` | 30 | IB Deal 뉴스 수집 기간(시황·주요 News 확대 시 최대 범위) |
| `NEWS_OVERSEAS` / `NEWS_DOMESTIC` | 2 / 3 | 시황·주요 News 해외/국내 기사 수 |
| `NEWS_FRESH_FROM_HOUR` | 18 | 시황·주요 News 는 전일 이 시각(KST) 이후 기사만 사용 |
| `HTTP_TIMEOUT` | 15 | 외부 요청 타임아웃(초) |

---

## 7. 보안 · 안정성 · 성능

- **XSS:** Jinja2 자동 이스케이프, 외부 링크는 http/https 만 허용(`javascript:` 차단), 엄격한 CSP(`script-src 'self'`), `rel="noopener noreferrer"`.
- **CSRF:** 상태 변경 API(POST)는 세션 토큰 + `X-CSRF-Token` 헤더 검증. 수동 갱신 쿨다운으로 남용 방지.
- **SQL Injection:** 모든 쿼리 파라미터 바인딩. 날짜 경로 파라미터 정규식+달력 검증.
- **보안 헤더:** CSP, X-Frame-Options DENY, nosniff, Referrer-Policy, Permissions-Policy, HttpOnly/SameSite 쿠키.
- **PDF 렌더링 격리:** 헤드리스 브라우저 JS 비활성화, 웹폰트 CDN 외 네트워크 차단, 요청마다 브라우저 종료(누수 방지), 동시 1건 + LRU 4건 캐시.
- **비밀값:** SECRET_KEY·API 키는 `.env`/`data/.secret_key` 에만 저장 (코드 하드코딩 없음).
- **예외 처리/로깅:** 소스 단위 try-except + 자동 폴백, 실패해도 이전 값 유지. `logs/app.log` 로테이션 기록.
- **성능:** 지표 36종·뉴스 소스 병렬 수집(ThreadPool), SQLite WAL, 서버 SVG 차트(JS 차트 라이브러리 없음), 카탈로그 mtime 캐시, HTTP 세션 재사용 후 일괄 종료.

---

## 8. 확인이 필요한 부분 (중요)

개발 환경에서는 외부 사이트 접속이 차단돼 있어 **실제 사이트 응답으로는 검증하지 못했습니다.**
파서·계산·화면·PDF 는 테스트로 검증했지만, 다음은 설치 후 `python manage.py check-sources` 로 확인해 주세요.

1. **investing.com**: 비공식 API라 Cloudflare 정책 변경 시 차단될 수 있습니다. 차단돼도 Yahoo/네이버/한경 데이터센터/FRED 로 자동 폴백합니다.
2. **K-밸류업**: investing.com 에는 해당 지수가 없어 네이버 증권(`KVALUE`)만 사용합니다.
3. **한경 데이터센터·네이버 금리 페이지**: HTML 구조 변경 시 파싱이 실패할 수 있습니다(공식 API 아님).
4. **언론사 RSS 주소/기사 URL 패턴**(특히 더벨·IB토마토·딜사이트·뉴스톰): 사이트 개편 시 바뀔 수 있습니다. 실패해도 Google News `site:` 검색으로 폴백됩니다.
5. 뉴스·지표 데이터의 저작권은 각 제공처에 있습니다. 사내 참고용으로 사용하시고, 각 사이트 이용약관을 확인하세요.

---

## 9. 문제 해결

| 증상 | 조치 |
|---|---|
| PDF 버튼이 인쇄창을 띄움 | `python -m playwright install chromium` 실행 (또는 `.env` 의 `CHROME_EXECUTABLE` 에 Chrome 경로 지정) |
| 회사채·CP 가 오래된 값(`*`) | `check-sources` 로 한경 데이터센터·네이버 금리 접속 확인 |
| 특정 지표만 오래된 값(`*`) | 화면 하단 **데이터 수집 진단** 또는 `logs/app.log` 확인 → `indicators.json` 소스 수정 |
| 한글 폰트가 다르게 보임 | 웹폰트(Pretendard) CDN 차단 시 맑은 고딕으로 표시됩니다(정상) |
| 자동 갱신이 안 됨 | PC/서버가 켜져 있어야 합니다. 상시 운영은 사내 서버/VM 또는 Windows 작업 스케줄러로 `run_windows.bat` 자동 시작 등록 권장 |
