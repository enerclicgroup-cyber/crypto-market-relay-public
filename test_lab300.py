import copy
import unittest
import lab300 as lab

def market(symbols,start,end):
    return {s:{t:(100,101,99,100,1) for t in range(start,end,60)} for s in symbols}

class Tests(unittest.TestCase):
    def setUp(self):
        self.d=lab.parse(dict(state='open',body=lab.INIT))
        self.now=1800000000
        self.step()
        self.start=self.d['pending']['start']
    def step(self,updated=1,read=market):
        return lab.advance(self.d,updated,lambda:self.now,read)
    def test_wait(self):
        saved=copy.deepcopy(self.d)
        self.now=self.start+1800
        self.assertFalse(self.step())
        self.assertEqual(saved,self.d)
    def test_restart(self):
        self.now=self.start+5000
        self.step()
        self.assertEqual(len(self.d['rows']),1)
        self.assertLess(self.d['rows'][0][3],0)
        self.assertGreater(self.d['pending']['start'],self.now)
        self.assertFalse(self.step())
        self.assertEqual(lab.parse(dict(state='open',body=lab.render(self.d))),self.d)
    def test_missing(self):
        self.now=self.start+3600
        self.assertFalse(self.step(read=lambda *a:{}))
        self.assertEqual(self.d['rows'],[])
        self.now+=86400
        self.step(read=lambda *a:{})
        self.assertEqual(self.d['missed'],1)
        self.assertIsNone(self.d['pending'])
    def test_late_publication(self):
        self.now=self.start+2000
        self.step(updated=self.start)
        self.assertFalse(self.d['rows'])
        self.assertEqual(self.d['missed'],1)
    def test_missing_one_minute(self):
        bars=market(['BTC'],0,1800)['BTC']
        del bars[60]
        self.assertIsNone(lab.score(bars,0,.1))
    def test_overlap(self):
        self.now=self.start+2000
        self.step()
        self.d['rows']*=2
        with self.assertRaises(ValueError):lab.validate(self.d)
    def test_capacity(self):
        self.d['rows']=[[self.start+i*1920,12,[None]*6,-120,
                         [[j,-1234,-1234] for j in range(9)]] for i in range(lab.TARGET)]
        self.d['pending']=None
        self.assertFalse(self.step())
        self.assertLess(len(lab.render(self.d)),65000)
    def test_future(self):
        series=market(lab.ASSETS,self.now-7260,self.now)
        first=lab.prepare(series,self.now,[])
        series['BTC'][self.now]=(100,1000,99,1000,1)
        self.assertEqual(lab.prepare(series,self.now,[]),first)
