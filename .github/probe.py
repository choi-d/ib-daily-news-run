import re
from curl_cffi import requests as cr
s = cr.Session(impersonate="chrome")
def get(label, url, n=3000, **kw):
    try:
        r = s.get(url, timeout=25, **kw); t = r.text
        print(f"\n=== {label} [{r.status_code}] len={len(t)}"); return t
    except Exception as e:
        print(f"\n=== {label} ERROR {e}"); return ""
t = get("fed", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm")
i = t.find("2026 FOMC Meetings"); print(re.sub(r"\s+"," ",t[i:i+3500]))
for u in ["https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do?mtgSe=A&menuNo=200755",
          "https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do?menuNo=200755",
          "https://www.bok.or.kr/portal/bbs/B0000169/list.do?menuNo=200059"]:
    t = get("bok "+u, u)
    j = t.find("2027") if "2027" in t else t.find("2026")
    txt = re.sub(r"<[^>]+>"," ",t); txt = re.sub(r"\s+"," ",txt)
    k = txt.find("결정회의"); print(txt[k:k+1500])
base = "https://www.investing.com/economic-calendar/Service/getCalendarFilteredData"
for cid in ("11", "21"):
    form = f"country%5B%5D={cid}&importance%5B%5D=3&importance%5B%5D=2&timeZone=88&timeFilter=timeOnly&currentTab=custom&dateFrom=2026-09-01&dateTo=2027-03-31&submitFilters=1&limit_from=0"
    r = s.post(base, data=form, headers={"X-Requested-With":"XMLHttpRequest","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8","Referer":"https://www.investing.com/economic-calendar/"}, timeout=25)
    h = r.json().get("data","")
    rows = re.findall(r'data-event-datetime="([^"]+)".*?flagCur[^>]*>.*?</span>\s*(\w+)</td>.*?class="left event"[^>]*>(.*?)</td>', h, re.S)
    print(f"\n=== investing country {cid}: {len(rows)} rows")
    for d,c,n in rows:
        n = re.sub(r"<[^>]+>|\s+"," ",n).strip()
        if "Rate" in n: print(d,c,n)
form = "country%5B%5D=5&importance%5B%5D=3&timeZone=8&timeFilter=timeOnly&currentTab=custom&dateFrom=2026-12-15&dateTo=2027-04-30&submitFilters=1&limit_from=0"
r = s.post(base, data=form, headers={"X-Requested-With":"XMLHttpRequest","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8","Referer":"https://www.investing.com/economic-calendar/"}, timeout=25)
print("\n=== US future FOMC:", [d for d in re.findall(r'data-event-datetime="([^"]+)"[^>]*>(?:(?!</tr>).)*Fed Interest Rate Decision', r.json().get("data",""), re.S)])
