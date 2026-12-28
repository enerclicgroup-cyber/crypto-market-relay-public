import sqlite3
import time
import unittest
from unittest.mock import patch
import local_minute as m

T=1798398000
T-=T%60

def raw(source='bitstamp', future=True):
    seq=[dict(timestamp=T+i*60,open=100,high=101,low=99,close=100,volume=2) for i in range(60)]
    seq[-1].update(open=100,high=102,low=100,close=101.8,volume=5)
    if future: seq.append(dict(timestamp=T+3600,open=100,high=999,low=1,close=999,volume=999))
    if source=='bitstamp': return {'data':{'ohlc':seq}}
    return {'error':[],'result':{'XXBTZEUR':[[r['timestamp'],r['open'],r['high'],r['low'],r['close'],100,r['volume'],1] for r in seq],'last':T+3600}}

def market(t,source='bitstamp'):
    return dict(status='ok',exchange=source,bid='100',ask='100.1',bids=[['100','40',t-3]],
                asks=[['100.1','40',t-4]],latest_trade_timestamp=t-5,
                book_timestamp=t-2 if source=='bitstamp' else None,
                ticker_timestamp=t-3 if source=='bitstamp' else None,volume_24h_base='100')

class LocalTests(unittest.TestCase):
    def test_closed_and_fresh(self):
        for source in ('bitstamp','kraken'):
            x=m.bars(raw(source),source,T+3601)
            self.assertEqual(len(x),60)
            self.assertEqual(x[-1][4],101.8)
            self.assertTrue(m.detect(x)['candidate'])
        with self.assertRaises(ValueError): m.bars(raw(future=False),'bitstamp',T+3800)
        data=raw(); data['data']['ohlc'].pop(9)
        with self.assertRaises(ValueError): m.bars(data,'bitstamp',T+3601)

    def test_no_candidate_without_volume(self):
        data=raw(); data['data']['ohlc'][-2]['volume']=2
        self.assertFalse(m.detect(m.bars(data,'bitstamp',T+3601))['candidate'])

    def test_depth_time_and_spread(self):
        self.assertEqual(m.liquidity(market(T),T)['timestamp_status'],'dated_book_and_ticker')
        self.assertEqual(m.liquidity(market(T,'kraken'),T)['timestamp_status'],'level_times_only_snapshot_unverified')
        for change in (dict(latest_trade_timestamp=T-91),dict(book_timestamp=T+2),
                       dict(ask=102),dict(bids=[['100','1',T-3]])):
            with self.assertRaises(ValueError): m.liquidity(dict(market(T),**change),T)

    def test_quota_and_dedup(self):
        d=m.db_connect(':memory:')
        for i in range(3):
            self.assertTrue(m.reserve(d,{'alert_id':str(i)},T+i*1800))
        self.assertFalse(m.reserve(d,{'alert_id':'4'},T+5400))
        self.assertFalse(m.reserve(d,{'alert_id':'0'},T+86400))
        self.assertTrue(m.reserve(d,{'alert_id':'4'},T+86400))
        d.close()

    def test_unavailable_primary_uses_alternative(self):
        with patch('local_minute.time.time',return_value=T+3601),patch('local_minute.relay.fetch',
             side_effect=[OSError('unavailable'),{'data':raw('kraken'),'sha256':'x','cache_age':None}]):
            s,r,_,e=m.series('BTC')
            self.assertEqual(s,'kraken'); self.assertEqual(len(r),60); self.assertIn('bitstamp',e)

    def test_no_publish_at_deadline(self):
        d=m.db_connect(':memory:')
        with patch('local_minute.DEADLINE',T),patch('local_minute.time.time',return_value=T),patch('local_minute.publish') as p:
            self.assertEqual(m.cycle(d,True)['status'],'deadline')
            p.assert_not_called()
        d.close()

    def test_observation_only(self):
        d=m.db_connect(':memory:')
        rows=m.bars(raw(),'bitstamp',T+3601)
        with patch('local_minute.time.time',return_value=T+3601),patch('local_minute.series',return_value=('bitstamp',rows,'x',{})),patch('local_minute.relay.collect_market',return_value=market(T+3601)),patch('local_minute.publish') as p:
            report=m.cycle(d,False); p.assert_not_called()
            for item in report['markets'].values():
                if 'alert' in item: self.assertFalse(item['alert']['execution_eligible'])
        d.close()

    def test_expired_after_market_collection_is_not_dispatched(self):
        d=m.db_connect(':memory:')
        rows=m.bars(raw(),'bitstamp',T+3601)
        with patch('local_minute.time.time',side_effect=[T+3601,T+3700]),patch('local_minute.series',return_value=('bitstamp',rows,'x',{})),patch('local_minute.relay.collect_market',return_value=market(T+3700)),patch('local_minute.publish') as p:
            m.cycle(d,True);p.assert_not_called()
        d.close()
