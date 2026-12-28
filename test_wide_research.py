import copy
import unittest
from unittest.mock import patch
import local_minute as local
import wide_research as w
import trader_observer as tr

T=1798398000
T-=T%60

def stamp_row(pair='BTC/EUR',**changes):
    return dict(last='100',high='102',low='95',vwap='100',volume='10000',
                bid='99.95',ask='100.05',timestamp=str(T),percent_change_24='1',
                market_type='SPOT',pair=pair,**changes)

def leader(i):
    return dict(ethAddress='0x'+f'{i:040x}',accountValue=str(10000+i*100),
                windowPerformances=[['week',dict(pnl=str(100+i),roi=str(.1+i/10000),vlm='50000')],
                                    ['month',dict(pnl=str(200+i),roi=str(.2+i/10000),vlm='100000')]])

class WideTests(unittest.TestCase):
    def test_bulk_spot_and_timestamp(self):
        a=stamp_row(); b=dict(a,market_type='PERPETUAL'); c=dict(a,pair='ETH/EUR',timestamp=str(T-100))
        rows,n=w.parse_bitstamp([a,b,c],T)
        self.assertEqual(n,1)
        self.assertEqual([x['timing'] for x in rows],['dated_snapshot','stale_or_future_snapshot'])
        self.assertTrue(all(not x['execution_eligible'] for x in rows))

    def test_kraken_missing_timestamp_not_fabricated(self):
        row={'a':['100.05'],'b':['99.95'],'c':['100'],'v':['100','1000'],'p':['100','100'],'o':'98'}
        meta={'X':dict(wsname='XBT/EUR',status='online',aclass_base='currency',aclass_quote='currency')}
        rows,n=w.parse_kraken({'error':[],'result':{'X':row,'unknown':row}},meta,T)
        self.assertEqual(n,1)
        self.assertEqual(rows[0]['pair'],'BTC/EUR')
        self.assertIsNone(rows[0]['event_time'])
        self.assertEqual(rows[0]['timing'],'exchange_tick_time_unavailable')

    def test_focus_wide_unique_excludes_stale_non_eur(self):
        rows=[w.normalized('bitstamp',f'COIN{i}/EUR',100,99.95,100.05,1e6,T,T,1) for i in range(50)]
        rows+= [w.normalized('kraken','COIN1/USD',100,99.95,100.05,1e9,None,T,2),
                w.normalized('bitstamp','STALE/EUR',100,99.95,100.05,10000,T-500,T,1)]
        out=w.choose_focus(rows,slot=T)
        self.assertEqual(len(out),24)
        self.assertEqual(len(set(out)),24)
        self.assertNotIn('STALE',out)
        self.assertIn('BTC',out)
        self.assertNotEqual(w.choose_focus(rows,slot=T+120),out)

    def test_roster_covers_100_in_five_slots_not_100_requests_per_minute(self):
        rows=[w.normalized('bitstamp',f'COIN{i}/EUR',100,99.95,100.05,1e6,T,T,1) for i in range(150)]
        d=local.db_connect(':memory:');w.setup(d)
        start=T-T%300
        seen=set()
        for i in range(5):
            out,n=w.rotating_focus(d,rows,start+i*60)
            self.assertEqual(n,100)
            self.assertEqual(len(out),24)
            self.assertEqual(len(set(out)),24)
            self.assertEqual(out[:3],['BTC','ETH','SOL'])
            seen.update(out)
        self.assertEqual(len(seen),100)
        eligible=[r for r in rows if r['base']!='COIN0']
        out,_=w.rotating_focus(d,eligible,start+240)
        self.assertNotIn('COIN0',out)
        d.close()

    def test_actual_coverage_counts_unique_and_no_missing_slots(self):
        d=local.db_connect(':memory:');w.setup(d)
        import json
        with d:
            d.executemany('INSERT INTO cycles VALUES(?,?)',[(T-240,json.dumps({'BTC/EUR':{'signal':{}},'ETH/EUR':{'status':'no_valid_data'}})),
                      (T,json.dumps({'BTC/EUR':{'signal':{}},'SOL/EUR':{'signal':{}}}))])
        got=w.focus_coverage(d,T)
        self.assertEqual((got['completed_cycles'],got['distinct_attempted'],got['distinct_with_data']),(2,3,2))
        d.close()

    def test_watchlist_rotation_and_cap(self):
        rows=[leader(i) for i in range(300)]
        invalid=copy.deepcopy(rows[0]); invalid['windowPerformances'][0][1]['roi']='-1'
        watch,count=w.ranked_watchlist({'leaderboardRows':rows+[invalid]})
        self.assertEqual(count,300); self.assertEqual(len(watch),200)
        one=w.rotate(watch,T); two=w.rotate(watch,T+60)
        self.assertEqual(len(one),8)
        self.assertEqual(one[:3],two[:3])
        self.assertNotEqual(one[3:],two[3:])
        seen={r['address'] for k in range(40) for r in w.rotate(watch,T+k*60)}
        self.assertEqual(len(seen),200)

    def test_sweep_failure_does_not_remove_other_sources(self):
        d=local.db_connect(':memory:');w.setup(d)
        with patch.dict(w.BULK,{'bitstamp':'a','kraken':'b'},clear=True),patch('wide_research.get_meta',return_value=({},'missing')),patch('wide_research.time.time',return_value=T),patch('wide_research.fetch_bulk',side_effect=[('bitstamp',[stamp_row()],None),('kraken',None,'unavailable')]):
            result,_=w.market_sweep(d)
        self.assertEqual(result['venue_pairs'],1)
        self.assertIn('error',result['sources']['kraken'])
        d.close()

    def test_trader_batch_never_replayed_after_failure(self):
        d=local.db_connect(':memory:');w.setup(d)
        rows=[leader(i) for i in range(300)]
        watch,count=w.ranked_watchlist({'leaderboardRows':rows})
        with patch('wide_research.time.time',return_value=T),patch('wide_research.trader_setup',return_value=({'users':watch,'eligible_count':count,'leaderboard_rows':300},{'@1':'BTC/USDC'},{})),patch('wide_research.poll_one',side_effect=lambda task:(task[0],None,'HTTP Error 429')) as poll:
            a=w.trader_sweep(d); b=w.trader_sweep(d)
            self.assertEqual(a,b);self.assertEqual(poll.call_count,8)
            self.assertEqual(a['successful'],0)
        d.close()
