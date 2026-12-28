import unittest
from unittest.mock import patch
import collector_presence as p
import wide_research as w

T=1798459200

def issue(status="running",at=T,updated=T):
    return dict(state="open",body=p.body(p.packet(status,at)),updated_at=p.iso(updated))

class Tests(unittest.TestCase):
    def test_expiry_and_stop(self):
        self.assertEqual(p.classify(issue(),T+60)["mode"],"local_plus_cloud")
        self.assertEqual(p.classify(issue(),T+721),dict(mode="cloud_only",reason="stale_heartbeat",age_seconds=721,observed_at_utc=p.iso(T)))
        self.assertEqual(p.classify(issue("stopped"),T)["reason"],"explicit_stop")
        self.assertEqual(p.classify(issue(updated=T+500),T+500)["reason"],"presence_unverified")
        self.assertEqual(p.classify(issue(at=T+1,updated=T+1),T)["mode"],"cloud_only")
        self.assertEqual(p.classify({},T)["mode"],"cloud_only")
    def test_waiting_first(self):
        initial=dict(state="open",body=p.body(dict(schema=p.SCHEMA,status="awaiting_first_heartbeat",
                    observed_at_utc=None,execution_eligible=False)))
        self.assertEqual(p.classify(initial,T)["reason"],"awaiting_first_heartbeat")
    def test_only_one_attempt_per_interval(self):
        publisher=p.Publisher()
        with patch("collector_presence.send",side_effect=[RuntimeError("fail"),None,None]) as send,patch("collector_presence.time.monotonic",side_effect=[0,100,301]):
            self.assertEqual(publisher.update({}),"unconfirmed_cloud_only_if_stale")
            self.assertEqual(publisher.update({}),"waiting")
            self.assertEqual(publisher.update({}),"confirmed")
            publisher.stop()
            self.assertEqual(send.call_count,3)
            self.assertEqual(send.call_args.args[0]["status"],"stopped")
    def test_new_spot_providers(self):
        okx_meta={"code":"0","data":[{"instType":"SPOT","state":"live","instId":"BTC-EUR","baseCcy":"BTC","quoteCcy":"EUR"},
                                   {"instType":"SWAP","state":"live","instId":"BTC-SWAP","baseCcy":"BTC","quoteCcy":"EUR"}]}
        meta=w.metadata("okx",okx_meta)
        row=dict(instType="SPOT",instId="BTC-EUR",last="100",bidPx="99.95",askPx="100.05",open24h="99",volCcy24h="100000",ts=str(T*1000))
        out,n=w.parse_extra("okx",{"code":"0","data":[row,dict(row,instType="SWAP")]},meta,T)
        self.assertEqual((len(out),n),(1,1))
        self.assertEqual(out[0]["timing"],"dated_snapshot")
        self.assertFalse(out[0]["execution_eligible"])
        gate_meta=[dict(id="BTC_USDT",base="BTC",quote="USDT",trade_status="tradable",type="normal"),
                   dict(id="BTC3L_USDT",base="BTC3L",quote="USDT",trade_status="tradable",type="normal")]
        g=w.metadata("gate",gate_meta)
        self.assertNotIn("BTC3L_USDT",g)
        r=dict(currency_pair="BTC_USDT",last="100",highest_bid="99.95",lowest_ask="100.05",quote_volume="100000",change_percentage="1")
        out,n=w.parse_extra("gate",[r,dict(r,currency_pair="BTC3L_USDT")],g,T)
        self.assertEqual((len(out),n),(1,1)); self.assertIsNone(out[0]["event_time"])
        self.assertFalse(out[0]["execution_eligible"])

if __name__=="__main__": unittest.main()
