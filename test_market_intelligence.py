import copy
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
import market_intelligence as m
import trader_observer as o

T=int(datetime(2026,1,1,tzinfo=timezone.utc).timestamp())


def row(t,price=100,volume=1):
    return [t,price,price+1,price-1,price,.0,volume,1]


class StructureTests(unittest.TestCase):
    def test_closed_only_and_no_future(self):
        rows=[row(T+i*900) for i in range(25)]
        at=T+24*900
        a=m.candles(rows,900,at)
        rows[-1]=row(T+24*900,999999)
        self.assertEqual(a,m.candles(rows,900,at))
        self.assertEqual(len(a),24)

    def test_missing_duplicate_stale_and_invalid(self):
        rows=[row(T+i*900) for i in range(25)]
        at=T+25*900
        for bad in (rows[:3]+rows[4:],rows+[rows[4]],rows[:-1],rows[:2]+[[T+1800,100,99,98,100,0,1]]+rows[3:]):
            with self.assertRaises(ValueError): m.candles(bad,900,at)

    def test_actual_complete_daily_buckets(self):
        raw=[row(T+i*3600,100+i*.1) for i in range(15*24+7)]
        at=T+(15*24+7)*3600
        h=m.candles(raw,3600,at)
        d=m.aggregate(h,86400,at)
        self.assertEqual(len(d),15)
        self.assertEqual(d[-1][0],T+14*86400)
        self.assertEqual(d[-1][4],h[15*24-1][4])
        f=m.features(h,at)
        self.assertTrue(f['trend'])
        altered=h+[(at,1,2,.5,1,99)]
        self.assertEqual(f,m.features(altered,at))

    def test_structure_distinguishes_retest_sweep_fake(self):
        series=[(i,100,101,99,100,1) for i in range(23)]
        series[-2]=(21,101,104,100,103,2)
        series[-1]=(22,103,104,100.5,102,2)
        self.assertTrue(m.structure(series)['breakout_retest'])
        series[-2]=(21,100,101,99,100,1)
        series[-1]=(22,100,101,98,100,2)
        self.assertTrue(m.structure(series)['sweep_reclaim'])
        series[-1]=(22,100,104,99,100,2)
        self.assertTrue(m.structure(series)['fake_up'])

    def test_historical_fixed_matched_variant_no_writes(self):
        # Synthetic fixture, not evidence of market profitability.
        rows=[row(T+i*3600,100+i*.03,1) for i in range(600)]
        pool=[dict(symbol='BTC',key='XXBTZEUR',spread=.0005,volume_eur_24h=1e7,
                  ordermin=.00001,costmin=.5,lot_decimals=8,rows=rows)]
        with patch('common.publish',side_effect=AssertionError('no writes')):
            r=m.compare(pool,T+600*3600)
        self.assertEqual(set(r['comparisons']['test']),{'reference',*m.VARIANTS})
        self.assertEqual(r['verdict'],'diagnostic uniquement; aucune activation ni choix de variante')
        self.assertGreater(r['matched_hours'],100)


class ObserverTests(unittest.TestCase):
    def test_rank_rejects_negative_week_and_duplicates(self):
        addr='0x'+'a'*40
        row=dict(ethAddress=addr,accountValue='20000',windowPerformances=[
            ['week',dict(pnl='100',roi='.1',vlm='20000')],['month',dict(pnl='500',roi='.2',vlm='50000')]])
        other=copy.deepcopy(row); other['ethAddress']='0x'+'b'*40
        other['windowPerformances'][0][1]['pnl']='-100'
        self.assertEqual([x['address'] for x in o.shortlist({'leaderboardRows':[row,row,other]})],[addr])

    def test_spot_only_actual_fills_unique_and_temporal(self):
        pairs=o.spot_pairs(dict(tokens=[dict(index=1,name='USDC'),dict(index=2,name='PURR')],
                      universe=[dict(index=3,name='@3',tokens=[2,1])]))
        row=dict(coin='@3',side='B',time=5,px='2',sz='3',hash='abc',tid=1)
        r=o.fills([row,row,dict(row,coin='BTC'),dict(row,time=101),dict(row,side='A',tid=2)],pairs,1,100)
        self.assertEqual(r['spot_count'],2)
        self.assertEqual(r['nonspot_or_invalid'],2)
        self.assertEqual([f['side'] for f in r['spot_fills']],['buy','sell'])

    def test_failure_is_not_zero_flow(self):
        with patch('trader_observer.fetch',side_effect=OSError('unavailable')):
            r=o.observe()
        self.assertFalse(r['execution_eligible'])
        self.assertIn('leaderboard_error',r)
        self.assertNotIn('observations',r)
