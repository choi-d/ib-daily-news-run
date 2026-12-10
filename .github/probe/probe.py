import re
from curl_cffi import requests as r
s = r.Session(impersonate="chrome")
B="https://datacenter.hankyung.com"
print("W>>", s.get(B+"/resource/js/w.tradingview.js", timeout=20).text[:5200])
j = s.get(B+"/resource/plugin/charting_library-master/datafeeds/udf/dist/bundle_datacenter.js", timeout=20).text
i = j.find("prototype.getBars"); print("G>>", j[i:i+1800])
i = j.find("_send"); print("S>>", j[i-100:i+900])
t = s.get(B+"/rates-bonds/cp91", timeout=20).text
for m in re.finditer(r"<script[^>]*>(.*?)</script>", t, re.S):
    if m.group(1).strip(): print("SCRIPT>>", m.group(1)[:1500])
