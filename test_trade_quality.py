import unittest
from datetime import timedelta
import engine
import trade_quality as q
import strategy_quality as s
import diversification as d
import cloud_context
import wide_research as wide
import local_minute
from test_engine import empty,T,packet,quote
from test_cloud_minute import packet as cloud_packet,issue,T as CT,E

class QualityTests(unittest.TestCase):
    def candidate(self):
        return dict(symbol='BTC',score=7,close=105,ema20=104,ema50=100,change_24h_pct=2,
                    suggested_stop_pct=2,spread_pct=.1,volume_ratio_1h_vs_20h=2,
                    patterns={'flags':{'breakout':True,'failed_breakout':False}})

    def test_net_costs_and_missing_fields(self):
        a=self.candidate()
        r=q.diagnose(a,a)
        self.assertEqual(r['market_regime'],'up')
        self.assertGreater(r['economics']['roundtrip_flat_pct'],.9)
        self.assertLess(r['economics']['net_ratio'],2)
        self.assertGreater(r['economics']['break_even_win_pct'],33)
        self.assertIsNone(q.diagnose({'symbol':'BTC'})['economics'])

    def test_failed_breakout_and_regime(self):
        a=self.candidate()
        self.assertTrue(s.choose(a,a,'no_false_breakout'))
        a['patterns']['flags']['failed_breakout']=True
        self.assertFalse(s.choose(a,a,'no_false_breakout'))
        self.assertTrue(s.choose(a,a,'reference'))
        self.assertFalse(s.choose(a,None,'aligned_regime'))

    def test_scan_failure_preserves_verified_exit(self):
        st=empty()
        get=lambda p:engine.levels(quote())
        r=engine.decide(st,T,packet(),{},get,True)
        self.assertEqual(r['decision'],'entree')
        self.assertEqual(len(st[engine.OPEN]),1)
        p=st[engine.OPEN][0]
        def expired(): raise OSError('market source unavailable')
        r=engine.decide(st,T+timedelta(hours=3),packet(),{},
                        lambda p:engine.levels(quote(bid=90)),True,expired)
        self.assertEqual(r['decision'],'sortie')
        self.assertEqual(r['code'],'SOURCE_INDISPONIBLE')
        self.assertEqual(len(st[engine.OPEN]),0)
        self.assertEqual(len(st[engine.CLOSED]),1)
        self.assertEqual(len(st['transactions']),2)
        engine.audit(st)

    def test_daily_data_never_equivalent_to_live_quote(self):
        a=d.latest([{'Date':'2026-12-28','Close':'100','Volume':'10'}],CT)
        self.assertFalse(a['executable']);self.assertIsNone(a['tick_timestamp'])
        with self.assertRaises(ValueError):
            d.latest([{'Date':'2026-12-29','Close':'100'}],CT)
        with self.assertRaises(ValueError):
            d.latest([{'Date':'2026-12-28','Close':'NaN'}],CT)

    def test_backup_chart_identity_and_causality(self):
        raw={'chart':{'error':None,'result':[{'meta':{'symbol':'SPY','currency':'USD',
                'dataGranularity':'1d','exchangeTimezoneName':'America/New_York'},
                'timestamp':[E-3600],'indicators':{'quote':[{'close':[100],'volume':[50]}]}}]}}
        row=d.latest_chart(raw,'SPY','USD',CT)
        self.assertEqual(row['value'],100)
        self.assertFalse(row['executable'])
        self.assertFalse(row['close_certified'])
        with self.assertRaises(ValueError): d.latest_chart(raw,'SPY','EUR',CT)
        raw['chart']['result'][0]['timestamp']=[E+1]
        with self.assertRaises(ValueError): d.latest_chart(raw,'SPY','USD',CT)

    def test_two_sided_trader_context(self):
        db=local_minute.db_connect(':memory:');wide.setup(db)
        with db:
            db.executemany('INSERT INTO trader_fills VALUES(?,?,?,?,?,?,?,?)',
                [('a','x','1',(E-30)*1000,'BTC/USDC','buy',100,1),
                 ('b','y','2',(E-20)*1000,'BTC/USDC','sell',100,1),
                 ('c','z','3',(E-20)*1000,'BTC/USDC','sell',100,1)])
            db.execute('INSERT INTO wide_quotes VALUES(?,?,?,?,?,?,?,?,?)',
                (E,'bitstamp','BTC/EUR',90,.001,1e6,E-10,'dated_snapshot',1))
        users=[{'address':a} for a in ('a','b','c')]
        self.assertEqual(wide.spot_consensus(db,users,E*1000),[])
        lead=wide.spot_consensus(db,users,E*1000,two_sided=True)[0]
        self.assertEqual(lead['direction'],'sell_bias')
        p=cloud_packet();p['trader_leads']=[lead]
        ctx=cloud_context.parse(issue(p),CT)
        self.assertEqual(ctx['trader_leads']['BTC']['direction'],'sell_bias')
        self.assertFalse(ctx['trader_leads']['BTC']['execution_eligible'])
        db.close()

if __name__=='__main__': unittest.main()
