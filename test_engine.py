import os
import unittest
import tempfile
import json
from pathlib import Path
from unittest.mock import patch,Mock
from datetime import timedelta
import engine as e
import scan
import metrics
import backtest
import watchdog
import workflows
from common import C,read,dump,publish,stamp

ROOT = Path(__file__).parent.resolve()
T = stamp('2026-12-21T01:33:00Z')


def empty():
    return dict(version='V43',date=(T-timedelta(hours=1)).isoformat(),capital_initial_eur=300,
                cash_eur=300,capital_actuel_eur=300,positions_ouvertes=[],positions_fermees=[],
                transactions=[],compteur_abstentions={},frais_cumules_eur=0,pnl_realise_eur=0,
                pnl_latent_eur=0,performance_pct=0,risque_engage_eur=0,perte_quotidienne_eur=0)


def quote(bid=100,spread=.001,n=100):
    return {'bids':[[bid,n]],'asks':[[bid*(1+spread),n]]}


def packet(score=6):
    a = dict(symbol='BTC',score_code=score,bid=100,volume_eur_24h=2e6,excluded_pump=False,
             key='XBTEUR',close=100,ema50=99,change_24h_pct=0,ordermin=.001,costmin=.5,lot_decimals=6,atr14=1)
    return dict(collected_end=T.isoformat(),source='kraken_public',candidates=[a])


def candles(n):
    return [[int(T.timestamp())+3600*i,100,102,98,100,100,500] for i in range(n)]


class Engine(unittest.TestCase):
    def test_horizon_plan_conservative_and_deadline(self):
        a=dict(score=C['full'],last_candle_end_utc=T.isoformat(),
               horizon_observation=dict(mode='experimental_observation',hours_history=96,
               change_96h_pct=3,swing_aligned=True,short_breakout=True))
        plan=e.horizon_plan(a,T)
        self.assertEqual(plan['horizon_hours'],168)
        self.assertEqual(e.horizon_plan(dict(a,bear=True),T)['horizon_hours'],C['hours'])
        a['horizon_observation']['swing_aligned']=False
        self.assertEqual(e.horizon_plan(a,T)['horizon_hours'],6)
        self.assertEqual(e.horizon_plan(a,T+timedelta(hours=3))['horizon_hours'],C['hours'])
        end=stamp(C['review_date'])
        with patch.object(e,'END',end):
            self.assertIsNone(e.horizon_plan(a,end-timedelta(minutes=30)))
            a['last_candle_end_utc']=(end-timedelta(hours=3)).isoformat()
            capped=e.horizon_plan(a,end-timedelta(hours=3))
            self.assertEqual(stamp(capped['hold_until_utc']),end-timedelta(hours=1))

    def test_live_horizon_preserves_size_risk_and_stop_and_legacy_reference(self):
        a=dict(packet(7)['candidates'][0],score=7,bear=False,platform='kraken_public',
               last_candle_end_utc=T.isoformat(),horizon_observation=dict(
               mode='experimental_observation',hours_history=96,change_96h_pct=3,
               swing_aligned=True,short_breakout=False))
        states=[empty(),empty()]
        for st in states: st['decision_id']='D-20261221-test-V44'
        for i,st in enumerate(states):
            self.assertEqual(e.enter(st,a,T,lambda _:e.levels(quote()),horizon_enabled=bool(i)),'entree')
        old,new=(st[e.OPEN][0] for st in states)
        self.assertNotIn('hold_until_utc',old)
        self.assertEqual(new['horizon_hours'],168)
        for k in ('q','entry','risk','stop','target'):
            self.assertEqual(old[k],new[k])
        e.manage(states[1],new,T+timedelta(hours=49),e.levels(quote()))
        self.assertEqual(len(states[1][e.OPEN]),1)
        e.manage(states[1],new,T+timedelta(hours=50),e.levels(quote(bid=new['stop']*.99)))
        self.assertEqual(states[1][e.CLOSED][0]['reason'],'stop')

    def test_long_horizons_require_history_and_review_is_not_end(self):
        a=dict(score=C['full'],last_candle_end_utc=T.isoformat(),
               horizon_observation=dict(mode='experimental_observation',hours_history=336,
               change_96h_pct=3,swing_aligned=True,trend_14d_aligned=True,trend_28d_aligned=True))
        self.assertEqual(e.horizon_plan(a,T)['horizon_hours'],336)
        a['horizon_observation']['hours_history']=672
        plan=e.horizon_plan(a,T)
        self.assertEqual(plan['horizon_hours'],720)
        self.assertGreater(stamp(plan['hold_until_utc']),stamp(C['review_date']))
        self.assertIsNone(e.END)

    def test_review_checkpoint_continues_and_is_not_repeated(self):
        self.data['collected_end']=e.REVIEW.isoformat()
        result=self.run_at(e.REVIEW,allow=False)
        self.assertIn('bilan_intermediaire',result)
        self.assertFalse(self.s.get('final'))
        after=e.REVIEW+timedelta(minutes=5)
        self.data['collected_end']=after.isoformat()
        result2=self.run_at(after,allow=False)
        self.assertIsNotNone(result2)
        self.assertNotIn('bilan_intermediaire',result2)
        self.assertEqual(self.s['bilan_intermediaire']['observed_at'],e.REVIEW.isoformat())

    def test_favorable_ratchet_protects_and_never_chases_old_target(self):
        self.run_at()
        p=self.s[e.OPEN][0]
        self.s['decision_id']='D-20261221-test-V45'
        entry,d,old_target=p['entry'],p['distance'],p['target']
        at=T+timedelta(minutes=30)
        sig=dict(symbol=p['symbol'],last_candle_end_utc=T.isoformat(),score_code=C['full'],
                 excluded_pump=False,close=103,ema20=101,ema50=99,volume_ratio_1h_vs_20h=2,change_4h_pct=2)
        bid=entry+1.6*d
        risk=p['risk']
        self.assertIsNone(e.ratchet(p,bid,bid*1.001,at,dict(sig,last_candle_end_utc=(T-timedelta(hours=3)).isoformat()),e.REAL))
        self.assertIsNone(e.ratchet(p,old_target,old_target*1.001,at,sig,e.REAL))
        adj=e.manage(self.s,p,at,e.levels(quote(bid)),signal=sig)
        self.assertGreater(adj['new_stop'],entry)
        self.assertGreater(adj['new_target'],old_target)
        self.assertEqual(p['risk'],risk)
        stop=p['stop']
        e.manage(self.s,p,at+timedelta(minutes=1),e.levels(quote(bid)),signal=None)
        self.assertEqual(p['stop'],stop)
        self.assertEqual(len(p['protection_adjustments']),1)
        self.s['date']=at.isoformat();e.mark(self.s,at);e.audit(self.s)
        e.manage(self.s,p,at+timedelta(minutes=2),e.levels(quote(stop*.999)),signal=sig)
        self.assertEqual(self.s[e.CLOSED][-1]['reason'],'stop')

    def setUp(self):
        self.s = empty()
        self.data = packet()
        self.a = self.data['candidates'][0]

    def run_at(self,t=T,raw=None,allow=True,ctx=None):
        return e.decide(self.s,t,self.data,ctx or {},lambda p:e.levels(raw or quote()),allow)

    def test_trial_and_retry(self):
        self.run_at()
        p = self.s[e.OPEN][0]
        self.assertLessEqual(p['risk'],.5)
        self.assertLessEqual(p['q']*p['entry'],25)
        self.assertEqual(self.s['version'],'V44')
        self.assertEqual(self.s['precedente'],'V43')
        self.assertIsNone(self.run_at())
        self.assertEqual(len(self.s['transactions']),1)

    def test_context(self):
        self.a['score_code']=3
        self.assertEqual(self.run_at(ctx={'contexte':{'BTC':1},'genere_a':(T-timedelta(hours=3)).isoformat()})['code'],'SCORE_INSUFFISANT')
        self.run_at(T+timedelta(minutes=1),ctx={'contexte':{'BTC':1},'genere_a':T.isoformat()})
        self.assertEqual(self.s[e.OPEN][0]['score'],4)

    def test_spread(self):
        self.assertEqual(self.run_at(raw=quote(spread=.01))['code'],'SPREAD')

    def test_depth(self):
        self.assertEqual(self.run_at(raw=quote(n=.01))['code'],'LIQUIDITE')

    def test_minimum(self):
        self.a['ordermin']=10
        self.assertEqual(self.run_at()['code'],'MINIMUM_ORDRE')

    def test_bear(self):
        self.a.update(close=90,change_24h_pct=-4)
        self.run_at()
        self.assertLessEqual(self.s[e.OPEN][0]['risk'],.25)

    def test_stop_gap_cooldown(self):
        self.run_at()
        result = self.run_at(T+timedelta(hours=1),quote(90))
        self.assertEqual(result['code'],e.LIMIT)
        self.assertLess(result['operations'][0]['price'],90)
        self.assertEqual(self.s[e.CLOSED][0]['reason'],'stop')

    def test_breakeven(self):
        self.run_at()
        self.run_at(T+timedelta(minutes=10),quote(102),False)
        p = self.s[e.OPEN][0]
        self.assertEqual(p['entry'],p['stop'])

    def test_time(self):
        self.run_at()
        t = T+timedelta(hours=48)
        self.data['collected_end']=t.isoformat()
        self.run_at(t,allow=False)
        self.assertEqual(self.s[e.CLOSED][0]['reason'],'temps')

    def test_exit_and_final(self):
        self.run_at()
        self.run_at(T+timedelta(minutes=10),quote(105),False)
        self.assertEqual(self.s[e.CLOSED][0]['reason'],'objectif')
        with patch.object(e,'END',stamp(C['review_date'])):
            event = self.run_at(e.END)
        with patch('metrics.previous',return_value=''):
            m = json.loads(metrics.reports(self.s,event,event['btc'])['data/metrics.json'])
            self.assertEqual(m['realiste']['trades'],1)
            self.assertEqual(m['event'],'bilan')

    def test_deadline(self):
        with patch.object(e,'END',stamp(C['review_date'])):
            self.assertEqual(self.run_at(e.END)['decision'],'bilan')
            self.assertIsNone(self.run_at(e.END+timedelta(hours=1)))

    def test_walk(self):
        self.assertEqual(e.walk([(1,1),(3,2)],2),2)
        with self.assertRaises(ValueError):
            e.walk([(1,1)],2)

    def test_nonfinite(self):
        self.assertEqual(self.run_at(raw=quote(float('nan')))['code'],'SOURCE_INDISPONIBLE')
        self.assertEqual(self.s['transactions'],[])

    def test_accounting(self):
        self.run_at()
        self.s['frais_cumules_eur']+=1
        with self.assertRaises(ValueError):
            e.audit(self.s)

    def test_stale(self):
        with self.assertRaisesRegex(ValueError,'DONNEE_PERIMEE'):
            self.run_at(T+timedelta(hours=3))

    def test_same_bar(self):
        self.run_at()
        e.manage(self.s,self.s[e.OPEN][0],T,e.levels(quote()),bar=(90,110,100))
        self.assertEqual(self.s[e.CLOSED][0]['reason'],'stop')

    def test_backtest(self):
        rows = candles(80)
        pool = [dict(self.a,rows=rows,spread=.001,platform='kraken_public')]
        frames = backtest.prepare(pool,rows[-1][0]+3600)
        rows[60][4]=101
        changed = backtest.prepare(pool,rows[-1][0]+3600)
        self.assertEqual(frames[0][1][0]['score'],changed[0][1][0]['score'])
        self.assertEqual(backtest.simulate(frames,e.REAL)['net'],0)

    def test_verdict(self):
        for n,r,v in [(29,1,'non concluant'),(30,-1,'non viable sur cette fenêtre'),(30,1,'non concluant')]:
            self.assertEqual(backtest.verdict(dict(trades=n,R=r,net=1)),v)

    def test_ci(self):
        result = metrics.stats([dict(results={e.REAL:1},risk=1)]*10,[300,270,310],e.REAL)
        self.assertEqual(result['IC95'],[1,1])
        self.assertAlmostEqual(result['drawdown_pct'],10)

    @patch('scan.fetch_result',side_effect=OSError)
    @patch('scan.coin')
    def test_coinbase(self,coin,fetch):
        product = dict(id='BTC-EUR',base_currency='BTC',quote_currency='EUR',status='online',
                       base_increment='0.0001',min_market_funds='1')
        with patch('scan.now',return_value=(T+timedelta(hours=60)).replace(minute=0)):
            # Use UTC-aligned candles.
            coin.side_effect = [[product],{'BTC-EUR':{'stats_24hour':dict(volume=20000,last=100)}},quote(),
                                [[r[0]-1980,98,102,100,100,500] for r in reversed(candles(60))]]
            self.assertEqual(scan.collect(0)['source'],'coinbase_fallback')

    def test_missing_candle(self):
        rows = candles(61)
        rows.pop(30)
        with self.assertRaises(ValueError):
            scan.parse_candles(rows,rows[-1][0]+3600)

    @patch('watchdog.gh')
    def test_issue(self,gh):
        gh.return_value='[{"number":7}]'
        watchdog.sync(['scan'])
        self.assertEqual(gh.call_count,1)
        watchdog.sync([])
        gh.assert_called_with('issue','close','7')

    def test_workflows(self):
        for name in ('engine','watchdog','collect'):
            body = workflows.render(name)
            self.assertEqual(body,(ROOT/'.github/workflows'/f'{name}.yml').read_text())
            self.assertIn("timeout-minutes:",body)


class Disk(unittest.TestCase):
    def setUp(self):
        # The CI runner exports a real GITHUB_RUN_ID. Isolate that process
        # metadata so distinct synthetic passes do not share its identity.
        env = patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for key in ('GITHUB_RUN_ID','GITHUB_EVENT_NAME','RELAY_CRON','GH_TOKEN'):
            os.environ.pop(key,None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir,os.getcwd())
        os.chdir(tmp.name)
        publish({e.STATE:dump(empty()),'data/scan.json':dump(packet()),'data/latest.json':dump(packet())})
        clock = patch('engine.datetime')
        clock.start().now.return_value=T
        self.addCleanup(clock.stop)
        mute = patch('builtins.print')
        mute.start()
        self.addCleanup(mute.stop)

    def test_invalid_json(self):
        publish({e.STATE:'{'})
        self.assertFalse(e.execute())
        self.assertEqual(Path(e.STATE).read_text(),'{')
        self.assertIn('comptabilité',watchdog.problems(T))

    def test_book_failure_rejects_entry_without_transaction(self):
        with patch('engine.book',side_effect=OSError):
            self.assertTrue(e.execute())
        s=read(e.STATE)
        self.assertEqual(s['transactions'],[])
        self.assertEqual(s[e.CASH],300)
        self.assertEqual(s['compteur_abstentions'],{'SOURCE_INDISPONIBLE':1})
        e.audit(s)

    @patch('engine.book',return_value=quote())
    def test_delayed_scheduled_pass_can_enter(self,book):
        delayed=T.replace(minute=59)
        e.datetime.now.return_value=delayed
        self.assertTrue(e.execute(scheduled=True))
        s=read(e.STATE)
        self.assertEqual(len(s['transactions']),1)
        self.assertEqual(s['positions_ouvertes'][0]['type'],'validation')
        self.assertLessEqual(s['risque_engage_eur'],.5)
        e.audit(s)
        self.assertTrue(e.execute(scheduled=True))
        self.assertEqual(len(read(e.STATE)['transactions']),1)

    @patch('engine.book',return_value=quote())
    def test_delayed_but_low_score_still_abstains(self,book):
        e.datetime.now.return_value=T.replace(minute=59)
        publish({'data/scan.json':dump(packet(3))})
        self.assertTrue(e.execute(scheduled=True))
        self.assertEqual(read(e.STATE)['transactions'],[])
        book.assert_not_called()

    @patch('engine.cloud_context.read')
    @patch('engine.book',return_value=quote())
    def test_cloud_context_never_forces_a_trade(self,book,read_cloud):
        publish({'data/scan.json':dump(packet(3))})
        read_cloud.return_value={'status':'fresh_context','execution_eligible':False,
            'signals':{'BTC':{'symbol':'BTC','candidate':True,'candle_end':int(T.timestamp())-60,
                              'flags':['three_bullish'],'execution_eligible':False}}}
        self.assertTrue(e.execute(scheduled=True))
        self.assertEqual(read(e.STATE)['transactions'],[])
        book.assert_not_called()
        row=json.loads(Path('data/journal.jsonl').read_text().splitlines()[-1])
        self.assertEqual(row['cloud_minute']['matches'][0]['symbol'],'BTC')
        self.assertEqual(row['code'],'SCORE_INSUFFISANT')
        e.audit(read(e.STATE))

    @patch('engine.book',return_value=quote())
    def test_position_outage_does_not_mutate_portfolio(self,book):
        self.assertTrue(e.execute(scheduled=True))
        before=read(e.STATE)
        e.datetime.now.return_value=T+timedelta(minutes=5)
        book.side_effect=OSError
        self.assertFalse(e.execute(scheduled=True))
        self.assertEqual(read(e.STATE),before)
        e.audit(before)

    @patch('engine.book',return_value=quote())
    def test_watchdog_blocks_journal_divergence(self,book):
        self.assertTrue(e.execute(scheduled=True))
        path=Path('data/journal.jsonl')
        row=json.loads(path.read_text().splitlines()[-1])
        row['id']='D-incorrect'
        path.write_text(json.dumps(row)+'\n')
        self.assertIn('comptabilité',watchdog.problems(T))

    @patch('engine.book',return_value=quote())
    def test_same_run_id_across_minutes_deduplicates(self,book):
        with patch.dict(os.environ, GITHUB_RUN_ID='synthetic-A'):
            self.assertTrue(e.execute(scheduled=True))
            before=read(e.STATE)
            e.datetime.now.return_value=T+timedelta(minutes=5)
            self.assertTrue(e.execute(scheduled=True))
            self.assertEqual(read(e.STATE),before)
        with patch.dict(os.environ, GITHUB_RUN_ID='synthetic-B'):
            self.assertTrue(e.execute(scheduled=True))
            self.assertNotEqual(read(e.STATE)['version'],before['version'])

    def test_replay(self):
        self.assertTrue(e.execute(replay=dict(date=T.isoformat(),state=empty(),scan=packet(),books={'XBTEUR':quote()})))
        self.assertEqual(read(e.STATE),empty())
        self.assertFalse(Path('data/journal.jsonl').exists())

    @patch('engine.book',return_value=quote())
    def test_publish_once(self,book):
        self.assertTrue(e.execute(dry=True))
        self.assertEqual(read(e.STATE),empty())
        self.assertTrue(e.execute())
        self.assertTrue(e.execute())
        self.assertEqual(len(Path('data/journal.jsonl').read_text().splitlines()),1)
        self.assertEqual(watchdog.problems(T),[])
        self.assertEqual(read('data/metrics.json')['open'],1)


class BookFreshness(unittest.TestCase):
    @patch('engine.datetime')
    @patch('scan.fetch_result')
    def test_kraken_fresh_and_stale(self,fetch,clock):
        clock.now.return_value=T
        a=dict(symbol='BTC',platform='kraken_public',key='XBTEUR')
        for age in (10,61,-1):
            raw=quote()
            for side in raw.values():
                for row in side: row.append(T.timestamp()-age)
            fetch.return_value={'pair':raw}
            if age==10:
                self.assertEqual(e.book(a)['_relay_observation']['age_s'],10)
            else:
                with self.assertRaisesRegex(ValueError,'DONNEE_PERIMEE'):
                    e.book(a)

    @patch('engine.datetime')
    @patch('scan.coin')
    def test_coinbase_requires_own_book_time(self,coin,clock):
        clock.now.return_value=T
        a=dict(symbol='BTC',platform='coinbase_fallback',key='BTC-EUR')
        coin.return_value=quote()
        with self.assertRaisesRegex(ValueError,'DONNEE_PERIMEE'):
            e.book(a)
        coin.return_value=dict(quote(),time=T.isoformat())
        self.assertEqual(e.book(a)['_relay_observation']['semantics'],'book_timestamp')


class BroadMarket(unittest.TestCase):
    def test_all_eligible_pairs(self):
        names = ['BTC']+['ALT'+str(i) for i in range(19)]
        pairs = {k:dict(quote='EUR',wsname=k+'/EUR') for k in names}
        ticker = dict(a=[100.1],b=[100],c=[100],p=[0,100],v=[0,10],o=100)
        t = T.replace(minute=0)
        rows = candles(60)
        for row in rows:
            row[0]-=1980
        def fetch(url):
            if url.endswith('AssetPairs'):
                return pairs
            if url.endswith('Ticker'):
                return {k:ticker for k in names}
            return {'pair':rows}
        with patch('scan.fetch_result',side_effect=fetch), patch('scan.now',return_value=t+timedelta(hours=60)):
            result = scan.kraken(0)
        self.assertEqual(result['pairs_scored'],20)
        self.assertEqual({a['symbol'] for a in result['candidates']},set(names))

    def test_next_pair_after_refusal(self):
        s = empty()
        data = packet(7)
        data['candidates'][0]['volume_eur_24h']=2
        data['candidates'].append(dict(data['candidates'][0],symbol='ALT',key='ALTEUR',
                                       volume_eur_24h=5000,score_code=6))
        result = e.decide(s,T,data,{},lambda p:e.levels(quote()),True)
        self.assertEqual(result['refus'],[['BTC','LIQUIDITE']])
        self.assertEqual(s[e.OPEN][0]['symbol'],'ALT')

    def test_next_pair_after_failed_book(self):
        state=empty()
        data=packet(7)
        data['candidates'].append(dict(data['candidates'][0],symbol='ALT',key='ALTEUR',score_code=6))
        def get(a):
            if a['symbol']=='BTC':
                raise ValueError('DONNEE_PERIMEE')
            return e.levels(quote())
        result=e.decide(state,T,data,{},get,True)
        self.assertEqual(result['refus'],[['BTC','DONNEE_PERIMEE']])
        self.assertEqual(state[e.OPEN][0]['symbol'],'ALT')
        e.audit(state)
