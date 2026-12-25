import copy
import json
import unittest
from datetime import timedelta
from unittest.mock import patch
import backtest
import committee as c
import engine as e
from common import C
from test_engine import T, empty, packet, quote, candles


def candidate(**extra):
    a = dict(symbol='BTC', score=7, close=105, ema20=100, ema50=98,
             atr14=4, rsi14=62, change_4h_pct=2, volume_ratio_1h_vs_20h=2,
             volume_eur_24h=2e6, spread=.001, bid=105, ask=105.105)
    a.update(extra)
    return a


class CommitteeTests(unittest.TestCase):
    def test_sceptic_with_and_without_confirmation(self):
        self.assertEqual(c.sceptic(candidate())['avis'],'aucune_objection_technique')
        self.assertIn('VOLUME_SANS_CONFIRMATION',c.sceptic(candidate(change_4h_pct=-1))['motifs'])
        self.assertIn('TENDANCE_ET_MOMENTUM_NEGATIFS',
                      c.sceptic(candidate(close=90,ema20=95,ema50=98,change_4h_pct=-1))['motifs'])
        self.assertIn('EXTENSION_RSI_ATR',
                      c.sceptic(candidate(close=112,rsi14=85))['motifs'])
        self.assertEqual(c.sceptic(candidate(atr14=float('nan')))['avis'],'attendre')
        self.assertEqual(c.sceptic({})['avis'],'attendre')

    def test_news_not_verified_and_future_rejected(self):
        row = dict(url='https://example.org/issuer',claim='annonce',
                   published_at=(T-timedelta(hours=1)).isoformat(),observed_at=T.isoformat())
        ctx = dict(genere_a=T.isoformat(),contexte={'BTC':1},evidence={'BTC':[row]})
        self.assertEqual(c.news('BTC',ctx,T)['statut'],'declaration_sourcee_non_verifiee')
        row['published_at'] = (T+timedelta(seconds=1)).isoformat()
        self.assertEqual(c.news('BTC',ctx,T)['statut'],'bonus_sans_preuve')
        self.assertEqual(c.news('BTC',ctx,T-timedelta(seconds=1))['statut'],'contexte_perime_ou_futur')
        self.assertEqual(c.news('BTC',{},T)['statut'],'aucun_contexte_date')

    def test_trader_net_and_risk(self):
        tr = c.trader(candidate())
        self.assertLess(tr['invalidation_bid'],tr['entree'])
        self.assertGreater(tr['objectif_bid'],tr['entree'])
        self.assertGreater(tr['perte_nette_unitaire'],0)
        self.assertLess(tr['ratio_net'],C['target'])
        self.assertEqual(c.risk(candidate(),c.risk_snapshot(empty()),None)['plafond_risque_indicatif_eur'],C['trialRisk'])

    def test_summary_bounded_pure(self):
        ranked = [candidate(symbol=str(i)) for i in range(9)]
        s = empty()
        before = copy.deepcopy((ranked,s))
        review = c.summary(ranked,{},T,c.risk_snapshot(s),[('8','entree')],T.isoformat())
        self.assertEqual(review['candidats'],9)
        self.assertEqual(len(review['details']),6)
        self.assertEqual(review['details'][-1]['risque']['controle_moteur'],'entree')
        self.assertEqual((ranked,s),before)
        json.dumps(review,allow_nan=False)

    def test_advisory_does_not_change_live_ledger_or_add_reads(self):
        data = packet(7)
        data['candidates'][0].update(ema20=110,change_4h_pct=-2,rsi14=60,volume_ratio_1h_vs_20h=2,
                                     ask=100.1,spread=.001)
        def run(fail):
            s = empty()
            calls = []
            def get(a):
                calls.append(a['symbol'])
                return e.levels(quote())
            with patch('committee.summary',side_effect=RuntimeError) if fail else patch('committee.TOP',5):
                result = e.decide(s,T,data,{},get,True)
            e.audit(s)
            return s,result,calls
        s,event,calls = run(False)
        s2,event2,calls2 = run(True)
        self.assertEqual(s,s2)
        self.assertEqual(calls,calls2)
        self.assertEqual(calls,['BTC'])
        self.assertEqual(event['committee']['details'][0]['sceptique']['avis'],'passer')
        self.assertEqual(event['decision'],'entree')
        self.assertEqual(event2['committee']['erreur'],'RuntimeError')

    def test_backtest_filter_only_hypothesis(self):
        a = dict(packet(7)['candidates'][0],**{'score':7,'bear':False,'platform':'kraken_public',
                   'ema20':110,'change_4h_pct':-1,'rsi14':60,'volume_ratio_1h_vs_20h':2})
        frames = [(T,[a],{'BTC':(100,101,99,100,.0005)})]
        baseline = backtest.simulate(frames,e.REAL)
        filtered = backtest.simulate(frames,e.REAL,committee_filter=True)
        self.assertEqual(baseline['open'],1)
        self.assertEqual(filtered['open'],0)
        self.assertEqual(filtered['objections_candidatures'],{'VOLUME_SANS_CONFIRMATION':1})

    def test_features_use_only_closed_candles(self):
        rows = candles(80)
        pool = [dict(packet()['candidates'][0],rows=rows,spread=.001,platform='kraken_public')]
        frames = backtest.prepare(pool,rows[-1][0]+3600)
        rows[60][4]=101
        changed = backtest.prepare(pool,rows[-1][0]+3600)
        self.assertEqual(c.sceptic(frames[0][1][0]),c.sceptic(changed[0][1][0]))
        self.assertNotIn('rows',frames[0][1][0])

if __name__ == '__main__': unittest.main()
