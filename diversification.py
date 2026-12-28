"""Read-only public historical market coverage. Never a source of order prices."""
import csv
import io
import json
from datetime import datetime, date, timedelta
from urllib.request import urlopen, Request
from common import UTC, finite

SERIES={'SPY':'spy.us','QQQ':'qqq.us','AAPL':'aapl.us','MSFT':'msft.us',
        'NVDA':'nvda.us','MU':'mu.us','STM':'stm.fr','IFX':'ifx.de','GOLD_USD':'xauusd'}
# Public website feed, not an SLA-backed API; no credentials or challenges bypassed.
BACKUP={'SPY':('SPY','USD'),'QQQ':('QQQ','USD'),'AAPL':('AAPL','USD'),
        'MSFT':('MSFT','USD'),'NVDA':('NVDA','USD'),'MU':('MU','USD'),
        'STM':('STMPA.PA','EUR'),'IFX':('IFX.DE','EUR'),
        'GOLD_USD':('XAUUSD=X','USD')}
ECB='https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?format=csvdata&lastNObservations=5'


def read_csv(url):
    with urlopen(Request(url,headers={'User-Agent':'MarketResearch/1.0','Accept':'text/csv'}),timeout=7) as r:
        raw=r.read(3_000_001)
    if len(raw)>3_000_000: raise ValueError('size')
    return list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))


def read_chart(url):
    with urlopen(Request(url,headers={'User-Agent':'MarketResearch/1.0','Accept':'application/json'}),timeout=7) as r:
        raw=r.read(1_000_001)
    if len(raw)>1_000_000: raise ValueError('size')
    return json.loads(raw)


def latest_chart(raw, symbol, currency, at):
    chart=raw['chart']
    if chart.get('error'): raise ValueError('provider error')
    result,=chart['result']
    meta=result['meta']
    if meta['symbol']!=symbol or meta['currency']!=currency or result['meta'].get('dataGranularity')!='1d':
        raise ValueError('instrument mismatch')
    from zoneinfo import ZoneInfo
    tz=ZoneInfo(meta['exchangeTimezoneName'])
    data=result['indicators']['quote'][0]
    times=result['timestamp']; closes=data['close']; vs=data.get('volume',[None]*len(times))
    if not len(times)==len(closes)==len(vs): raise ValueError('length mismatch')
    rows=[]
    for seconds,close,volume in zip(times,closes,vs):
        observed=datetime.fromtimestamp(finite(seconds),UTC)
        if observed>at: raise ValueError('future')
        if close is None: continue
        rows.append(dict(Date=observed.astimezone(tz).date().isoformat(),Close=close,Volume=volume))
    item=latest(rows,at)
    item.update(exchange_timezone=meta['exchangeTimezoneName'],currency=currency,
                granularity='1d',close_certified=False)
    return item


def latest(rows,at,fx=False):
    found=[]
    for row in rows:
        day=date.fromisoformat(row['TIME_PERIOD' if fx else 'Date'])
        if day>at.date(): raise ValueError('future')
        value=finite(row['OBS_VALUE' if fx else 'Close'])
        if value<=0: raise ValueError('invalid price')
        vol=None
        if not fx and row.get('Volume') not in ('',None):
            vol=finite(row['Volume'])
            if vol<0: raise ValueError('volume')
        found.append((day,value,vol))
    if not found: raise ValueError('empty')
    if len({a[0] for a in found})!=len(found): raise ValueError('duplicate')
    day,value,vol=max(found)
    return dict(observation_date=str(day),value=value,volume=vol,age_days_calendar=(at.date()-day).days,
                tick_timestamp=None,spread=None,executable=False,status='daily_reference_only')


def probe(fetch=read_csv, backup_fetch=read_chart):
    result=[]
    today=datetime.now(UTC).date()
    start=(today-timedelta(days=60)).strftime('%Y%m%d')
    items=[(sym,'stooq','https://stooq.com/q/d/l/?s='+code+'&i=d&d1='+start,False) for sym,code in SERIES.items()]
    items.append(('EURUSD','ECB',ECB,True))
    for sym,source,url,fx in items:
        try:
            rows=fetch(url); at=datetime.now(UTC)
            item=latest(rows,at,fx)
        except (OSError,ValueError,KeyError,TypeError,UnicodeError) as exc:
            at=datetime.now(UTC);item=dict(status='unavailable_or_invalid',error=type(exc).__name__,executable=False)
        result.append(dict(symbol=sym,source=source,retrieved_utc=at.isoformat(),**item))
        if item['status']=='unavailable_or_invalid' and sym in BACKUP:
            code,currency=BACKUP[sym]
            try:
                from urllib.parse import quote
                raw=backup_fetch('https://query1.finance.yahoo.com/v8/finance/chart/'+quote(code,safe='')+'?range=1mo&interval=1d')
                at=datetime.now(UTC)
                alternate=latest_chart(raw,code,currency,at)
            except (OSError,ValueError,KeyError,TypeError,UnicodeError,IndexError,OverflowError) as exc:
                at=datetime.now(UTC)
                alternate=dict(status='unavailable_or_invalid',error=type(exc).__name__,executable=False)
            result.append(dict(symbol=sym,source='yahoo_public_chart',retrieved_utc=at.isoformat(),**alternate))
    return dict(mode='daily_research_only',execution_eligible=False,observations=result,
                limits='No certified intraday tick, depth, FX execution or historical spread. No signal or orders.')

if __name__=='__main__': print(json.dumps(probe(),ensure_ascii=False,allow_nan=False,indent=2))
