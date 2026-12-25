import copy
import importlib.util
import unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
import research as r

T=datetime(2026,1,1,tzinfo=timezone.utc)
HAS_ML=importlib.util.find_spec('sklearn') is not None


def frames(n=160):
    result=[]
    for i in range(n):
        t=T+i*timedelta(hours=1)
        # Deterministic generated test fixture, never a market observation.
        positive=i%2==0
        a=dict(symbol='BTC',score=7,last_candle_end_utc=t.isoformat(),close=100,
               ema20=99,ema50=98,rsi14=65 if positive else 40,atr14=2,
               change_4h_pct=2 if positive else -2,change_24h_pct=1,
               volume_ratio_1h_vs_20h=1.5,bear=False,platform='kraken_public',
               key='XBTEUR',ordermin=.001,costmin=.5,lot_decimals=6,
               volume_eur_24h=2e6)
        c=103 if positive else 97
        result.append((t,[a],{'BTC':(100,max(101,c),min(99,c),c,.0005)}))
    return result


class ResearchTests(unittest.TestCase):
    def test_features_closed_only_and_no_market_price(self):
        t,signals,bars=frames(1)[0]
        a=signals[0]
        first=r.features(a,t)
        self.assertEqual(len(first),len(r.FEATURES))
        a['ask']=99999
        a['spread']=.5
        self.assertEqual(r.features(a,t),first)
        a['last_candle_end_utc']=(t+timedelta(seconds=1)).isoformat()
        self.assertIsNone(r.features(a,t))

    def test_cost_label(self):
        self.assertEqual(r.label((100,101,99,100,.0005)),0)
        self.assertEqual(r.label((100,103,99,103,.0005)),1)
        self.assertIsNone(r.label((100,101,99,102,.0005)))

    def test_chronological_purge_same_hours(self):
        train,valid,test=r.split(frames())
        self.assertLess(train[-1][0]+r.HORIZON,valid[0][0])
        self.assertLess(valid[-1][0]+r.HORIZON,test[0][0])
        self.assertEqual(len(train),95)
        self.assertEqual(len(valid),31)
        with self.assertRaises(ValueError):
            r.split(frames()[:10]+frames()[11:])

    @unittest.skipUnless(HAS_ML,'optional research dependency')
    def test_model_only_train_and_predictions_unchanged_by_future_ohlc(self):
        f=frames()
        a,b,c=r.split(f)
        training=r.samples(a)
        model=r.fit(training)
        first=r.filtered_frames(c,model)
        altered=copy.deepcopy(c)
        for t,signals,bars in altered:
            bars['BTC']=(100,150,90,150,.0005)
        second=r.filtered_frames(altered,model)
        self.assertEqual([x[1] for x in first],[x[1] for x in second])
        with patch('research.fit',wraps=r.fit) as fit:
            report=r.run(f)
        self.assertEqual(fit.call_args.args[0],training)
        self.assertEqual(fit.call_count,1)
        self.assertFalse(report['execution_eligible'])
        self.assertEqual(set(report['comparaison']),{'validation','test'})
        self.assertIn('delta_net_eur',report['comparaison']['test'])

    @unittest.skipUnless(HAS_ML,'optional research dependency')
    def test_insufficient_data_no_training(self):
        with patch('research.fit') as fit:
            report=r.run(frames(30))
        fit.assert_not_called()
        self.assertEqual(report['statut'],'non_concluant_donnees_insuffisantes')
        self.assertFalse(report['execution_eligible'])


if __name__=='__main__': unittest.main()
