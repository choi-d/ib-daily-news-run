import re, json
from curl_cffi import requests as r
s = r.Session(impersonate="chrome")
B="https://datacenter.hankyung.com"
t = s.get(B+"/rates-bonds/cp91", timeout=20).text
for kw in ("chartUrl","dataSymbol"):
    for m in list(re.finditer(kw, t))[:5]: print("P",kw,"::",t[max(0,m.start()-200):m.start()+300].replace("\n"," "))
j = s.get(B+"/resource/plugin/charting_library-master/datafeeds/udf/dist/bundle_datacenter.js", timeout=20).text
for m in list(re.finditer("chartUrl", j))[:5]: print("J::", j[max(0,m.start()-200):m.start()+200].replace("\n"," "))
