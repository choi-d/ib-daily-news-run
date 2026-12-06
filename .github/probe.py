import re
from curl_cffi import requests as cr
s = cr.Session(impersonate="chrome")
for u in ["https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do?mtgSe=A&menuNo=200755",
          "https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do?mtgSe=A&menuNo=200755&pYear=2027"]:
    t = s.get(u, timeout=25).text
    i = t.find('id="content"'); i = i if i > 0 else t.find("<main")
    body = t[i:]
    j = body.find("<table")
    print("\n=== ", u, "table at", j)
    print(re.sub(r"[ \t]+"," ", body[j:j+4000]) if j >= 0 else re.sub(r"\s+"," ", re.sub(r"<[^>]+>"," ", body))[:3000])
    print("DATES:", re.findall(r"20\d\d[.\-/년 ]+\d{1,2}[.\-/월 ]+\d{1,2}", body)[:40])
