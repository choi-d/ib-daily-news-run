import re
from curl_cffi import requests as r
s = r.Session(impersonate="chrome")
B="https://datacenter.hankyung.com"
t = s.get(B+"/rates-bonds/cp91", timeout=20).text
for kw in ("Datafeed","datafeed","symbol","TradingView.widget","udf","history","highstock","Highcharts","chart"):
    for m in list(re.finditer(kw, t))[:4]:
        print("PAGE",kw,"::",t[max(0,m.start()-250):m.start()+300].replace("\n"," "))
for js in ["/resource/js/w.tradingview.js","/resource/js/functions.js","/resource/plugin/charting_library-master/datafeeds/udf/dist/bundle_datacenter.js"]:
    j = s.get(B+js, timeout=20).text
    print("JS",js,len(j))
    for m in sorted(set(re.findall(r'["\'`]([^"\'`]*(?:/api|/apis|history|udf|\.php|\.json|/data/)[^"\'`]{0,80})["\'`]', j)))[:40]: print("  url", m)
    for m in list(re.finditer(r"history|_datafeedURL|getBars", j))[:6]:
        print("  ctx", j[max(0,m.start()-200):m.start()+250].replace("\n"," "))
