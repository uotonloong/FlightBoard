"""Guangzhou Meteorological Service public display feeds (no remote JS execution).
Station 59284 is Huadu meteorological station, not the airport runway.
District warnings for Baiyun/Huadu are shown first; other Guangzhou districts follow.
"""
import json,re,urllib.request
from datetime import datetime,timedelta,timezone
TZ=timezone(timedelta(hours=8))
BASE='http://www.tqyb.com.cn'
STATION_URL=BASE+'/data/gzWeather/gz_autoStationLive.js'
AREA_URL='http://tqyb.com.cn/data/alarm/gz_areaAlarm.js'
STREET_URL=BASE+'/data/alarm/gz_streetAlarm.js'
COLORS=('红色','橙色','黄色','蓝色','白色')
AIRPORT_DIST={'白云','花都'}

def load_var(url,var):
    req=urllib.request.Request(url,headers={'User-Agent':'FlightBoard-local/1.0','Accept':'application/javascript,text/plain'})
    with urllib.request.urlopen(req,timeout=10) as r:
        body=r.read(2*1024*1024).decode('utf-8-sig')
    m=re.search(r'\bvar\s+'+re.escape(var)+r'\s*=\s*',body)
    if not m:raise ValueError('expected public data variable missing')
    d=json.JSONDecoder().raw_decode(body[m.end():].lstrip())[0]
    t=re.search(r'@cdate:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})',body)
    if not isinstance(d,dict) or not t:raise ValueError('invalid data/stamp')
    stamp=datetime.strptime(t[1],'%Y-%m-%d %H:%M:%S').replace(tzinfo=TZ).timestamp()
    if stamp>datetime.now(TZ).timestamp()+300:raise ValueError('future timestamp')
    return d,int(stamp)

def parse_observation(data):
    times=re.findall(r'(\d{4}-\d{2}-\d{2})\s+(\d{1,2})时',data.get('moniDate',''))
    if len(times)!=2:raise ValueError('missing station observation interval')
    date,h=times[-1]
    end=datetime.strptime(date+' '+h.zfill(2),'%Y-%m-%d %H').replace(tzinfo=TZ)
    rows=data['data']['59284'];hours=data.get('hoursList') or []
    if not hours or int(hours[-1])!=end.hour:raise ValueError('station time mismatch')
    for i in range(len(hours)-1,-1,-1):
        def get(k):
            a=rows.get(k) or []
            x=a[i] if i<len(a) else None
            return x if isinstance(x,(int,float)) and -100<x<10000 else None
        temp=get('actT');wind=get('actWS');direction=get('actWD');rain=get('actR')
        if temp is None or not -40<=temp<=60:continue
        if not wind is None and wind<0:wind=None
        if direction is not None and not 0<=direction<=360:direction=None
        obs=end-timedelta(hours=len(hours)-1-i)
        if obs>datetime.now(TZ)+timedelta(minutes=5):raise ValueError('future observation')
        return {'observed':int(obs.timestamp()),'wind_direction':direction,'wind_speed':wind,'wind_unit':'m/s',
             'temperature':temp,'rain_1h':rain if rain is not None and rain>=0 else None,'precipitation':[],
             'has_forecast':False,'source':'Guangzhou Weather · Huadu 59284','station':'Huadu 59284'}
    raise ValueError('no valid station observations')

def fetch_observation():
    d,_=load_var(STATION_URL,'gz_autoStationLive')
    return parse_observation(d)

def parse_area(d):
    out=[]
    for a in d.values():
        if not isinstance(a,dict) or not isinstance(a.get('areas'),list):continue
        names=a.get('areasAName') or [];type_=str(a.get('alramname') or '')
        for i,area in enumerate(a['areas']):
            area=str(area).removesuffix('区')
            title=str(names[i]) if i<len(names) else ''
            color=next((c for c in COLORS if c in title),'')
            if color and type_ and area:out.append((area,type_,color))
    return out

def parse_street(d):
    out=[]
    for a in (d.get('data') or {}).values():
        if not isinstance(a,list):continue
        for r in a:
            area=str(r.get('country') or '').removesuffix('区');type_=str(r.get('signame_cn') or '');color=str(r.get('signcolor_cn') or '')
            if area and type_ and color in COLORS:out.append((area,type_,color))
    return out

def group_warnings(warnings):
    groups={}
    for area,kind,color in warnings:groups.setdefault((kind,color),set()).add(area)
    out=[]
    for (kind,color),areas in groups.items():
        related=sorted(areas&AIRPORT_DIST);others=sorted(areas-AIRPORT_DIST)
        if len(areas)>=11:
            out.append({'districts':sorted(areas),'kind':kind,'color':color,'citywide':True,'airport_related':True});continue
        if related:out.append({'districts':related,'kind':kind,'color':color,'citywide':False,'airport_related':True})
        if others:out.append({'districts':others,'kind':kind,'color':color,'citywide':False,'airport_related':False})
    return sorted(out,key=lambda x:(COLORS.index(x['color']),not x['airport_related'],x['kind']))

def fetch_alerts():
    try:
        d,stamp=load_var(AREA_URL,'gz_areaAlarm')
        rows=parse_area(d);source='Guangzhou Weather district warnings'
        # An explicitly empty object is valid, but malformed structures are not.
        if d and not any(isinstance(v,dict) and isinstance(v.get('areas'),list) for v in d.values()):raise ValueError('invalid district structure')
    except (OSError,ValueError,KeyError):
        d,stamp=load_var(STREET_URL,'gz_streetAlarm')
        if not isinstance(d.get('data'),dict):raise ValueError('invalid street structure')
        rows=parse_street(d);source='Guangzhou Weather town warnings'
    return {'alerts':group_warnings(rows),'alert_observed':stamp,'alert_source':source}
