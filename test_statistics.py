import math
import unittest
from datetime import datetime,timedelta,timezone
from metrics import hourly_returns,risk_adjusted,deflated_sharpe
from backtest import select_threshold,THRESHOLDS,verdict,run
from unittest.mock import patch
from common import C
import json

T = datetime(2026,1,1,tzinfo=timezone.utc)

def points(values):
    nav = 300.0
    out = [(T,nav)]
    for i,r in enumerate(values,1):
        nav *= 1+r
        out.append((T+timedelta(hours=i),nav))
    return out

class StatisticsTests(unittest.TestCase):
    def test_hourly_points_no_future_or_gap(self):
        p = [(T,300),(T+timedelta(minutes=55),303),(T+timedelta(hours=3),306),
             (T+timedelta(hours=4,minutes=1),309),(T+timedelta(hours=5),312)]
        r = hourly_returns(p)
        self.assertEqual(len(r),1)
        self.assertAlmostEqual(r[0][1],.01)
    def test_live_anchor_at_schedule_plus_15(self):
        p = [(T+timedelta(hours=i,minutes=33),300+i) for i in range(3)]
        # Last hour remains incomplete until the anchor is reached.
        self.assertEqual(len(hourly_returns(p,48)),1)
        self.assertEqual(hourly_returns(p,0),[])
    def test_subsecond_future_not_used(self):
        p = [(T,300),(T+timedelta(hours=1,microseconds=500000),303),(T+timedelta(hours=2),306)]
        self.assertEqual(hourly_returns(p),[])
    def test_sharpe_t(self):
        r = risk_adjusted(points([.01,-.005]*25))
        self.assertEqual(r['returns'],50)
        self.assertGreater(r['sharpe'],0)
        self.assertAlmostEqual(r['t_stat'],r['sharpe']*math.sqrt(50))
        self.assertGreater(r['t_stat_hac'],0)
    def test_insufficient_zero_variance(self):
        for v in ([.01]*10,[0]*50):
            self.assertIsNone(risk_adjusted(points(v))['sharpe'])
    def test_deflated_sharpe(self):
        a = risk_adjusted(points([.01,-.005]*25))
        b = risk_adjusted(points([.006,-.005]*25))
        d = deflated_sharpe([a,b])
        self.assertEqual(d['trials'],2)
        self.assertGreater(d['probabilities'][0],d['probabilities'][1])
        self.assertGreaterEqual(d['benchmark_sharpe'],0)
        self.assertEqual(deflated_sharpe([a,a])['probabilities'],[None,None])
        self.assertEqual(deflated_sharpe([a,{}])['probabilities'],[None,None])
    def test_selection_only_qualified_variants(self):
        train = {str(n):dict(trades=30,R=.1,net=1) for n in THRESHOLDS}
        valid = {str(n):dict(trades=30,R=n/10,net=1,risk_adjusted={'t_stat_hac':3}) for n in THRESHOLDS}
        self.assertIsNone(select_threshold(train,valid,{'probabilities':[.9]*4}))
        self.assertEqual(select_threshold(train,valid,{'probabilities':[.96,.97,.98,.99]}),7)
        valid['7']['trades']=29
        self.assertEqual(select_threshold(train,valid,{'probabilities':[.96,.97,.98,.99]}),6)
        self.assertEqual(verdict(valid['6'],True),'prometteur à confirmer prospectivement')

    def test_report_splits_and_no_selection_on_test(self):
        frames = [(T+timedelta(hours=i),[],{'BTC':(1,1,1,1,0)}) for i in range(100)]
        def simulated(subset,mode,threshold=0,committee_filter=False):
            q = dict(returns=len(subset),sharpe=None,t_stat_hac=None)
            return dict(trades=0,win_pct=None,gain=None,loss=None,R=None,
                        profit_factor=None,drawdown_pct=0,net=0,net_pct=0,
                        prudence='',IC95=None,risk_adjusted=q,BTC_net=0)
        with patch('backtest.prepare',return_value=frames),patch('backtest.simulate',side_effect=simulated) as sim,patch('backtest.publish') as pub:
            run([],0)
        report = json.loads(pub.call_args.args[0]['data/backtest.json'])
        self.assertIsNone(report['seuil_selectionne'])
        self.assertEqual(report['seuil_test'],C['validation'])
        self.assertTrue(report['test_diagnostic'])
        test_calls = [c for c in sim.call_args_list if c.args[0][0][0]==frames[80][0]]
        self.assertEqual(len(test_calls),4)
        self.assertEqual(sum(bool(c.kwargs.get('committee_filter')) for c in test_calls),1)
        self.assertEqual(report['comparaison_comite']['test']['delta_net_eur'],0)
        self.assertEqual(report['comparaison_comite']['mode'],'realiste')
        self.assertEqual({c.args[2] for c in test_calls},{C['validation']})

if __name__=='__main__': unittest.main()
