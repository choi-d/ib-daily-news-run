from curl_cffi import requests as r
s = r.Session(impersonate="chrome")
B="https://datacenter.hankyung.com"
for sym in ("CP91","KRC3Y","krc3y","CORP3Y"):
    x = s.get(B+"/rates-bonds/data/koreaChart", params={"symbol":sym}, headers={"Referer":B+"/rates-bonds/cp91","X-Requested-With":"XMLHttpRequest"}, timeout=20)
    print("R", sym, x.status_code, x.headers.get("content-type"), len(x.text), x.text[:300].replace("\n"," "), "...", x.text[-300:].replace("\n"," "))
t = s.get(B+"/rates-bonds/krc3y", timeout=20).text
import re; m = re.search(r"dataSymbol = '([^']+)'", t); print("SYM krc3y ->", m and m.group(1))
