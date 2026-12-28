import json
import unittest

import scan

H = 3600


def rows(closes, volumes=None, start=1_800_000_000 - 1_800_000_000 % H, highs=None):
    volumes = volumes or [10.0] * len(closes)
    out = []
    for i, c in enumerate(closes):
        high = highs[i] if highs else c * 1.001
        out.append([start + i * H, c, high, c * 0.999, c, c, volumes[i], 5])
    return out


class IndicatorTests(unittest.TestCase):
    def test_ema_constant(self):
        self.assertAlmostEqual(scan.ema([5.0] * 30, 20), 5.0)

    def test_rsi_extremes(self):
        self.assertEqual(scan.rsi([float(i) for i in range(1, 40)]), 100.0)
        self.assertAlmostEqual(scan.rsi([float(i) for i in range(40, 1, -1)]), 0.0, places=6)

    def test_atr_constant_range(self):
        n = 40
        self.assertAlmostEqual(scan.atr([101.0] * n, [99.0] * n, [100.0] * n), 2.0)

    def test_too_short_raises(self):
        with self.assertRaises(ValueError):
            scan.ema([1.0] * 5, 20)


class CandleTests(unittest.TestCase):
    def test_in_progress_candle_is_dropped(self):
        data = rows([100.0 + i for i in range(80)])
        at = data[-1][0] + 1800  # last candle still running
        parsed = scan.parse_candles(data, at)
        self.assertEqual(len(parsed['c']), 79)

    def test_complete_last_candle_is_kept(self):
        data = rows([100.0 + i for i in range(80)])
        at = data[-1][0] + 3600 + 5
        self.assertEqual(len(scan.parse_candles(data, at)['c']), 80)

    def test_gap_is_rejected(self):
        data = rows([100.0 + i for i in range(80)])
        del data[50]
        with self.assertRaises(ValueError):
            scan.parse_candles(data, data[-1][0] + 4000)

    def test_invalid_price_is_rejected(self):
        data = rows([100.0 + i for i in range(80)])
        data[10][4] = '0'
        with self.assertRaises(ValueError):
            scan.parse_candles(data, data[-1][0] + 4000)

    def test_too_few_candles(self):
        with self.assertRaises(ValueError):
            scan.parse_candles(rows([100.0] * 20), 2_000_000_000)


class ScoreTests(unittest.TestCase):
    def test_uptrend_with_breakout_and_volume(self):
        closes = [100 + 0.2 * i + (1 if i % 2 else -1) for i in range(79)] + [125.0]
        highs = [c * 1.001 for c in closes]
        vols = [10.0] * 79 + [40.0]
        candles = scan.parse_candles(rows(closes, vols, highs=highs), 2_000_000_000)
        result = scan.analyse('TEST', candles, 0.0005, 0.0)
        pts = result['points']
        self.assertEqual(pts['tendance'], 2)
        self.assertEqual(pts['volume'], 2)
        self.assertEqual(pts['cassure_24h'], 1)
        self.assertEqual(pts['liquidite_spread'], 1)
        self.assertEqual(pts['force_relative_btc'], 1)
        self.assertEqual(result['score_code'], sum(pts.values()))
        self.assertLessEqual(result['score_code'], 9)

    def test_long_history_is_contiguous_and_preserves_reference_window(self):
        closes=[100+0.02*i+(0.3 if i%2 else -0.3) for i in range(720)]
        data=rows(closes)
        a=scan.parse_candles(data,data[-1][0]+H)
        self.assertEqual(len(a['c']),120)
        self.assertEqual(len(a['long_closes']),720)
        horizon=scan.analyse('TEST',a,.001,0)['horizon_observation']
        self.assertTrue(horizon['trend_14d_aligned'])
        self.assertTrue(horizon['trend_28d_aligned'])
        del data[200]
        b=scan.parse_candles(data,data[-1][0]+H)
        self.assertEqual(len(b['c']),120)
        self.assertEqual(len(b['long_closes']),519)
        h=scan.analyse('TEST',b,.001,0)['horizon_observation']
        self.assertTrue(h['trend_14d_aligned'])
        self.assertFalse(h['trend_28d_aligned'])

    def test_downtrend_scores_low(self):
        closes = [150 - 0.3 * i for i in range(80)]
        candles = scan.parse_candles(rows(closes), 2_000_000_000)
        result = scan.analyse('TEST', candles, 0.002, 0.01)
        self.assertEqual(result['points']['tendance'], 0)
        self.assertEqual(result['points']['cassure_24h'], 0)
        self.assertLessEqual(result['score_code'], 2)

    def test_stop_is_bounded_and_size_formula(self):
        closes = [100.0 + (i % 2) * 0.01 for i in range(80)]
        candles = scan.parse_candles(rows(closes), 2_000_000_000)
        r = scan.analyse('TEST', candles, 0.0005, None)
        self.assertEqual(r['suggested_stop_pct'], 1.5)       # lower bound
        expected = 1.5 / (0.015 + 0.0005 + 0.009)
        self.assertAlmostEqual(r['indicative_position_eur_risk_1_50'], round(expected, 2), places=2)

    def test_pump_flag(self):
        closes = [100.0] * 55 + [100 + 3 * i for i in range(1, 26)]
        candles = scan.parse_candles(rows(closes), 2_000_000_000)
        self.assertTrue(scan.analyse('PUMP', candles, 0.0005, 0.0)['excluded_pump'])


def pair(wsname, quote='ZEUR', status='online'):
    return {'wsname': wsname, 'quote': quote, 'status': status, 'ordermin': '0.0001',
            'costmin': '0.5', 'lot_decimals': 8}


def ticker(ask, bid, last, vol, vwap, day_open):
    return {'a': [str(ask), '1', '1'], 'b': [str(bid), '1', '1'], 'c': [str(last), '1'],
            'v': ['0', str(vol)], 'p': ['0', str(vwap)], 'o': str(day_open)}


class UniverseTests(unittest.TestCase):
    def setUp(self):
        self.pairs = {
            'XXBTZEUR': pair('XBT/EUR'), 'XETHZEUR': pair('ETH/EUR'),
            'USDTEUR': pair('USDT/EUR', 'ZEUR'), 'ADAUSD': pair('ADA/USD', 'ZUSD'),
            'SOLEUR': pair('SOL/EUR'), 'ILLIQEUR': pair('ILL/EUR'), 'WIDEEUR': pair('WID/EUR'),
            'PUMPEUR': pair('PMP/EUR'), 'OFFEUR': pair('OFF/EUR', status='cancel_only'),
            'WBTCEUR': pair('WBTC/EUR'), 'XXBTZEUR.d': pair('XBT/EUR.d'),
        }
        self.tickers = {
            'XXBTZEUR': ticker(43001, 43000, 43000, 100, 43000, 42000),
            'XETHZEUR': ticker(2301, 2300, 2300, 3000, 2300, 2250),
            'USDTEUR': ticker(0.86, 0.85, 0.85, 9e7, 0.85, 0.85),
            'SOLEUR': ticker(100.1, 100.0, 100.0, 90000, 100, 95),
            'ILLIQEUR': ticker(1.001, 1.0, 1.0, 100, 1.0, 1.0),
            'WIDEEUR': ticker(1.1, 1.0, 1.0, 5e6, 1.0, 1.0),
            'PUMPEUR': ticker(1.3001, 1.30, 1.30, 5e6, 1.0, 1.0),
            'OFFEUR': ticker(1.001, 1.0, 1.0, 5e6, 1.0, 1.0),
            'WBTCEUR': ticker(43010, 43000, 43000, 100, 43000, 42000),
        }

    def test_filters(self):
        universe, rejected = scan.build_universe(self.pairs, self.tickers)
        symbols = {u['symbol'] for u in universe}
        self.assertEqual(symbols, {'BTC', 'ETH', 'SOL'})
        self.assertEqual(rejected['stable_or_wrapped'], 2)
        self.assertEqual(rejected['volume_below_1M_eur'], 1)
        self.assertEqual(rejected['spread_above_0_30pct'], 1)
        self.assertEqual(rejected['pump_above_25pct'], 1)
        self.assertEqual(rejected['not_online'], 1)

    def test_select_includes_btc_eth_and_caps(self):
        universe, _ = scan.build_universe(self.pairs, self.tickers)
        chosen = scan.select(universe)
        symbols = [c['symbol'] for c in chosen]
        self.assertEqual(symbols[:2], ['BTC', 'ETH'])
        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertLessEqual(len(chosen), scan.MAX_CANDIDATES)


class SerializeTests(unittest.TestCase):
    def test_valid_json_and_header_in_first_ten_lines(self):
        packet = {'schema_version': 1, 'mode': 'public_scan_only', 'collected_end': 'x',
                  'top3': [{'symbol': 'BTC', 'score_code': 5}], 'candidates': [{'a': 1}, {'a': 2}],
                  'errors': []}
        text = scan.serialize(packet)
        self.assertEqual(json.loads(text), packet)
        first = '\n'.join(text.splitlines()[:10])
        self.assertIn('"top3"', first)
        self.assertIn('"collected_end"', first)


class CollectTests(unittest.TestCase):
    def test_end_to_end_with_fake_exchange(self):
        import time as _time
        from unittest import mock
        end = int(_time.time()) // H * H - H          # last complete hour
        start = end - 99 * H
        closes = [100 + 0.2 * i + (1 if i % 2 else -1) for i in range(99)] + [125.0]
        data = [[start + i * H, c, c * 1.001, c * 0.999, c, c, 40.0 if i == 99 else 10.0, 5]
                for i, c in enumerate(closes)]
        data.append([end + H, 125, 125, 125, 125, 125, 1, 1])      # in-progress candle
        pairs = {'XXBTZEUR': pair('XBT/EUR'), 'SOLEUR': pair('SOL/EUR')}
        tickers = {'XXBTZEUR': ticker(43001, 43000, 43000, 100, 43000, 42000),
                   'SOLEUR': ticker(100.05, 100.0, 100.0, 90000, 100, 95)}

        def fake(url, **kwargs):
            if 'AssetPairs' in url:
                return pairs
            if 'Ticker' in url:
                return tickers
            return {'PAIR': data, 'last': 1}

        with mock.patch.object(scan, 'fetch_result', fake):
            packet = scan.collect(sleep=0)
        self.assertEqual([c['symbol'] for c in packet['candidates']].count('BTC'), 1)
        self.assertFalse(packet['execution_eligible'])
        self.assertEqual(packet['errors'], [])
        self.assertTrue(all(c['score_code'] <= 9 for c in packet['candidates']))
        json.loads(scan.serialize(packet))


if __name__ == '__main__':
    unittest.main()
