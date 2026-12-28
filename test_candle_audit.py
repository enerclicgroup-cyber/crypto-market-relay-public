import copy
import unittest
from datetime import timedelta
import candle_patterns as cp
import engine
import scan
import wide_research as wide
import local_minute
from test_engine import empty, T

def bars(last):
    rows=[(100,101,99,100,10)]*22+list(last)
    return dict(t=[i*3600 for i in range(len(rows))],last_end=len(rows)*3600,
                **{k:[r[i] for r in rows] for i,k in enumerate('ohlcv')})

class CandleTests(unittest.TestCase):
    def test_three_bullish_and_volume(self):
        a=bars([(100,102,100,102,10),(102,104,102,104,10),(104,106,104,106,30)])
        r=cp.describe(a)
        self.assertTrue(r['flags']['three_bullish'])
        self.assertTrue(r['confirmed_three_bullish'])
        self.assertFalse(r['flags']['three_bearish'])
        self.assertTrue(r['flags']['breakout'])
        self.assertFalse(r['flags']['failed_breakout'])
        self.assertEqual(r['mode'],'observation_only')
    def test_bear_and_bad_time(self):
        a=bars([(100,100,98,98,10),(98,98,96,96,10),(96,96,94,94,30)])
        self.assertTrue(cp.describe(a)['flags']['three_bearish'])
        a['t'][-1]+=1
        with self.assertRaises(ValueError): cp.describe(a)
    def test_false_break(self):
        a=bars([(100,101,99,100,10),(100,101,99,100,10),(100,105,98,100,30)])
        r=cp.describe(a)
        self.assertTrue(r['flags']['failed_breakout'])
        self.assertFalse(r['flags']['breakout'])
        self.assertTrue(r['flags']['sweep_reclaim'])
    def test_does_not_change_score(self):
        a=bars([(100,102,100,102,10),(102,104,102,104,10),(104,106,104,106,30)])
        # Enough bars for original scan indicators.
        for k in 'ohlcv': a[k]=[a[k][0]]*35+a[k]
        a['t']=[i*3600 for i in range(60)]; a['last_end']=60*3600
        r=scan.analyse('BTC',a,.001,0)
        self.assertEqual(r['score_code'],sum(r['points'].values()))
        self.assertIn('patterns',r)
    def test_stable_and_cooldown(self):
        s=empty()
        self.assertEqual(engine.enter(s,{'symbol':'EURCV','score':9},T,None),'ACTIF_EXCLU')
        s['positions_fermees']=[dict(symbol='BTC',reason='objectif',exit=(T-timedelta(seconds=1)).isoformat())]
        self.assertEqual(engine.enter(s,{'symbol':'BTC','score':9},T,None),engine.LIMIT)
    def test_consensus_not_a_trade(self):
        d=local_minute.db_connect(':memory:');wide.setup(d)
        at=1798398000
        with d:
            d.executemany('INSERT INTO trader_fills VALUES(?,?,?,?,?,?,?,?)',
                [('a','x','1',(at-30)*1000,'BTC/USDC','buy',100,1),
                 ('b','y','2',(at-20)*1000,'BTC/USDC','buy',100,1),
                 ('c','z','3',(at-1000)*1000,'BTC/USDC','sell',100,1)])
            d.execute('INSERT INTO wide_quotes VALUES(?,?,?,?,?,?,?,?,?)',
                (at,'bitstamp','BTC/EUR',90,.001,1e6,at-10,'dated_snapshot',1))
        r=wide.spot_consensus(d,[{'address':a} for a in ('a','b','c')],at*1000)
        self.assertEqual(len(r),1);self.assertEqual(r[0]['distinct_net_buyers'],2)
        self.assertFalse(r[0]['execution_eligible'])
        self.assertEqual(wide.spot_consensus(d,[{'address':'a'}],at*1000),[])
        self.assertEqual(wide.spot_consensus(d,[{'address':a} for a in ('a','b','c')],(at+100)*1000),[])
        d.close()

if __name__=='__main__': unittest.main()
