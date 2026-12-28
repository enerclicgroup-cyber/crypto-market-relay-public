"""Read-only, dated cloud minute research. Never a source of execution prices."""
import datetime as dt
import json
import math
import os
import re
import subprocess
from common import stamp
from collector_presence import REPO

ISSUE=20
SCHEMA='cloud-minute-research-v1'
MAX_REPORT_AGE=720
MAX_SIGNAL_AGE=300
UTC=dt.timezone.utc
SOURCES={'bitstamp','kraken'}
FLAGS={'three_bullish','three_bearish','morning_star','evening_star',
       'bullish_engulfing','bearish_engulfing','bullish_fvg','bearish_fvg',
       'breakout','breakdown','breakout_retest','sweep_reclaim','failed_breakout',
       'double_bottom','double_top','doji'}


def api(issue, body=None):
    cmd=['gh','api','--hostname','github.com','--method','GET' if body is None else 'PATCH',
         f'repos/{REPO}/issues/{issue}']
    if body is not None: cmd+=['--input','-']
    p=subprocess.run(cmd,input=json.dumps({'body':body}) if body is not None else None,
                     capture_output=True,text=True,timeout=8,
                     env={**os.environ,'GH_PROMPT_DISABLED':'1'})
    if p.returncode: raise RuntimeError('issue access unavailable')
    return json.loads(p.stdout)


def body(packet):
    return ("Collecte cloud publique : observation uniquement, aucun prix d'exécution, "
            "aucune donnée de compte ni instruction de marché.\n\n```json\n"+
            json.dumps(packet,ensure_ascii=False,allow_nan=False,separators=(',',':'))+"\n```")


def publish(packet, request=api):
    if packet.get('execution_eligible') is not False or packet.get('schema')!=SCHEMA:
        raise ValueError('invalid report')
    content=body(packet)
    if len(content.encode())>48_000:
        raise ValueError('bounded report')
    response=request(ISSUE,content)
    if response.get('body')!=content or response.get('state')!='open':
        raise RuntimeError('publication unconfirmed')
    return response


def nonnegative(x, maximum):
    if type(x) is not int or not 0<=x<=maximum: raise ValueError('count')
    return x


def parse(issue, t):
    """Treat GitHub body as untrusted data; return only validated fields."""
    try:
        if issue['state']!='open': raise ValueError('issue')
        blob=issue['body']
        if len(blob)>48_000: raise ValueError('large')
        p=json.loads(blob.split('```json\n',1)[1].split('\n```',1)[0])
        if p['schema']!=SCHEMA or p.get('execution_eligible') is not False:
            raise ValueError('schema')
        if p.get('status')=='awaiting_first_run':
            return dict(status='awaiting_first_run',execution_eligible=False)
        if p['status'] not in ('observed','partial','no_valid_data'): raise ValueError('status')
        end=stamp(p['completed_at_utc'])
        updated=stamp(issue['updated_at'])
        elapsed=(t-end).total_seconds()
        if not 0<=elapsed<=MAX_REPORT_AGE or abs((updated-end).total_seconds())>120 or updated>t:
            return dict(status='stale_or_unverified',execution_eligible=False)
        if not re.fullmatch(r'\d+',str(p['run_id'])): raise ValueError('run')
        cov=p['coverage']
        counts={k:nonnegative(cov[k],cap) for k,cap in
                [('completed_cycles',5),('distinct_attempted',120),('distinct_with_data',120),
                 ('venue_pairs',100_000),('dated_snapshots',100_000),('watchlist',200),
                 ('trader_checks_successful',40),('distinct_traders_checked',40)]}
        if counts['distinct_with_data']>counts['distinct_attempted']: raise ValueError('coverage')
        last_slot=nonnegative(p['last_slot_utc'],int(t.timestamp()))
        if last_slot%60 or last_slot>int(end.timestamp()): raise ValueError('slot')
        if not isinstance(p['signals'],list) or len(p['signals'])>120: raise ValueError('signals')
        signals={}
        for row in p['signals']:
            try:
                sym=row['symbol']; source=row['source']; ts=row['candle_end']
                if not re.fullmatch(r'[A-Z0-9]{1,20}',sym) or source not in SOURCES:
                    continue
                if type(ts) is not int or ts%60 or not 0<=t.timestamp()-ts<=MAX_SIGNAL_AGE or ts>end.timestamp():
                    continue
                vals={k:float(row[k]) for k in ('volume_ratio','change_5m_pct','change_59m_pct')}
                if not all(math.isfinite(v) for v in vals.values()) or vals['volume_ratio']<0:
                    continue
                flags=row['flags']
                if not isinstance(flags,list) or any(x not in FLAGS for x in flags):
                    continue
                if type(row['candidate']) is not bool: continue
                obs=dict(symbol=sym,source=source,candle_end=ts,candidate=row['candidate'],
                         flags=sorted(set(flags)),**vals,execution_eligible=False)
                if sym not in signals or ts>signals[sym]['candle_end']: signals[sym]=obs
            except (KeyError,ValueError,TypeError,OverflowError): continue
        leads={}
        for lead in p.get('trader_leads',[])[:20]:
            try:
                sym=lead['symbol']; ts=float(lead['quote_timestamp'])
                if (not re.fullmatch(r'[A-Z0-9]{1,20}',sym) or lead['eur_pair']!=sym+'/EUR'
                    or lead['source'] not in {'bitstamp','kraken','okx','gate'}
                    or not 0<=t.timestamp()-ts<=90 or ts>end.timestamp()): continue
                buyers=nonnegative(lead['distinct_net_buyers'],200)
                sellers=nonnegative(lead['distinct_net_sellers'],200)
                if not 2<=buyers+sellers<=200: continue
                leads[sym]=dict(symbol=sym,source=lead['source'],quote_timestamp=ts,
                                sampled_net_buyers=buyers,sampled_net_sellers=sellers,
                                direction='buy_bias' if buyers>sellers else 'sell_bias' if sellers>buyers else 'mixed',
                                mode='ticker_match_research_only',execution_eligible=False)
            except (KeyError,ValueError,TypeError,OverflowError): continue
        backoff=p.get('trader_rate_limit_at')
        if type(backoff) not in (int,float) or not 0<=t.timestamp()-backoff<300:
            backoff=None
        return dict(status='fresh_context' if signals else 'no_recent_signal_data',
                    collection_status=p['status'],run_id=str(p['run_id']),
                    completed_at_utc=end.isoformat(),age_seconds=round(elapsed,1),
                    last_slot_utc=last_slot,coverage=counts,signals=signals,trader_leads=leads,trader_rate_limit_at=backoff,
                    execution_eligible=False)
    except (KeyError,ValueError,TypeError,IndexError,AttributeError,OverflowError):
        return dict(status='unverified',execution_eligible=False)


def read(t):
    if not os.environ.get('GH_TOKEN'):
        return dict(status='not_configured',execution_eligible=False)
    try: return parse(api(ISSUE),t)
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):
        return dict(status='unavailable',execution_eligible=False)


def compare(context,symbols,at):
    # Revalidate individual candle ages at the time of the decision journal.
    report={k:v for k,v in context.items() if k not in ('signals','trader_leads')}
    if 'completed_at_utc' in context and not 0<=(at-stamp(context['completed_at_utc'])).total_seconds()<=MAX_REPORT_AGE:
        report['status']='stale_or_unverified'
        report['matches']=[]
        report['trader_matches']=[]
        report['mode']='observation_sans_effet_sur_ordres'
        return report
    signals=context.get('signals',{})
    report['matches']=[signals[s] for s in dict.fromkeys(symbols) if s in signals
                       and 0<=at.timestamp()-signals[s]['candle_end']<=MAX_SIGNAL_AGE]
    leads=context.get('trader_leads',{})
    report['trader_matches']=[leads[s] for s in dict.fromkeys(symbols) if s in leads
                              and 0<=at.timestamp()-leads[s]['quote_timestamp']<=90]
    report['mode']='observation_sans_effet_sur_ordres'
    report['caveat']='Correspondance de libellé EUR seulement; autre lieu, pas un prix exécutable ni une validation statistique.'
    return report
