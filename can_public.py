"""Local-only CAN official visible-table supplement. Never calls a provider API."""
import json, os, re, subprocess, time, shutil
from datetime import datetime, timezone, timedelta
from pathlib import Path
from copy import deepcopy

TZ=timezone(timedelta(hours=8))
SOURCE='CAN official'
INTERVAL=900
MAX_AGE=1200
FLIGHT=re.compile(r'(?<![A-Z0-9])[A-Z0-9]{2,3}\s*\d{1,5}[A-Z]?(?![A-Z0-9])',re.I)
STATUS={'起飞':'Departed','到达':'Arrived','前方起飞':'En route','登机结束':'Gate closed','登机中':'Boarding','取消':'Cancelled','延误':'Delayed','计划':'Scheduled','值机':'Check-in','登机':'Boarding','到达本站':'Arrived'}
def key(x): return re.sub('[^A-Z0-9]','',str(x or '').upper())
def aliases(r): return {key(x) for x in [r.get('flight')]+(r.get('aliases') or []) if key(x)}
def minute(v):
    m=re.search(r'(?:^|[T ])(\d{1,2}):(\d{2})',str(v or ''))
    return int(m[1])*60+int(m[2]) if m else None
def time_of(r):
    try: return datetime.fromisoformat(r['date']+'T'+str(r['plan'])[-5:]+':00').replace(tzinfo=TZ).timestamp()
    except (ValueError,TypeError,KeyError): return None
def name_index(db):
    idx={}
    def add(name,code):
        if name:
            clean=str(name).strip()
            idx.setdefault(clean,set()).add(code)
            idx.setdefault(re.sub(r'\s+','',clean),set()).add(code)
    for code,a in db.items():
        for value in [a[5] if len(a)>5 else '',a[9] if len(a)>9 else '']:
            add(value,code)
    # The maintained display dictionary knows city/airport pairs. Include every
    # airport in a city candidate set; an unqualified city is never a default.
    try:
        html=(Path(__file__).resolve().parent/'index.html').read_text(encoding='utf8')
        mapping=json.loads(re.search(r'const airportDisplayNames=(\{.*?\});',html).group(1))
        for code,names in mapping.items():
            if code not in db:continue
            for name in names[:2]:
                add(name,code)
                if ' ' in name:add(name.split(' ',1)[0],code)
    except (AttributeError,ValueError,OSError):pass
    groups={
      '成都':['CTU','TFU'],'北京':['PEK','PKX'],'上海':['SHA','PVG'],
      '东京':['HND','NRT'],'東京':['HND','NRT'],'大阪':['KIX','ITM'],
      '首尔':['ICN','GMP'],'首爾':['ICN','GMP'],'曼谷':['BKK','DMK'],
      '台北':['TPE','TSA'],'臺北':['TPE','TSA'],
      '吉隆坡':['KUL','SZB'],'纽约':['JFK','LGA','EWR'],'紐約':['JFK','LGA','EWR'],
      '伦敦':['LHR','LGW','STN','LTN','LCY','SEN'],'倫敦':['LHR','LGW','STN','LTN','LCY','SEN'],
      '巴黎':['CDG','ORY','BVA'],'米兰':['MXP','LIN','BGY'],'米蘭':['MXP','LIN','BGY'],
      '雅加达':['CGK','HLP'],'雅加達':['CGK','HLP'],'伊斯坦布尔':['IST','SAW'],'伊斯坦布爾':['IST','SAW'],
      '莫斯科':['SVO','DME','VKO','ZIA'],'迪拜':['DXB','DWC'],
      '罗马':['FCO','CIA'],'羅馬':['FCO','CIA'],'芝加哥':['ORD','MDW'],
      '华盛顿':['IAD','DCA','BWI'],'華盛頓':['IAD','DCA','BWI'],
      '多伦多':['YYZ','YTZ'],'多倫多':['YYZ','YTZ'],
    }
    for name,codes in groups.items():idx.setdefault(name,set()).update(codes)
    # Exact explicit airport labels remain authoritative.
    exact={'成都双流':'CTU','成都雙流':'CTU','成都天府':'TFU','北京首都':'PEK',
      '上海虹桥':'SHA','上海虹橋':'SHA','上海浦东':'PVG','上海浦東':'PVG','北京大兴':'PKX',
      '北京大興':'PKX','湛江吴川':'ZHA','湛江吳川':'ZHA','琼海博鳌':'BAR','瓊海博鰲':'BAR',
      '哥达基纳巴卢':'BKI','哥達基納巴盧':'BKI','哥打基纳巴卢':'BKI','哥打基納巴盧':'BKI','亚庇':'BKI','亞庇':'BKI',
      '达克茂':'KTI','達克茂':'KTI','金边德崇':'KTI','金邊德崇':'KTI','德崇':'KTI',
      '安阳':'HQQ','安陽':'HQQ','安阳红旗渠':'HQQ','安陽紅旗渠':'HQQ'}
    for name,code in exact.items():idx[name]={code}
    return idx

def candidates(part,idx,db):
    part=str(part or '').strip()
    direct=re.search(r'(?:^|[（(\s])([A-Z]{3})(?:$|[）)\s])',part)
    if direct and direct[1] in db:return [direct[1]]
    return sorted(idx.get(part) or idx.get(re.sub(r'\s+','',part)) or [])

def resolved_codes(route_candidates,provider_codes=()):
    """Resolve each segment only from a unique name or a unique compatible exact-flight code."""
    available=set(provider_codes);resolved=[]
    for options in route_candidates:
        if len(options)==1: resolved.append(options[0])
        elif options:
            match=available.intersection(options)
            resolved.append(next(iter(match)) if len(match)==1 else '')
        else:resolved.append('')
    # An unidentified single location can inherit the one exact dated flight code.
    if len(resolved)==1 and not route_candidates[0] and len(available)==1:
        resolved[0]=next(iter(available))
    return resolved

def set_route(row,opts,provider_codes=()):
    resolved=resolved_codes(opts,provider_codes)
    row['route_resolved']=resolved
    row['codes']=resolved if resolved and all(resolved) else []
    row['code']=row['codes'][0] if row['codes'] else ''
    row['airport_code_pending']=not bool(row['codes'])
    return row

def route_evidence():
    try:
        value=json.loads((Path(__file__).with_name('can_route_evidence.json')).read_text(encoding='utf8'))
        return value if isinstance(value,list) else []
    except (OSError,ValueError): return []

def verified_options(date,direction,plan,flights,opts,db,evidence):
    # Dated source references only; never turn an ambiguous city into a permanent default.
    matches={tuple(x.get('codes') or ()) for x in evidence
        if x.get('date')==date and x.get('direction')==direction and minute(x.get('plan'))==minute(plan)
        and key(x.get('flight')) in flights and x.get('source')}
    if len(matches)!=1:return opts
    codes=next(iter(matches))
    if len(codes)!=len(opts) or any(c not in db or (o and c not in o) for c,o in zip(codes,opts)):return opts
    return [[c] for c in codes]

def normalize(raw,dir,db,now):
    idx=name_index(db); out=[]; seen=set(); evidence=route_evidence()
    for entry in raw.get('rows',[]):
        try:
            date=entry['date']; c=entry['cells']; plan=c[0]; place=c[1].strip()
            n=list(dict.fromkeys(key(x) for x in FLIGHT.findall(c[2])))
            if not n:continue
            stamp=datetime.fromisoformat(date+'T'+plan+':00').replace(tzinfo=TZ).timestamp()
            if not now-3600<=stamp<=now+21600:continue
            sig=(date,plan,tuple(n),place)
            if sig in seen:continue
            seen.add(sig)
            parts=[part.strip() for part in re.split(r'\s*[/／]\s*',place) if part.strip()] or [place]
            opts=[candidates(part,idx,db) for part in parts]
            opts=verified_options(date,dir,plan,n,opts,db,evidence)
            r={'flight':n[0],'aliases':n,'date':date,'plan':plan,'place':place,
              'route_parts':parts,'route_candidates':opts, 'place_en':'',
              'terminal':c[3], 'status':STATUS.get(c[6],c[6]),'actual':'','estimated':'',
              'gate':c[5] if dir=='dep' else '', 'belt':c[4] if dir=='arr' else '',
              'arrival_exit':c[5] if dir=='arr' else '', 'source':'CAN official'}
            set_route(r,opts)
            if len(r['codes'])==1:r['place_en']=db[r['code']][7]
            out.append(r)
        except (IndexError,TypeError,ValueError,KeyError):continue
    return out

def merge(base,official):
    """Match exact direction, date, planned minute and shared flight number.
    A generic multi-airport city may only inherit its exact dated flight's
    uniquely compatible IATA code; never merge contradictory known routes."""
    groups={};match_index={}
    for j,b in enumerate(base):
        bc=set(b.get('codes') or ([b['code']] if b.get('code') else []))
        matches=[]
        for i,o in enumerate(official):
            opts=o.get('route_candidates') or [[x] for x in o.get('codes',[])]
            possible={x for group in opts for x in group}
            if b.get('date')!=o['date'] or minute(b.get('plan'))!=minute(o['plan']) or not (aliases(b)&aliases(o)):continue
            if bc and possible and not bc&possible and all(opts):continue
            matches.append(i)
        if len(matches)==1:
            i=matches[0];match_index[j]=i;groups.setdefault(i,[]).append(b)
    result=[];used=set()
    for j,original in enumerate(base):
        if j not in match_index:result.append(dict(original));continue
        i=match_index[j]
        if i in used:continue
        used.add(i);o=official[i];members=groups[i]
        chosen=next((b for b in members if key(b.get('flight'))==key(o['flight'])),members[0])
        b=dict(chosen); b['flight']=o['flight']
        b['aliases']=list(dict.fromkeys(a for r in [o]+members for a in [r.get('flight')]+(r.get('aliases') or []) if a))
        for field in ('terminal','status','gate','belt','arrival_exit'):
            if o.get(field):b[field]=o[field]
        b['place']=o.get('place') or b.get('place','')
        b['route_parts']=o.get('route_parts',[]);b['route_candidates']=o.get('route_candidates',[])
        provider_codes={c for m in members for c in (m.get('codes') or [m.get('code')]) if c}
        if b['route_candidates']:set_route(b,b['route_candidates'],provider_codes)
        else:
            b['codes']=o.get('codes') or b.get('codes') or [b.get('code')]
            b['code']=b['codes'][0] if b['codes'] else ''
        b['can_official_matched']=True
        result.append(b)
    result.extend(o for i,o in enumerate(official) if i not in used)
    return result
def read_cache(path):
    try:
        j=json.loads(path.read_text(encoding='utf8')); age=time.time()-float(j['fetched_at'])
        return j if 0<=age<=MAX_AGE and j.get('source')==SOURCE else None
    except (ValueError,KeyError,TypeError,OSError):return None
def overlay(base,path,db):
    cache=read_cache(path)
    if not cache:return base
    out=deepcopy(base); counts={}
    for dir in ('dep','arr'):
        o=normalize(cache[dir],dir,db,time.time()); counts[dir]=len(o)
        if not o:continue
        old=out.get(dir,{})
        out[dir]={**old,'rows':merge(old.get('rows',[]),o),'updated':max(old.get('updated',0),cache['fetched_at'])}
    if any(counts.values()):
        out['can_official_at']=cache['fetched_at'];out['can_official_counts']=counts
        out['can_official_complete']=all(cache[d].get('complete') for d in ('dep','arr'))
        out['can_base_at']=min(base.get(d,{}).get('updated',0) for d in ('dep','arr'));out['base_source']=out.get('source','');out['source']=SOURCE+(' + '+out['base_source'] if out['base_source'] else '')
    return out
class PublicCaptureError(RuntimeError):
    def __init__(self,kind,message):
        self.kind=kind;super().__init__(message)

def capture(root,path,max_loads=5):
    runtime=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node'
    local=root/'runtime'/'node'
    bundled_node=runtime/'bin/node.exe';bundled_pw=runtime/'node_modules/playwright'
    local_node=local/'bin/node.exe';local_pw=local/'node_modules/playwright'
    node=Path(os.environ.get('FLIGHTBOARD_NODE') or (str(local_node) if local_node.is_file() else str(bundled_node) if bundled_node.is_file() else shutil.which('node') or str(bundled_node)))
    project_pw=root/'node_modules'/'playwright'
    pw=Path(os.environ.get('FLIGHTBOARD_PLAYWRIGHT') or (str(local_pw) if local_pw.is_dir() else str(project_pw) if project_pw.is_dir() else str(bundled_pw)))
    if not (node.is_file() and pw.is_dir()):raise PublicCaptureError('runtime','Local browser reader unavailable')
    env=dict(os.environ,PLAYWRIGHT_ROOT=str(pw),CAN_MAX_LOADS=str(max_loads))
    try:
        task=subprocess.run([str(node),str(root/'can_public_capture.cjs')],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except OSError as exc:raise PublicCaptureError('runtime',type(exc).__name__) from exc
    except subprocess.TimeoutExpired as exc:raise PublicCaptureError('transient','Browser read timed out') from exc
    if task.returncode:
        message=task.stderr.decode('utf8',errors='replace').strip()
        if re.search(r'challenge|restriction|HTTP (401|403|429)',message,re.I):kind='access'
        elif re.search(r'Executable doesn.t exist|Cannot find module|browserType.launch|browser executable',message,re.I):kind='runtime'
        elif re.search(r'ERR_(INTERNET_DISCONNECTED|NETWORK_CHANGED|NAME_NOT_RESOLVED|CONNECTION|PROXY)',message,re.I):kind='network'
        else:kind='transient'
        raise PublicCaptureError(kind,message[:160] or 'Browser reader failed')
    try:j=json.loads(task.stdout.decode('utf-8'))
    except (UnicodeError,ValueError) as exc:raise PublicCaptureError('transient','Invalid public table response') from exc
    if j.get('source')!=SOURCE or not all(j.get(d,{}).get('rows') for d in ('dep','arr')):raise PublicCaptureError('transient','Incomplete public table')
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(j,ensure_ascii=False),encoding='utf8');tmp.replace(path)
    return j
