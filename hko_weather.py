"""HKO official public METAR/SPECI and TAF shown on aviation weather pages."""
import html,json,re,urllib.request
from datetime import datetime,timezone
from airport_weather import normalize_weather,period

METAR_URL="https://www.hko.gov.hk/aviat/metar_eng_revamp.json"
TAF_URL="https://www.hko.gov.hk/aviat/taf_decode_eng_revamp.json"

def fetch_json(url):
    req=urllib.request.Request(url,headers={'Accept':'application/json','User-Agent':'FlightBoard-local/1.0'})
    with urllib.request.urlopen(req,timeout=15) as r:return json.load(r)

def raw_report(value,pattern):
    s=html.unescape(re.sub(r'<[^>]*>',' ',str(value or '')))
    s=' '.join(s.split())
    m=re.search(pattern,s,re.I)
    return m.group(0).upper().rstrip('= ').strip() if m else ''

def normalize(metar,taf=None,now=None):
    now=now or datetime.now(timezone.utc)
    mt=metar['metar_decode_eng_json']['content']['table']['content']
    raw=raw_report(mt,r'(?:METAR|SPECI)\s+(?:COR\s+)?VHHH\s+\d{6}Z\s+[^=]+=')
    if not raw:raise ValueError('HKO VHHH METAR missing')
    tr=''
    if taf:
        try:
            tr=raw_report(taf['taf_decode_eng_json']['content1']['table1']['content'],r'TAF\s+(?:AMD\s+|COR\s+)?VHHH\s+\d{6}Z\s+[^=]+=')
            # An expired TAF cannot be interpreted as a current forecast.
            valid=next((period(t,now) for t in tr.split() if re.fullmatch(r'\d{4}/\d{4}',t)),None)
            if not valid or valid[1]<=now:tr=''
        except (KeyError,TypeError,ValueError):tr=''
    item={'latestWeather':{'rows':[{'wob':raw}]},'airportReports':{'reports':[{'origin':tr,'type':'TAF'}] if tr else []}}
    out=normalize_weather(item,now)
    if not out or out['observed']>now.timestamp()+300:raise ValueError('invalid HKO observation time')
    out['source']='HKO VHHH METAR/TAF' if tr else 'HKO VHHH METAR'
    return out

def fetch():
    metar=fetch_json(METAR_URL)
    try:taf=fetch_json(TAF_URL)
    except (OSError,ValueError):taf=None
    return normalize(metar,taf)
