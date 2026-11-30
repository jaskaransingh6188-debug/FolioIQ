"""Market data adapter: no fabricated fallback, bounded cache, timestamped daily bars."""
import math
import time
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Lock
import pandas as pd
import yfinance as yf
import directory
from fastapi import HTTPException

INDICES={'^NSEI':'NIFTY 50','^BSESN':'SENSEX','^NSEBANK':'NIFTY Bank'}
_cache={}; _lock=Lock()
def cached(key, ttl, loader):
    with _lock: entry=_cache.get(key)
    if entry and time.monotonic()-entry[0]<ttl: return entry[1]
    result=loader()
    with _lock:
        if len(_cache)>250: _cache.clear()
        _cache[key]=(time.monotonic(),result)
    return result

def ticker(symbol, exchange='NSE'):
    s=symbol.strip().upper(); ex=exchange.upper()
    if ex not in ('NSE','BSE') or not re.fullmatch(r'[A-Z0-9&_-]{1,20}(?:\.(?:NS|BO))?',s):
        raise HTTPException(422,'Use a valid NSE or BSE ticker.')
    if s.endswith(('.NS','.BO')):
        return s
    return s+('.NS' if ex=='NSE' else '.BO')

def finite(v):
    try:
        x=float(v); return x if math.isfinite(x) else None
    except (ValueError,TypeError): return None

def history(t):
    def load():
        try:
            h=yf.Ticker(t).history(period='1y',interval='1d',auto_adjust=False,timeout=8)
            h=h.dropna(subset=['Close']); h=h[h.Close>0]
            if len(h)<2: raise ValueError('No usable daily prices')
            return h
        except Exception as e: raise HTTPException(502,f'Yahoo Finance data unavailable for {t}. Retry or verify the symbol.') from e
    return cached(('history',t),120,load)

def quote(t):
    h=history(t); c=h.Close
    return {'ticker':t,'price':round(float(c.iloc[-1]),2),'daily_change_pct':round(float((c.iloc[-1]/c.iloc[-2]-1)*100),2),'data_as_of':str(h.index[-1].date()),'volume':finite(h.Volume.iloc[-1]),'source':'Yahoo Finance · daily bars'}

def fundamentals(t):
    def load():
        try:
            data=yf.Ticker(t).get_info() or {}
        except Exception: return {'available':False}
        keys=['marketCap','trailingPE','priceToBook','trailingEps','returnOnEquity','debtToEquity','totalRevenue','netIncomeToCommon','revenueGrowth','earningsGrowth','operatingCashflow','dividendYield','fiftyTwoWeekHigh','fiftyTwoWeekLow']
        d={k:finite(data.get(k)) for k in keys}; d.update({k:str(data.get(k) or '') for k in ['longName','sector','industry','longBusinessSummary','financialCurrency','currency']}); d['available']=any(d[k] is not None for k in keys); d['retrieved_at']=datetime.now(timezone.utc).isoformat(); return d
    return cached(('fundamentals',t),1800,load)

def stock_detail(symbol,exchange):
    t=ticker(symbol,exchange); h=history(t); q=quote(t); c=h.Close; f=fundamentals(t)
    q.update({'symbol':symbol,'exchange':exchange,'fundamentals':f,'bars':[{'date':str(i.date()),'open':finite(r.Open),'high':finite(r.High),'low':finite(r.Low),'close':finite(r.Close),'volume':finite(r.Volume)} for i,r in h.iterrows()], 'performance':{label:round(float((c.iloc[-1]/c.iloc[-1-n]-1)*100),2) if len(c)>n else None for label,n in [('1D',1),('1W',5),('1M',21),('3M',63),('6M',126)]}})
    return q

def overview():
    def one(item):
        t,name=item
        try: return {**quote(t),'name':name,'kind':'index','symbol':t}
        except HTTPException: return {'ticker':t,'symbol':t,'name':name,'kind':'index','error':'Data unavailable'}
    with ThreadPoolExecutor(max_workers=4) as pool:
        future=pool.submit(directory.daily_movers)
        indices=list(pool.map(one,INDICES.items()))
        movers=future.result()
    return {'indices':indices,**movers,'retrieved_at':datetime.now(timezone.utc).isoformat()}

def index_chart(symbol):
    if symbol not in INDICES: raise HTTPException(404,'Unknown market index')
    h=history(symbol)
    return {'name':INDICES[symbol],'bars':[{'date':str(i.date()),'open':finite(r.Open),'high':finite(r.High),'low':finite(r.Low),'close':finite(r.Close),'volume':finite(r.Volume)} for i,r in h.iterrows()]}
