import unittest
from relay import fresh, normalize, screening_market, serialize_packet
import json

def fixture():
    return {'ticker': {'data': {'volume':'12','last':'100','timestamp':'1000'}},
            'book': {'data': {'bids':[['99','2']], 'asks':[['101','3']], 'timestamp':'1000'}},
            'trades': {'data': [{'tid':1, 'price':'100', 'amount':'1', 'date':'1000'}]}}

class Tests(unittest.TestCase):
    def test_screening_preview_is_compact_and_not_executable(self):
        market = dict(normalize('bitstamp','BTC',fixture(),1100), status='ok')
        preview = screening_market(market)
        self.assertFalse(preview['execution_eligible'])
        self.assertEqual(preview['top_ask_amount'], '3')
        self.assertEqual(preview['sample_count'], 1)
        self.assertNotIn('trades', preview)
        packet = {'schema_version':1, 'mode':'public_market_data_only', 'collected_start':'a',
                  'collected_end':'b', 'max_age_seconds':900, 'run_id':'1', 'run_attempt':'1',
                  'markets':[market], 'screening':[preview], 'packet_id':'CRYPTO-test'}
        serialized = serialize_packet(packet)
        self.assertEqual(json.loads(serialized), packet)
        header = json.loads('\n'.join(serialized.splitlines()[:10]).rstrip(',')+'}')
        self.assertEqual(header['packet_id'], 'CRYPTO-test')
        self.assertEqual(header['screening'], [preview])
        self.assertNotIn('markets', header)

    def test_age_boundary(self):
        self.assertTrue(fresh(1000,1900))
        for value in (None,999,1901): self.assertFalse(fresh(value,1900))

    def test_independent_book_age(self):
        data = fixture()
        data['book']['data']['timestamp']='1'
        result = normalize('bitstamp','BTC',data,1100)
        self.assertIn('book_time_missing_stale_or_future',result['freshness_blockers'])
        self.assertFalse(result['execution_eligible'])

    def test_crossed_and_invalid(self):
        for price in ('102', 'NaN', '-1'):
            data = fixture()
            data['book']['data']['bids'][0][0]=price
            with self.assertRaises(ValueError): normalize('bitstamp','BTC',data,1100)

    def test_future_and_old_trade(self):
        for value in ('1200', '1'):
            data = fixture()
            data['trades']['data'][0]['date']=value
            self.assertIn('trade_stale_or_future',normalize('bitstamp','BTC',data,1100)['freshness_blockers'])

    def test_no_execution_authority(self):
        result = normalize('bitstamp','BTC',fixture(),1100)
        self.assertTrue(result['timestamp_checks_passed'])
        self.assertFalse(result['execution_eligible'])
        self.assertEqual(result['spread'],'2')

    def test_kraken_level_times_do_not_certify_snapshot(self):
        def wrap(v): return {'data':{'error':[], 'result':{'XXBTZEUR':v}}}
        data = {'ticker':wrap({'v':['1','2'],'c':['100']}),
                'book':wrap({'bids':[['99','2',1000]],'asks':[['101','3',1000]]}),
                'trades':wrap([['100','1',1000,'b','l','',5]])}
        result = normalize('kraken','BTC',data,1100)
        self.assertIsNone(result['book_timestamp'])
        self.assertFalse(result['timestamp_checks_passed'])
        self.assertEqual(result['volume_24h_base'],'2')

    def test_coinbase_missing_book_time(self):
        data = {'ticker':{'data':{'volume':'2','price':'100','time':'1970-01-01T00:16:40Z'}},
                'book':{'data':{'bids':[['99','2',1]],'asks':[['101','3',1]]}},
                'trades':{'data':[{'trade_id':1,'price':'100','size':'1','time':'1970-01-01T00:16:40Z'}]}}
        result = normalize('coinbase','BTC',data,1100)
        self.assertFalse(result['timestamp_checks_passed'])
        self.assertEqual(result['ticker_time_semantics'],'last_trade')

if __name__ == '__main__': unittest.main()
