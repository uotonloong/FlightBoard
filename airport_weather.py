from datetime import datetime, timedelta, timezone
import re

UTC = timezone.utc
PRECIP = re.compile(r'^(?:[-+]|VC)?(?:MI|PR|BC|DR|BL|SH|TS|FZ)?(?:DZ|RA|SN|SG|IC|PL|GR|GS|UP)$')
WIND = re.compile(r'\b(\d{3}|VRB)(\d{2,3})(?:G\d{2,3})?(KT|MPS|KMH)\b')
TEMP = re.compile(r'\b(M?\d{2})/(?:M?\d{2}|//)\b')
MARK = re.compile(r'\b(?:FM\d{6}|BECMG|TEMPO|PROB(?:30|40)(?:\s+TEMPO)?)\b')

def day_time(day, hour, minute, ref):
    # Resolve the day in the nearest month, including year boundaries.
    first = ref.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    candidates = []
    for offset in (-1, 0, 1, 2):
        month = first.year * 12 + first.month - 1 + offset
        year, m = divmod(month, 12)
        try:
            candidates.append(datetime(year, m+1, day, tzinfo=UTC) + timedelta(hours=hour, minutes=minute))
        except ValueError:
            pass
    return min(candidates, key=lambda d: abs((d-ref).total_seconds())) if candidates else None

def period(token, ref):
    m = re.fullmatch(r'(\d{2})(\d{2})/(\d{2})(\d{2})', token)
    if not m: return None
    d,h,ed,eh = map(int,m.groups())
    if h>24 or eh>24: return None
    start=day_time(d,h,0,ref)
    end=day_time(ed,eh,0,start+timedelta(hours=12)) if start else None
    return (start,end) if start and end and 0 < (end-start).total_seconds() <= 48*3600 else None

def precipitation_periods(raw, now):
    tokens=raw.split()
    valid=next((period(t,now) for t in tokens if re.fullmatch(r'\d{4}/\d{4}',t)),None)
    if not valid: return []
    parts=re.split(r'\b(FM\d{6}|BECMG|TEMPO|PROB(?:30|40)(?:\s+TEMPO)?)\b',raw)
    groups=[('BASE',parts[0])]+list(zip(parts[1::2],parts[2::2]))
    parsed=[]
    for kind, body in groups:
        words=body.split()
        if kind.startswith('FM'):
            t=kind[2:]; start=day_time(int(t[:2]),int(t[2:4]),int(t[4:]),now)
            span=(start,valid[1]) if start else None
        elif kind=='BASE':
            span=valid
        else:
            span=next((period(t,now) for t in words if re.fullmatch(r'\d{4}/\d{4}',t)),None)
        parsed.append((kind,words,span))
    result=[]
    for i,(kind,words,span) in enumerate(parsed):
        if not span or not any(PRECIP.fullmatch(w) for w in words): continue
        start,end=span
        if kind=='BASE' or kind.startswith('FM'):
            for next_kind,_,next_span in parsed[i+1:]:
                if (next_kind.startswith('FM') or next_kind=='BECMG') and next_span:
                    end=min(end,next_span[0]);break
        if end<=now or start>=now+timedelta(hours=6) or end<=start: continue
        result.append({'start':int(start.timestamp()),'end':int(end.timestamp()),
                       'probability':int(kind[4:6]) if kind.startswith('PROB') else None,
                       'temporary':kind in ('TEMPO','BECMG') or kind.startswith('PROB')})
    return sorted(result,key=lambda x:x['start'])[:2]

def normalize_weather(item, now=None):
    now=now or datetime.now(UTC)
    latest=(item.get('latestWeather') or {}).get('rows') or []
    if not latest: return None
    raw=str(latest[0].get('wob') or '').upper()
    if not raw.startswith(('METAR ','SPECI ')): return None
    wind=WIND.search(raw); temp=TEMP.search(raw)
    stamp=re.search(r'\b(\d{2})(\d{2})(\d{2})Z\b',raw)
    observed=day_time(*map(int,stamp.groups()),now) if stamp else None
    if not observed: return None
    tafs=(item.get('airportReports') or {}).get('reports') or []
    taf=next((str(x.get('origin') or '').upper() for x in tafs
              if str(x.get('type') or '').lower()=='taf'), '')
    return {'observed':int(observed.timestamp()),'wind_direction':wind[1] if wind else None,
            'wind_speed':int(wind[2]) if wind else None,'wind_unit':wind[3] if wind else None,
            'temperature':(-int(temp[1][1:]) if temp[1].startswith('M') else int(temp[1])) if temp else None,
            'precipitation':precipitation_periods(taf,now) if taf else [],
            'has_forecast':bool(taf),'source':'VariFlight METAR/TAF'}
