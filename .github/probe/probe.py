import re, json
from curl_cffi import requests as r
s = r.Session(impersonate="chrome")
def show(name, resp, n=1500):
    print("=====", name, resp.status_code, len(resp.text)); print(resp.text[:n])
# 1 hankyung item page: look for scripts / api endpoints
t = s.get("https://datacenter.hankyung.com/rates-bonds/cp91", timeout=20)
print("HK", t.status_code, len(t.text))
for m in sorted(set(re.findall(r'(?:src|href)="([^"]+\.js[^"]*)"', t.text)))[:30]: print("js", m)
for m in sorted(set(re.findall(r'["\'](/?(?:api|apis|data)[^"\']{3,120})["\']', t.text)))[:40]: print("api", m)
i = t.text.find("cp91"); 
for m in re.finditer(r"cp91", t.text): print("ctx", t.text[max(0,m.start()-200):m.start()+200].replace("\n"," ")[:400]); 
# 2 naver corp03y
show("naver corp", s.get("https://finance.naver.com/marketindex/interestDailyQuote.naver", params={"marketindexCd":"IRR_CORP03Y","page":4}, headers={"Referer":"https://finance.naver.com/marketindex/"}, timeout=20), 800)
# 3 investing search CP
show("inv search", s.get("https://api.investing.com/api/search/v2/search", params={"q":"Korea CP"}, headers={"domain-id":"www"}, timeout=20), 1500)
# 4 kofia freesis
show("freesis", s.get("https://freesis.kofia.or.kr/", timeout=20), 600)
