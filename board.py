import os, json, time, threading, getpass, urllib.request, urllib.error, webbrowser, argparse
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

ROOT=Path(__file__).resolve().parent
DATA=Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'AirportBoardLocal'
DATA.mkdir(parents=True,exist_ok=True)
AIRPORTS={'HKG','ZUH','CAN','SZX','MFM'}
AIRPORT_DB={a[0]:a for a in json.loads((ROOT/'airports.json').read_text(encoding='utf-8'))}

ENDPOINT='https://c-gw.variflight.com/chat_message/mcp/api'
parser=argparse.ArgumentParser()
parser.add_argument('--no-browser', action='store_true')
parser.add_argument('--skip-initial-hkia', action='store_true', help='hot reload from cache; preserve normal polling schedule')
args=parser.parse_args()
INTERVAL=1800
from board_credentials import get_key, get_key_2, get_airlabs_key, DATA as CREDENTIAL_DATA
import hmac
from hkg_fusion import merge_rows, coalesce_routes, match_remote_hkia
import airport_watch
import route_audit
import can_public
from airport_weather import normalize_weather
import hko_weather
import gz_weather
KEY=get_key()
TOKEN_FILE=CREDENTIAL_DATA/'board_token.txt'

# Never expose credentials via the web server or diagnostics. No redirects to other hosts.
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw): return None
DIRECT=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
SYSTEM=urllib.request.build_opener(NoRedirect())
def post(body, sid=None, key=None):
    headers={'Authorization':'Bearer '+(key or get_key()),'Content-Type':'application/json','Accept':'application/json, text/event-stream','User-Agent':'LocalAirportBoard/1.0'}
    if sid: headers['Mcp-Session-Id']=sid
    req=urllib.request.Request(ENDPOINT,data=json.dumps(body).encode(),headers=headers)
    try:
        try: response=DIRECT.open(req,timeout=20)
        except urllib.error.HTTPError: raise
        except (urllib.error.URLError,TimeoutError): response=SYSTEM.open(req,timeout=25)
    except urllib.error.HTTPError as e: raise RuntimeError('HTTP '+str(e.code)) from None
    with response:
        session=response.headers.get('Mcp-Session-Id',sid)
        raw=response.read(8*1024*1024).decode('utf-8-sig')
        if 'event-stream' in response.headers.get('Content-Type',''):
            candidates=[]
            for ln in raw.splitlines():
                if ln.startswith('data:'):
                    try: candidates.append(json.loads(ln[5:]))
                    except ValueError: pass
            result=next((x for x in reversed(candidates) if isinstance(x,dict) and x.get('id')==body.get('id')), {})
        else: result=json.loads(raw) if raw.strip() else {}
    if result.get('error'): raise RuntimeError('MCP request rejected')
    return session,result

def fetch_variflight(code, direction, key):
    sid,_=post({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'local-airport-board','version':'1.0'}}},key=key)
    # Match the upstream flight-board-display request flow.
    _,r=post({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'getAirportFlightBoard','arguments':{'local':code,'out':direction}}},sid,key=key)
    res=r.get('result') or {}
    if res.get('isError'):
        text=' '.join(str(x.get('text','')) for x in res.get('content',[]) if isinstance(x,dict)).lower()
        if any(x in text for x in ('quota','balance','额度','余额','积分','耗尽','不足')):
            raise RuntimeError('VariFlight quota or balance exhausted')
        raise RuntimeError('MCP tool returned an error')
    sc=res.get('structuredContent')
    if sc is None:
        for c in res.get('content',[]):
            if c.get('type')!='text': continue
            t=c.get('text','')
            for candidate in (t,t.split('：',1)[-1]):
                try: sc=json.loads(candidate); break
                except ValueError: pass
            if sc is not None: break
    if not isinstance(sc,dict) or not isinstance(sc.get('items'),list): raise RuntimeError('Unrecognized response format')
    me,other=('dep','arrival') if direction=='0' else ('arr','departure')
    rows=[]
    for f in sc['items']:
        if not isinstance(f,dict) or not f.get('flightNumber') or not f.get(other+'Code') or not f.get(me+'PlanHour'): continue
        def field(k): return str(f.get(k) or '')[:100]
        apt=AIRPORT_DB.get(field(other+'Code').upper(),[])
        place=(apt[9] if len(apt)>9 and apt[9] else apt[5] if len(apt)>5 and apt[5] else field(other+'City') or field(other+'Name'))
        rows.append({'flight':field('flightNumber'),'code':field(other+'Code'),'place':place,'place_en':apt[7] if len(apt)>7 else '','date':field(me+'Date') or field('depDate'),'plan':field(me+'PlanHour'),'actual':field(me+'ActHour'),'estimated':field(me+'EstHour'),'terminal':field(me+'Terminal'),'status':field('flightStatus')})
    if sc['items'] and not rows: raise RuntimeError('Unrecognized flight fields')
    return sorted(rows,key=lambda r:(r['date'],r['plan'],r['flight']))


def fetch_airlabs(code, direction):
    key=get_airlabs_key()
    if not key:
        raise RuntimeError('AirLabs key not configured')
    from urllib.parse import urlencode
    from datetime import datetime, timezone
    rows=[]
    for offset in (0,):
        params={('dep_iata' if direction=='0' else 'arr_iata'):code,
                'api_key':key,'limit':50,'offset':offset}
        req=urllib.request.Request('https://airlabs.co/api/v9/schedules?'+urlencode(params),
                                   headers={'User-Agent':'LocalAirportBoard/2.0'})
        try:
            try: response=DIRECT.open(req,timeout=25)
            except urllib.error.HTTPError: raise
            except (urllib.error.URLError,TimeoutError): response=SYSTEM.open(req,timeout=30)
            with response: payload=json.loads(response.read(8*1024*1024))
        except urllib.error.HTTPError as e:
            raise RuntimeError('AirLabs HTTP '+str(e.code)) from None
        except (OSError,ValueError):
            raise RuntimeError('AirLabs network or response error') from None
        if not isinstance(payload,dict) or payload.get('error') or not isinstance(payload.get('response'),list):
            raise RuntimeError('AirLabs API error')
        batch=payload['response']
        for f in batch:
            if not isinstance(f,dict): continue
            me,other=('dep','arr') if direction=='0' else ('arr','dep')
            flight=f.get('flight_iata') or f.get('flight_icao')
            dest=f.get(other+'_iata')
            plan=f.get(me+'_time')
            if not flight or not dest or not plan: continue
            apt=AIRPORT_DB.get(str(dest).upper(),[])
            place=(apt[9] if len(apt)>9 and apt[9] else apt[5] if len(apt)>5 else dest)
            rows.append({'flight':str(flight),'code':str(dest),'place':place,
                'place_en':apt[7] if len(apt)>7 else str(dest),
                'date':str(plan)[:10], 'plan':str(plan),
                'actual':str(f.get(me+'_actual') or ''),
                'estimated':str(f.get(me+'_estimated') or ''),
                'terminal':str(f.get(me+'_terminal') or ''),
                'status':str(f.get('status') or '')})
        request=payload.get('request') or {}
        if isinstance(request,dict) and 'has_more' in request:
            if not request['has_more']: break
        elif len(batch)<50: break
        if not batch: break
    return sorted(rows,key=lambda r:(r['plan'],r['flight']))

lock=threading.Lock(); state={}; running=set()
CIRCUIT=DATA/'provider_cooldown.json'
try: cooldown=json.loads(CIRCUIT.read_text(encoding='utf-8'))
except (OSError,ValueError): cooldown={}
for code in AIRPORTS:
    try: state[code]=json.loads((DATA/(code+'.json')).read_text(encoding='utf-8'))
    except (OSError,ValueError): state[code]={}
    if not state[code].get('source'): state[code]['attempted']=0

VF_BASE_FILE=DATA/'HKG-provider-base.json'
try: hk_vf_base=json.loads(VF_BASE_FILE.read_text(encoding='utf-8'))
except (OSError,ValueError):
    try: hk_vf_base=json.loads((DATA/'HKG-variflight1-base.json').read_text(encoding='utf-8'))
    except (OSError,ValueError): hk_vf_base=None

def save_vf_base(base):
    global hk_vf_base
    hk_vf_base=base
    try:
        tmp=VF_BASE_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps(base,ensure_ascii=False),encoding='utf-8')
        tmp.replace(VF_BASE_FILE)
    except OSError: pass

def hkia_rows(snapshot):
    if not snapshot: return {}
    result={'dep':[], 'arr':[]}
    today=time.strftime('%Y-%m-%d',time.gmtime(time.time()+8*3600))
    for group in snapshot.get('groups',[]):
        if not isinstance(group,dict) or group.get('cargo') or group.get('date','')<today: continue
        direction='arr' if group.get('arrival') else 'dep'
        for f in group.get('list') or []:
            if not isinstance(f,dict): continue
            flights=[x.get('no','').replace(' ','') for x in f.get('flight',[]) if isinstance(x,dict) and x.get('no')]
            places=f.get('origin' if direction=='arr' else 'destination') or []
            if not flights or not places or not f.get('time'): continue
            codes=list(dict.fromkeys(str(p).strip().upper() for p in places if str(p).strip()))
            if not codes: continue
            code=codes[0]
            apt=AIRPORT_DB.get(code,[])
            place=apt[9] if len(apt)>9 and apt[9] else apt[5] if len(apt)>5 else code
            hall=str(f.get('hall') or '').upper() if direction=='arr' else ''
            terminal=f.get('terminal') or ''
            result[direction].append({'flight':flights[0], 'aliases':flights,
                'code':code,'codes':codes,'place':place,'place_en':apt[7] if len(apt)>7 else code,
                'date':group['date'],'plan':f['time'],'actual':'','estimated':'',
                'terminal':terminal, 'hall':hall,
                'belt':str(f.get('baggage') or '').strip() if direction=='arr' else '',
                'gate':f.get('gate') or '',
                'status':f.get('status') or ''})
    return {k:coalesce_routes(rows) for k,rows in result.items()}


def apply_hkg(snap, base):
    # Called with lock held. A saved VariFlight result is reused between half-hour requests.
    hk=hkia_rows(snap) if hkia_is_recent(snap) else {}
    if not all(hk.get(k) for k in ('dep','arr')): hk={}
    if hk: route_audit.observe(hk['dep'])
    if base and not 0 <= time.time()-base.get('updated',0) <= 3600: base=None
    if not hk and not base: return False
    stamp=__import__('datetime').datetime.fromisoformat(snap['fetched_at']).timestamp() if hk else 0
    entry=state['HKG']
    for k in ('dep','arr'):
        vr=base.get(k,[]) if base else []
        hr=hk.get(k,[])
        rows=merge_rows(vr,hr) if hr else list(vr)
        entry[k]={'rows':rows,'updated':max(stamp,base['updated'] if base else 0)}
    provider=base.get('provider','VariFlight 1') if base else ''
    source='HKIA + '+provider if hk and base else 'HKIA' if hk else provider
    entry.update(source=source,error='',fallback=False,hkia_synced_at=stamp,
                 provider_updated=base['updated'] if base else 0,
                 variflight_updated=base['updated'] if base else 0)
    return True


def save_board_state(code):
    p=DATA/(code+'.json'); tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(state[code],ensure_ascii=False),encoding='utf-8')
    tmp.replace(p)


def hkia_is_recent(snap):
    try:
        age=time.time()-__import__('datetime').datetime.fromisoformat(snap['fetched_at']).timestamp()
        return 0<=age<=1200
    except (TypeError,KeyError,ValueError):
        return False


def overnight():
    return (int(time.time())//3600+8)%24 < 7


def publish_hkia_snapshot(snap, force=False):
    # Both airport and weather reports are public official data.
    queue_hko_weather()
    # Publish completed snapshots without contacting any paid provider.
    try:
        if not snap or not all(hkia_rows(snap).values()): return
        with lock:
            if 'HKG' in running: return
            entry=state['HKG']
            stamp=__import__('datetime').datetime.fromisoformat(snap['fetched_at']).timestamp()
            if not hkia_is_recent(snap): return
            if not force and stamp <= entry.get('hkia_synced_at',0): return
            apply_hkg(snap,None if overnight() else hk_vf_base)
            try: save_board_state('HKG')
            except OSError: pass
    except (ValueError,KeyError,TypeError) as exc:
        print('HKIA publish failed:',type(exc).__name__,flush=True)


weather_running=set()
hko_weather_attempt=0
def update_hko_weather():
    try:
        weather=hko_weather.fetch()
        with lock:
            old=state['HKG'].get('weather') or {}
            # A different provider's cached timestamp must not block the HKO switch.
            if not str(old.get('source','')).startswith('HKO') or weather['observed']>=old.get('observed',0):
                state['HKG']['weather']=weather
                try:save_board_state('HKG')
                except OSError:pass
    except Exception as exc:
        print('HKO weather unavailable:',type(exc).__name__,flush=True)
    finally:
        with lock:weather_running.discard('HKG')

def queue_hko_weather():
    global hko_weather_attempt
    with lock:
        now=time.time()
        if 'HKG' in weather_running or now-hko_weather_attempt<60:return False
        if network_online() is False:return False
        hko_weather_attempt=now
        weather_running.add('HKG')
        threading.Thread(target=update_hko_weather,daemon=True).start()
        return True


def update_weather(code, key):
    try:
        sid,_=post({'jsonrpc':'2.0','id':1,'method':'initialize','params':{
            'protocolVersion':'2025-06-18','capabilities':{},
            'clientInfo':{'name':'local-airport-board','version':'1.0'}}},key=key)
        _,reply=post({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{
            'name':'getAirportWeatherBriefing','arguments':{'airportCode':code}}},sid,key=key)
        result=reply.get('result') or {}
        if result.get('isError'): return
        data=result.get('structuredContent')
        if not isinstance(data,dict): return
        weather=normalize_weather(data.get('item') or {})
        if weather:
            with lock:
                state[code]['weather']=weather
                try: save_board_state(code)
                except OSError: pass
    except Exception:
        # Keep the last observation with its original timestamp.
        pass
    finally:
        with lock: weather_running.discard(code)

gz_observation_attempt=0
gz_alert_attempt=0
def update_gz_weather(obs_due,alert_due):
    changes={}
    if obs_due:
        try:changes.update(gz_weather.fetch_observation())
        except Exception as e:print('Guangzhou station weather unavailable:',type(e).__name__,flush=True)
    if alert_due:
        try:changes.update(gz_weather.fetch_alerts())
        except Exception as e:print('Guangzhou warnings unavailable:',type(e).__name__,flush=True)
    try:
        if changes:
            with lock:
                prev=state['CAN'].get('weather') or {}
                # Retain observation and warning timestamps independently.
                if 'observed' in changes and str(prev.get('source','')).startswith('Guangzhou Weather') and changes['observed']<prev.get('observed',0):
                    for k in ('observed','wind_direction','wind_speed','wind_unit','temperature','rain_1h','precipitation','has_forecast','source','station'):changes.pop(k,None)
                if 'alert_observed' in changes and changes['alert_observed']<prev.get('alert_observed',0):
                    for k in ('alerts','alert_observed','alert_source'):changes.pop(k,None)
                state['CAN']['weather']={**prev,**changes}
                save_board_state('CAN')
    finally:
        with lock:weather_running.discard('CAN')

def queue_gz_weather(force=False):
    global gz_observation_attempt,gz_alert_attempt
    with lock:
        now=time.time()
        if 'CAN' in weather_running or network_online() is False:return False
        obs_due=now-gz_observation_attempt>=(60 if force else 300)
        alert_due=now-gz_alert_attempt>=60
        if not (obs_due or alert_due):return False
        if obs_due:gz_observation_attempt=now
        if alert_due:gz_alert_attempt=now
        weather_running.add('CAN')
        threading.Thread(target=update_gz_weather,args=(obs_due,alert_due),daemon=True).start()
        return True

def queue_weather(code, key):
    if code=='HKG':return queue_hko_weather()
    if code=='CAN':return queue_gz_weather()
    if overnight(): return
    with lock:
        if code in weather_running: return
        weather_running.add(code)
    threading.Thread(target=update_weather,args=(code,key),daemon=True).start()

def update(code, manual=False):
    if code=='HKG':queue_hko_weather()
    import hashlib
    errors=[]
    sources=[('VariFlight 1',get_key,fetch_variflight),
             ('VariFlight 2',get_key_2,fetch_variflight),
             ('AirLabs',get_airlabs_key,fetch_airlabs)]
    try:
        snap=None
        # HKIA supplies HKG-side times only. Remote boards retain provider times.
        try:
            collect_hkia(max_age=60 if manual else 120)
            candidate=load_latest()
            if not hkia_is_recent(candidate) or not all(hkia_rows(candidate).values()):
                raise ValueError('Incomplete or stale HKIA snapshot')
            snap=candidate
        except Exception as exc:
            errors.append('HKIA: '+type(exc).__name__)
        # The public official snapshot is authoritative when available; the
        # existing paid provider is an explicit manual fallback only.
        if code=='HKG' and snap:
            with lock: apply_hkg(snap,None if overnight() else hk_vf_base)
            return
        # During quiet hours only the public HKIA snapshot may be used.
        if overnight():
            with lock:
                if code=='HKG' and snap:
                    apply_hkg(snap,None)
                else:
                    state[code]['error']='Paid providers paused until 07:00 HKT'
            return
        seen=set()
        for name,credential,fetcher in sources:
            if overnight():
                with lock:
                    if code=='HKG' and snap: apply_hkg(snap,None)
                    else: state[code]['error']='Paid providers paused until 07:00 HKT'
                return
            if code=='HKG' and name=='VariFlight 2':
                with lock:
                    save_vf_base(None)
                    if snap and apply_hkg(snap,None): return
            try: key=credential()
            except Exception:
                errors.append(name+' credential unavailable'); continue
            if not key:
                errors.append(name+' key not configured'); continue
            if key in seen:
                errors.append(name+' duplicate key'); continue
            seen.add(key)
            fingerprint='v4:'+name+':'+hashlib.sha256(key.encode()).hexdigest()[:16]
            with lock: blocked=float(cooldown.get(fingerprint,0))>time.time()
            if blocked:
                errors.append(name+' temporarily paused'); continue
            try:
                if name.startswith('VariFlight'):
                    dep=fetcher(code,'0',key)
                    if overnight(): raise RuntimeError('Paid providers paused until 07:00 HKT')
                    arr=fetcher(code,'1',key)
                else:
                    dep=fetcher(code,'0')
                    if overnight(): raise RuntimeError('Paid providers paused until 07:00 HKT')
                    arr=fetcher(code,'1')
                if code=='HKG' and not (dep and arr):
                    raise RuntimeError('Incomplete HKG provider result')
            except Exception as e:
                msg=str(e) if isinstance(e,RuntimeError) else 'network or response error'
                errors.append(name+': '+msg)
                exhausted=any(x in msg for x in ('403','429','401','quota'))
                if exhausted or name=='AirLabs':
                    with lock:
                        cooldown[fingerprint]=time.time()+(21600 if exhausted else 300)
                        try: CIRCUIT.write_text(json.dumps(cooldown),encoding='utf-8')
                        except OSError: pass
                if code=='HKG' and name=='VariFlight 1':
                    with lock:
                        save_vf_base(None)
                        if snap and apply_hkg(snap,None): return
                continue
            if overnight():
                with lock:
                    if code=='HKG' and snap: apply_hkg(snap,None)
                    else: state[code]['error']='Paid providers paused until 07:00 HKT'
                return
            if name.startswith('VariFlight') and (dep or arr):
                queue_weather(code,key)
            now=time.time()
            if code=='HKG' and name=='VariFlight 1':
                with lock:
                    base={'dep':dep,'arr':arr,'updated':now,'provider':name}
                    save_vf_base(base)
                    if not apply_hkg(snap,base):
                        raise RuntimeError('No usable HKG data')
                break
            if code=='HKG':
                with lock:
                    base={'dep':dep,'arr':arr,'updated':now,'provider':name}
                    save_vf_base(base)
                    apply_hkg(None,base)
                    state[code]['fallback']=True
                break
            if not dep and not arr:
                errors.append(name+': empty board'); continue
            matched=False
            if snap:
                hk=hkia_rows(snap)
                dep,md=match_remote_hkia(dep,hk.get('arr',[]),code)
                arr,ma=match_remote_hkia(arr,hk.get('dep',[]),code)
                matched=md or ma
            stamp=__import__('datetime').datetime.fromisoformat(snap['fetched_at']).timestamp() if matched else 0
            with lock:
                state[code].update(dep={'rows':dep,'updated':now},
                    arr={'rows':arr,'updated':now},source=('HKIA + '+name if matched else name),
                    error='',fallback=bool(errors),hkia_synced_at=stamp,
                    provider_updated=now if matched else 0)
            break
        else:
            with lock: state[code]['error']='; '.join(errors)
    finally:
        with lock:
            try: save_board_state(code)
            except OSError: pass
            running.discard(code)


# HTTP reads and display animations never contact a flight provider.
SCHEDULE=DATA/'fetch_schedule.json'
try: schedule=json.loads(SCHEDULE.read_text(encoding='utf-8'))
except (OSError,ValueError): schedule={}
from hkia_archive import next_slot, run_scheduler as hkia_scheduler, collect as collect_hkia, load_latest

def next_board_slot(now):
    return next_slot(now, INTERVAL)

# Align existing schedules on migration. After downtime, wait for the next hour.
now=time.time()
if schedule.get('clock')!='shanghai-half-hour-day-v2' or schedule.get('HKG_next',0)<=now:
    schedule['HKG_next']=next_board_slot(now)
    schedule['clock']='shanghai-half-hour-day-v2'
schedule.setdefault('manual',{})

def save_schedule():
    tmp=SCHEDULE.with_suffix('.tmp')
    tmp.write_text(json.dumps(schedule),encoding='utf-8')
    tmp.replace(SCHEDULE)

CAN_PUBLIC_CACHE=DATA/'CAN-public-table.json'
CAN_PUBLIC_ATTEMPT=DATA/'CAN-public-attempt.json'
can_seen=0
try:
    saved_can=json.loads(CAN_PUBLIC_ATTEMPT.read_text(encoding='utf8'))
    can_next=float(saved_can.get('next',0))
    can_backoff=str(saved_can.get('backoff','access' if can_next-time.time()>can_public.INTERVAL else ''))
except (OSError,ValueError,TypeError):can_next=0;can_backoff=''
def can_set_next(stamp,backoff=''):
    global can_next,can_backoff
    can_next=stamp;can_backoff=backoff
    tmp=CAN_PUBLIC_ATTEMPT.with_suffix('.tmp')
    try:
        tmp.write_text(json.dumps({'next':stamp,'backoff':backoff}),encoding='utf8');tmp.replace(CAN_PUBLIC_ATTEMPT)
    except OSError:pass

def can_has_usable_base():
    # Existing cached rows within the upcoming six hours, not just historical rows.
    t=time.time()
    for d in ('dep','arr'):
        for r in state['CAN'].get(d,{}).get('rows',[]):
            try:
                minute=can_public.minute(r.get('plan'))
                if minute is None:continue
                dt=can_public.datetime.fromisoformat(r['date']).replace(tzinfo=can_public.TZ)+can_public.timedelta(minutes=minute)
                if t<dt.timestamp()<=t+21600:return True
            except (KeyError,ValueError,TypeError):continue
    return False

def network_online():
    try:
        import pythoncom, win32com.client
        pythoncom.CoInitialize()
        try:
            manager=win32com.client.Dispatch('{DCB00C01-570F-4A9B-8D69-199FDBA5723B}')
            return bool(manager.IsConnectedToInternet)
        finally: pythoncom.CoUninitialize()
    except Exception:
        # WinInet fallback for machines without pywin32.
        try:
            import ctypes
            flags=ctypes.c_ulong()
            return bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(flags),0))
        except Exception: return None


def update_can_public(allow_paid_fallback=False):
    try:
        data=can_public.capture(ROOT,CAN_PUBLIC_CACHE)
        print('CAN public refresh OK:',len(data['dep']['rows']),len(data['arr']['rows']),flush=True)
    except Exception as exc:
        # Only an explicit website access restriction incurs a one-hour cooldown.
        # Local reader faults and transport errors must not be mislabeled as bans.
        failure=getattr(exc,'kind','transient')
        if network_online() is False:failure='network'
        print('CAN public refresh failed:',failure,type(exc).__name__,str(exc)[:160],flush=True)
        with lock:
            can_set_next(time.time()+(3600 if failure=='access' else can_public.INTERVAL),failure)
            allow_paid=allow_paid_fallback and not can_public.read_cache(CAN_PUBLIC_CACHE) and not can_has_usable_base()
        if allow_paid and not overnight():
            update('CAN',manual=True)
    finally:
        with lock: running.discard('CAN')

def queue_can_public(allow_paid_fallback=False,reconnect=False):
    with lock:
        now=time.time()
        if 'CAN' in running:return False
        if network_online() is False:return False
        # Reconnect may bypass only ordinary polling delay or offline backoff.
        # A blocked source remains blocked, and a just-fetched snapshot is reused.
        if now<can_next and (not reconnect or can_backoff=='access'):return False
        if reconnect:
            latest=can_public.read_cache(CAN_PUBLIC_CACHE)
            if latest and now-float(latest.get('fetched_at',0))<60:return False
        can_set_next(now+can_public.INTERVAL)
        running.add('CAN')
        threading.Thread(target=update_can_public,args=(allow_paid_fallback,),daemon=True).start()
        return True

def can_scheduler():
    while True:
        # Public-only refresh while online, independent of the currently shown airport.
        # queue_can_public enforces the 15-minute interval and genuine access backoff.
        if network_online() is True:
            queue_can_public(False)
            queue_gz_weather()
        time.sleep(10)

def update_hkg_public():
    queue_hko_weather()
    try:
        collect_hkia(max_age=60)
        snap=load_latest()
        with lock:
            if snap and hkia_is_recent(snap):
                apply_hkg(snap,None if overnight() else hk_vf_base)
                save_board_state('HKG')
    except Exception as exc:
        print('HKIA public refresh failed:',type(exc).__name__,flush=True)
    finally:
        with lock:running.discard('HKG')

def queue_hkg_public():
    with lock:
        if 'HKG' in running or network_online() is False:return False
        running.add('HKG')
        threading.Thread(target=update_hkg_public,daemon=True).start()
        return True

def reconnect_scheduler(initial=True):
    # Poll Windows NLM locally (no HTTP probe). A stable online edge triggers one
    # public refresh per airport even while its page is not being displayed.
    was=None if initial else network_online()
    pending=False; last=0
    while True:
        online=network_online()
        if online is False:
            was=False;pending=False
        elif online is True:
            if was is not True:pending=True
            if pending and time.time()-last>=15:
                hkg_queued=queue_hkg_public()
                can_queued=queue_can_public(False,reconnect=True)
                queue_gz_weather(force=True)
                print('Internet online: HKIA queued=',hkg_queued,'CAN queued=',can_queued,'(running/fresh/cooldown may skip)',flush=True)
                pending=False;last=time.time()
            was=True
        time.sleep(10)


def queue_refresh(code, automatic=False, can_paid_fallback=False):
    if code=='CAN':
        queue_gz_weather(force=True)
        return queue_can_public(can_paid_fallback)

    with lock:
        now=time.time()
        if code in running: return False
        if automatic:
            if code!='HKG' or now<schedule['HKG_next']: return False
            hour=(int(now)//3600+8)%24
            if 0<=hour<7 or now-schedule['HKG_next']>60:
                # Skip missed runs after sleep or downtime.
                schedule['HKG_next']=next_board_slot(now)
                try: save_schedule()
                except OSError: pass
                return False
            schedule['HKG_next']=next_board_slot(now)
        else:
            # Manual refreshes are limited to one attempt per airport per five minutes.
            manual=schedule.setdefault('manual',{})
            if now-float(manual.get(code,0))<300: return False
            manual[code]=now
        try: save_schedule()
        except OSError:
            state[code]['error']='Unable to save fetch schedule'
            return False
        state[code]['attempted']=now
        running.add(code)
        if automatic and code=='HKG':
            threading.Thread(target=update_hkg_public,daemon=True).start()
        else:
            threading.Thread(target=update,args=(code,not automatic),daemon=True).start()
        return True

def scheduler():
    while True:
        queue_refresh('HKG',automatic=True)
        with lock: delay=schedule['HKG_next']-time.time()
        time.sleep(min(10,max(0.1,delay)))

def snapshot(code):
    global can_seen
    with lock:
        if code=='CAN':can_seen=time.time()
        result={**state[code],'loading':code in running,'interval':can_public.INTERVAL if code=='CAN' else INTERVAL,
                'airport_transitions':airport_watch.changes()}
    return can_public.overlay(result,CAN_PUBLIC_CACHE,AIRPORT_DB) if code=='CAN' else result

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def valid_host(self):
        return self.headers.get('Host','') in ('127.0.0.1:8380','localhost:8380')
    def do_OPTIONS(self):
        if not self.valid_host() or self.headers.get('Origin')!='null' or urlsplit(self.path).path not in ('/api/board','/api/refresh'):
            self.send_error(403); return
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin','null')
        self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers','X-Board-Token')
        self.send_header('Access-Control-Allow-Private-Network','true')
        self.send_header('Vary','Origin')
        self.end_headers()
    def do_POST(self):
        u=urlsplit(self.path)
        origin=self.headers.get('Origin')
        if not self.valid_host() or u.path!='/api/refresh' or origin not in (
                None,'null','http://127.0.0.1:8380','http://localhost:8380'):
            self.send_error(403); return
        try: expected=TOKEN_FILE.read_text(encoding='ascii').strip()
        except OSError: expected=''
        if not expected or not hmac.compare_digest(expected,self.headers.get('X-Board-Token','')):
            self.send_error(403); return
        code=parse_qs(u.query).get('airport',[''])[0]
        if code not in AIRPORTS:
            self.send_error(400); return
        queued=queue_refresh(code,can_paid_fallback=(code=='CAN' and parse_qs(u.query).get('fallback',['0'])[0]=='1'))
        with lock:
            retry_after=max(0, int((can_next-time.time() if code=='CAN' else 300-(time.time()-float(schedule.get('manual',{}).get(code,0))))+0.999))
            loading=code in running
        body=json.dumps({'queued':queued,'loading':loading,'retry_after':retry_after}).encode()
        self.send_response(200)
        if origin=='null': self.send_header('Access-Control-Allow-Origin','null')
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if not self.valid_host():
            self.send_error(403); return
        u=urlsplit(self.path)
        origin=self.headers.get('Origin')
        if origin not in (None,'null','http://127.0.0.1:8380','http://localhost:8380'):
            self.send_error(403); return
        if u.path=='/api/board' and (origin=='null' or self.headers.get('Sec-Fetch-Site') in ('cross-site','same-site')):
            try: expected=TOKEN_FILE.read_text(encoding='ascii').strip()
            except OSError: expected=''
            supplied=self.headers.get('X-Board-Token','')
            if not expected or not hmac.compare_digest(expected,supplied):
                self.send_error(403); return
        if u.path=='/health': body=b'FlightBoard-HTML-v5'; typ='text/plain'
        elif u.path=='/':
            if origin=='null': self.send_error(403); return
            token=TOKEN_FILE.read_text(encoding='ascii').strip()
            page=(ROOT/'index.html').read_text(encoding='utf-8')
            body=page.replace('__BOARD_TOKEN__',token).encode('utf-8'); typ='text/html; charset=utf-8'
        elif u.path=='/api/board':
            code=parse_qs(u.query).get('airport',['HKG'])[0]
            if code not in AIRPORTS: self.send_error(400); return
            body=json.dumps(snapshot(code),ensure_ascii=False).encode(); typ='application/json; charset=utf-8'
        else: self.send_error(404); return
        self.send_response(200)
        if origin=='null':
            self.send_header('Access-Control-Allow-Origin','null')
            self.send_header('Vary','Origin')
        self.send_header('Content-Type',typ); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)

server=ThreadingHTTPServer(('127.0.0.1',8380),Handler)
save_schedule()
threading.Thread(target=scheduler,daemon=True).start()
threading.Thread(target=can_scheduler,daemon=True).start()
threading.Thread(target=reconnect_scheduler,args=(not args.skip_initial_hkia,),daemon=True).start()
threading.Thread(target=hkia_scheduler,args=(publish_hkia_snapshot,not args.skip_initial_hkia),daemon=True).start()
airport_watch.start()
publish_hkia_snapshot(load_latest(), force=True) if hkia_is_recent(load_latest()) else None
print('Airport board: http://127.0.0.1:8380/  |  Ctrl+C to stop',flush=True)
if not args.no_browser: threading.Timer(.5,lambda:webbrowser.open('http://127.0.0.1:8380/')).start()
try: server.serve_forever()
except KeyboardInterrupt: pass
finally: server.server_close()
