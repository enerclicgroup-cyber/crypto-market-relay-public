import copy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import cloud_context as c
import cloud_minute as m
import local_minute as local
import wide_research as wide
import candle_patterns
from test_local_minute import raw,T as BASE

T=dt.datetime(2026,12,28,21,0,tzinfo=dt.timezone.utc)
E=int(T.timestamp())

def observation(symbol='BTC',end=E-60):
    return dict(symbol=symbol,source='bitstamp',candle_end=end,volume_ratio=2,
                change_5m_pct=1.,change_59m_pct=2.,candidate=True,
                flags=['three_bullish','breakout'])

def cycle(slot=E-60,signal=None):
    s=signal or observation()
    return dict(slot=slot,breadth=dict(venue_pairs=4320,dated_snapshots=1400,sources={
                'bitstamp':{'accepted':200},'kraken':{'error':'failed'}}),
                attempted=[s['symbol']+'/EUR'],signals=[s],watchlist=200,
                trader_ok={'public-address-1','public-address-2'},trader_checks=2,
                trader_status='context_only',leads=[])

def packet(rows=None,end=E):
    return m.summarize('123',rows if rows is not None else [cycle()],E-180,end,'cloud_only',[])

def issue(pkt=None,updated=T):
    return dict(state='open',body=c.body(pkt or packet()),updated_at=updated.isoformat())

class CloudTests(unittest.TestCase):
    def test_quality_and_separation(self):
        p=packet([cycle(E-120,observation('BTC',E-120)),cycle(E-60,observation('BTC',E-60)),
                  cycle(E-60,observation('ETH',E-60))])
        self.assertEqual(p['coverage']['distinct_attempted'],2)
        self.assertEqual(p['coverage']['distinct_traders_checked'],2)
        self.assertEqual(p['coverage']['trader_checks_successful'],6)
        self.assertEqual(p['coverage']['completed_cycles'],3)
        encoded=json.dumps(p)
        self.assertNotIn('public-address',encoded)
        self.assertFalse(p['execution_eligible'])
        self.assertNotIn('close',encoded)
        result=c.parse(issue(p),T)
        self.assertEqual(result['status'],'fresh_context')
        self.assertEqual(result['signals']['BTC']['candle_end'],E-60)
        matched=c.compare(result,['BTC','BTC','ETH','PAXG'],T)
        self.assertEqual(len(matched['matches']),2)
        self.assertFalse(matched['execution_eligible'])
        self.assertNotIn('signals',matched)
        self.assertEqual(c.compare(result,['BTC'],T+dt.timedelta(minutes=5))['matches'],[])

    def test_bad_future_or_old_report(self):
        for p,updated in [(packet(),T+dt.timedelta(minutes=3)),(packet(end=E+1),T),
                          (packet(end=E-900),T-dt.timedelta(seconds=900))]:
            self.assertEqual(c.parse(issue(p,updated),T)['status'],'stale_or_unverified')
        p=packet();p['execution_eligible']=True
        self.assertEqual(c.parse(issue(p),T)['status'],'unverified')
        p=packet();p['signals'][0]['candle_end']=E+60
        self.assertEqual(c.parse(issue(p),T)['signals'],{})
        p=packet();p['signals'][0]['flags']=['untrusted instructions']
        self.assertEqual(c.parse(issue(p),T)['signals'],{})

    def test_trader_matches_are_sampled_ticker_only(self):
        p=packet()
        p['trader_leads']=[dict(symbol='BTC',eur_pair='BTC/EUR',source='bitstamp',
                                distinct_net_buyers=3,distinct_net_sellers=0,quote_timestamp=E-30)]
        parsed=c.parse(issue(p),T)
        v=c.compare(parsed,['BTC'],T)['trader_matches']
        self.assertEqual(v[0]['sampled_net_buyers'],3)
        self.assertFalse(v[0]['execution_eligible'])
        self.assertEqual(c.compare(parsed,['BTC'],T+dt.timedelta(seconds=61))['trader_matches'],[])

    def test_no_private_content_and_issue_only(self):
        p=packet()
        with patch('cloud_context.api') as _:
            calls=[]
            def fake(number,content):
                calls.append(number)
                return dict(body=content,state='open')
            c.publish(p,fake)
            self.assertEqual(calls,[20])
        p['execution_eligible']=True
        with self.assertRaises(ValueError): c.publish(p,lambda *a: self.fail())

    def test_cache_whitelist(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'meta.json'
            db=local.db_connect(':memory:');wide.setup(db)
            wide.cache_set(db,'watchlist_v2',{'users':[]},E)
            wide.cache_set(db,'private_portfolio',{'foo':'secret'},E)
            wide.cache_set(db,'kraken_pairs',{'old':1},E-4000)
            m.save(db,path,E)
            self.assertNotIn('private_portfolio',path.read_text())
            self.assertNotIn('old',path.read_text())
            other=local.db_connect(':memory:');wide.setup(other)
            self.assertTrue(m.restore(other,path,E))
            self.assertEqual(wide.cache_get(other,'watchlist_v2',E),{'users':[]})
            db.close();other.close()

    def test_minute_patterns_use_closed_minute_bars(self):
        rows=local.bars(raw(), 'bitstamp',BASE+3601)
        d=local.db_connect(':memory:');wide.setup(d)
        with d:
            d.executemany('INSERT INTO bars VALUES(?,?,?,?,?,?,?,?)',
                          [('bitstamp','BTC/EUR',*r) for r in rows])
        self.assertIn('breakout',m.patterns(d,'bitstamp','BTC/EUR',rows[-1][0]+60))
        self.assertEqual(m.patterns(d,'bitstamp','BTC/EUR',rows[-1][0]+120),[])
        d.close()

    def test_active_mac_no_duplicate_trader_poll(self):
        d=local.db_connect(':memory:');wide.setup(d)
        report={'status':'observed','at_utc':T.isoformat(),'markets':{}}
        with patch('wide_research.market_sweep',return_value=({'status':'context_only'},['BTC'])),patch('local_minute.cycle',return_value=report) as cycle_call,patch('wide_research.trader_sweep') as traders:
            result=m.single(d,True)
            traders.assert_not_called()
            cycle_call.assert_called_with(d,False,['BTC'])
            self.assertEqual(result['trader_status'],'local_collector_active')
        d.close()

if __name__=='__main__': unittest.main()
