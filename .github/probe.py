import re
from curl_cffi import requests as cr
s = cr.Session(impersonate="chrome")
B = "https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do?mtgSe=A&menuNo=200755"
t = s.get(B, timeout=25).text
print("ROWS 2026:", re.findall(r'<th scope="row">([^<]+)</th>', t))
print("year opts:", re.findall(r'<option[^>]*value="(20\d\d)"[^>]*>', t)[:10], re.findall(r'name="(\w*[Yy]ear\w*)"', t)[:10])
for p in ("pYear", "year", "syncYear", "searchYear", "sYear", "mtgYear"):
    tt = s.get(B + f"&{p}=2027", timeout=25).text
    print(p, re.findall(r'<th scope="row">([^<]+)</th>', tt)[:10])
base = "https://www.investing.com/economic-calendar/Service/getCalendarFilteredData"
H = {"X-Requested-With":"XMLHttpRequest","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8","Referer":"https://www.investing.com/economic-calendar/"}
for cid in ("11", "21", "17", "37"):
    form = f"country%5B%5D={cid}&importance%5B%5D=1&importance%5B%5D=2&importance%5B%5D=3&timeZone=8&timeFilter=timeOnly&currentTab=custom&dateFrom=2026-11-01&dateTo=2027-03-31&submitFilters=1&limit_from=0"
    h = s.post(base, data=form, headers=H, timeout=25).json().get("data","")
    curs = set(re.findall(r'</span>\s*([A-Z]{3})\s*</td>', h))
    rates = [(d, re.sub(r"<[^>]+>|\s+"," ",n).strip()) for d, n in re.findall(r'data-event-datetime="([^"]+)".*?class="left event"[^>]*>(.*?)</td>', h, re.S) if "Rate" in n]
    print("cid", cid, curs, rates[:8])
