"""Provider-backed equity discovery, independent of quote availability."""
import csv, gzip, io, json, re, time, os
from pathlib import Path
from datetime import datetime, timedelta, timezone
from threading import Lock
from urllib.request import Request, urlopen
import yfinance as yf

CACHE=Path(__file__).with_name('market_equity_directory_v2.json')
LOCK=Lock()
MEM=None
FAIL_AT=0
BASE='https://assets.upstox.com/market-quote/instruments/exchange/'

def fetch(url, timeout=8):
    with urlopen(Request(url,headers={'User-Agent':'Mozilla/5.0','Accept':'*/*'}),timeout=timeout) as r:
        data=r.read(40_000_001)
    if len(data)>40_000_000: raise ValueError('Response too large')
    return data

def clean(value): return str(value or '').strip()
def valid(symbol): return bool(re.fullmatch(r'[A-Z0-9&_-]{1,20}',symbol))
def ordinary_isin(isin):
    return bool(re.fullmatch(r'INE[A-Z0-9]{9}', isin)) and isin[7:9]=='01'

def rights_symbol(symbol):
    return bool(re.search(r'-RE\d*$',symbol))

def parse_instruments(records,exchange):
    out={}
    for x in records:
        if x.get('segment')!=exchange+'_EQ': continue
        isin=clean(x.get('isin')).upper()
        # INE prefix identifies company securities; exclude known non-equity types.
        kind=clean(x.get('instrument_type')).upper()
        if not ordinary_isin(isin) or kind in {'NCD','BOND','DEBT','PREF','PS','ETF','MF','GSEC','TBILL','REIT','INVIT'}: continue
        trading=clean(x.get('trading_symbol')).upper()
        token=clean(x.get('exchange_token'))
        symbol=token if exchange=='BSE' and token.isdigit() else trading
        if not valid(symbol) or rights_symbol(trading): continue
        out[symbol]={'symbol':symbol,'trading_symbol':trading,'name':clean(x.get('name')) or trading or symbol,'exchange':exchange,'series':kind,'source':'Upstox instrument directory'}
    return list(out.values())

def nse_csv_fallback():
    raw=fetch('https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv')
    reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    reader.fieldnames=[h.strip().upper() for h in reader.fieldnames or []]
    rows=[]
    for r in reader:
        symbol=clean(r.get('SYMBOL')).upper(); name=clean(r.get('NAME OF COMPANY'))
        if valid(symbol) and name and not rights_symbol(symbol) and ordinary_isin(clean(r.get('ISIN NUMBER') or r.get('ISIN')).upper()):
            rows.append({'symbol':symbol,'trading_symbol':symbol,'name':name,'exchange':'NSE','series':clean(r.get('SERIES')),'source':'NSE equity list'})
    if len(rows)<100: raise ValueError('Incomplete NSE equity list')
    return rows

def load_directory():
    global MEM,FAIL_AT
    with LOCK:
        if MEM is None:
            try: MEM=json.loads(CACHE.read_text(encoding='utf-8'))
            except (OSError,ValueError): MEM={'exchanges':{}}
        if time.time()-FAIL_AT<300: return MEM
        changed=False
        for ex in ('NSE','BSE'):
            previous=MEM['exchanges'].get(ex,{})
            if time.time()-previous.get('timestamp',0)<86400: continue
            try:
                raw=fetch(BASE+ex+'.json.gz')
                records=json.loads(gzip.decompress(raw) if raw[:2]==b'\x1f\x8b' else raw)
                rows=parse_instruments(records,ex)
                if len(rows)<100: raise ValueError('Incomplete directory')
                MEM['exchanges'][ex]={'rows':rows,'timestamp':time.time()}; changed=True
            except Exception:
                if ex=='NSE':
                    try:
                        rows=nse_csv_fallback(); MEM['exchanges'][ex]={'rows':rows,'timestamp':time.time()}; changed=True; continue
                    except Exception: pass
                FAIL_AT=time.time()
        if changed:
            try:
                tmp=CACHE.with_suffix('.tmp'); tmp.write_text(json.dumps(MEM,ensure_ascii=False),encoding='utf-8'); os.replace(tmp,CACHE)
            except OSError: pass
        return MEM

def normalize(s): return re.sub(r'[^a-z0-9]+',' ',s.lower()).strip()
def rank(row,q):
    qn=normalize(q); symbol=normalize(row['symbol']); trading=normalize(row.get('trading_symbol','')); name=normalize(row['name'])
    if not qn: return 5
    if qn in (symbol,trading): return 0
    if qn==name: return 1
    if symbol.startswith(qn) or trading.startswith(qn): return 2
    if name.startswith(qn): return 3
    if all(t in name or t in trading for t in qn.split()): return 4
    return None

def search(q,exchange='ALL',limit=30,offset=0):
    data=load_directory()['exchanges']; exs=['NSE','BSE'] if exchange=='ALL' else [exchange]
    rows=[r for ex in exs for r in data.get(ex,{}).get('rows',[])]
    matches=[(score,r) for r in rows if (score:=rank(r,q)) is not None]
    matches.sort(key=lambda x:(x[0],x[1]['name'],x[1]['exchange']))
    found=[r for _,r in matches]; source='Instrument directory'; fallback_error=False
    # Yahoo lookup supplements missing or incomplete directories. Never restrict lookup to movers.
    if q and (not found or any(ex not in data for ex in exs)):
        try:
            quotes=yf.Search(q,max_results=30,news_count=0,timeout=8).quotes
            seen={(r['exchange'],r['symbol']) for r in found}
            for item in quotes:
                t=clean(item.get('symbol')).upper(); ex='NSE' if t.endswith('.NS') else 'BSE' if t.endswith('.BO') else ''
                s=t[:-3]
                if ex not in exs or not valid(s) or rights_symbol(s) or item.get('quoteType')!='EQUITY' or (ex,s) in seen: continue
                found.append({'symbol':s,'trading_symbol':s,'name':clean(item.get('longname') or item.get('shortname')) or s,'exchange':ex,'source':'Yahoo Finance search'}); seen.add((ex,s))
            source+=' + Yahoo Finance search'
        except Exception: fallback_error=True
    counts={ex:len(data.get(ex,{}).get('rows',[])) for ex in exs}
    timestamps={ex:datetime.fromtimestamp(data[ex]['timestamp'],timezone.utc).isoformat() for ex in exs if ex in data}
    return {'results':found[offset:offset+limit],'total':len(found),'counts':counts,'directory_as_of':timestamps,'source':source,'partial':any(not n for n in counts.values()),'stale':any(time.time()-data[ex]['timestamp']>=86400 for ex in exs if ex in data),'lookup_error':fallback_error}

MOVERS_LOCK=Lock(); MOVERS=None; MOVERS_AT=0

def parse_daily(raw, names):
    reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))); reader.fieldnames=[x.strip().upper() for x in reader.fieldnames or []]
    if not {'SYMBOL','SERIES','DATE1','PREV_CLOSE','CLOSE_PRICE','TTL_TRD_QNTY'}.issubset(reader.fieldnames): raise ValueError('Unexpected NSE report')
    rows={}
    for r in reader:
        s=clean(r['SYMBOL']).upper(); series=clean(r['SERIES']).upper()
        if not valid(s) or rights_symbol(s) or series not in {'EQ','BE','BZ','SM','ST'}: continue
        if names and s not in names: continue
        try:
            prev=float(r['PREV_CLOSE']); close=float(r['CLOSE_PRICE']); vol=int(float(r['TTL_TRD_QNTY'])); date=datetime.strptime(clean(r['DATE1']).upper(),'%d-%b-%Y').date().isoformat()
            if prev<=0 or close<=0 or vol<=0: continue
            if not all(__import__('math').isfinite(v) for v in (prev,close)): continue
        except (TypeError,ValueError,OverflowError): continue
        row={'ticker':s+'.NS','symbol':s,'exchange':'NSE','name':names.get(s,s),'kind':'stock','price':round(close,2),'daily_change_pct':round((close/prev-1)*100,2),'volume':vol,'data_as_of':date,'source':'NSE daily report','series':series}
        if s not in rows or rows[s]['volume']<vol: rows[s]=row
    return list(rows.values())

def daily_movers():
    global MOVERS,MOVERS_AT
    with MOVERS_LOCK:
        if time.time()-MOVERS_AT<600 and MOVERS is not None: return MOVERS
        # Use the broad exchange report, not thousands of individual Yahoo quote requests.
        data=load_directory()['exchanges']; names={r['symbol']:r['name'] for r in data.get('NSE',{}).get('rows',[])}
        today=datetime.now(timezone(timedelta(hours=5,minutes=30))).date()
        for i in range(8):
            day=today-timedelta(days=i)
            if day.weekday()>=5: continue
            try:
                raw=fetch('https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_'+day.strftime('%d%m%Y')+'.csv',timeout=4)
                rows=parse_daily(raw,names)
                rows=[r for r in rows if r['data_as_of']<=today.isoformat()]
                if len(rows)<100: continue
                latest=max(r['data_as_of'] for r in rows); rows=[r for r in rows if r['data_as_of']==latest]
                MOVERS={'stocks':rows,'coverage':f'NSE daily report · {len(rows):,} securities with usable prices · {latest}'+(' · Matched to instrument directory' if names else ' · Equity-series report, may include non-company securities'),'movers_as_of':latest,'movers_error':None}; MOVERS_AT=time.time(); return MOVERS
            except Exception: continue
        MOVERS_AT=time.time()
        if MOVERS and MOVERS['stocks']:
            return {**MOVERS,'movers_error':'Latest NSE report unavailable; showing previously retrieved session.'}
        MOVERS={'stocks':[],'coverage':'NSE daily report unavailable. Stock search and individual research remain separate.','movers_as_of':None,'movers_error':'Unable to retrieve the exchange daily report. Retry later.'}; return MOVERS
