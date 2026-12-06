import json, re, sys
from datetime import date, timedelta
from curl_cffi import requests as cr
s = cr.Session(impersonate="chrome")
def show(label, url, **kw):
    try:
        r = s.request(kw.pop("method", "GET"), url, timeout=20, **kw)
        t = r.text
        print(f"\n=== {label} [{r.status_code}] len={len(t)}\n{t[:1500]}")
    except Exception as e:
        print(f"\n=== {label} ERROR {e}")
show("naver ac", "https://ac.stock.naver.com/ac?q=%EB%B0%B8%EB%A5%98%EC%97%85&target=index,stock,etf")
show("naver ac2", "https://ac.stock.naver.com/ac?q=%EC%BD%94%EB%A6%AC%EC%95%84%20%EB%B0%B8%EB%A5%98%EC%97%85&target=index")
show("investing search", "https://api.investing.com/api/search/v2/search?q=value-up", headers={"domain-id":"www"})
show("investing search2", "https://api.investing.com/api/search/v2/search?q=Korea%20Value", headers={"domain-id":"www"})
show("yahoo search", "https://query1.finance.yahoo.com/v1/finance/search?q=korea%20value-up&quotesCount=10")
d = (date.today()-timedelta(days=2)).strftime("%Y%m%d")
show("krx all index", "https://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd", method="POST",
     data={"bld":"dbms/MDC/STAT/standard/MDCSTAT00101","locale":"ko_KR","idxIndMidclssCd":"01","trdDd":d,"share":"2","money":"3","csvxls_isNo":"false"},
     headers={"Referer":"https://data.krx.co.kr/contents/MDC/MDI/mdiLoader/index.cmd?menuId=MDC0201010101"})
show("bok base rate", "https://www.bok.or.kr/portal/singl/baseRate/list.do?dataSeCd=01&menuNo=200643")
show("fred DFEDTARU", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARU&cosd=2025-06-01")
form = "country%5B%5D=11&country%5B%5D=5&importance%5B%5D=3&timeZone=8&timeFilter=timeOnly&currentTab=custom&dateFrom=2026-10-01&dateTo=2026-12-31&submitFilters=1&limit_from=0"
r = s.post("https://www.investing.com/economic-calendar/Service/getCalendarFilteredData", data=form,
    headers={"X-Requested-With":"XMLHttpRequest","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8","Referer":"https://www.investing.com/economic-calendar/"}, timeout=20)
html = r.json().get("data","")
for m in re.finditer(r'<tr[^>]*eventRowId_(\d+)[^>]*>(.*?)</tr>', html, re.S):
    if "Interest Rate" in m.group(2) or "Rate Decision" in m.group(2):
        print("\n--- rate row ---\n", m.group(0)[:1800])
        break
for nm in re.findall(r'class="left event"[^>]*>(.*?)</td>', html, re.S)[:0]:
    pass
print("\nrate names:", sorted(set(re.sub(r"<[^>]+>|\s+"," ",x).strip() for x in re.findall(r'class="[^"]*event[^"]*"[^>]*>(.*?)</td>', html, re.S) if "Rate" in x))[:20])
