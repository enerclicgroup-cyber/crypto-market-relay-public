"""Broad public-data scan with deterministic scoring.

Public Kraken and Coinbase endpoints. No account, key, order or paid API.
Output (data/scan.json) is a screening aid: execution_eligible is always false.
"""
import datetime as dt
import json
import math
import os
import time
import urllib.request
from pathlib import Path

from common import C, finite
import candle_patterns

UTC = dt.timezone.utc
KRAKEN = 'https://api.kraken.com/0/public/'

MIN_VOLUME_EUR = C["minVolume"]   # 24h volume in EUR
MAX_SPREAD = C["maxSpread"]             # 0.30 %
MAX_PUMP_24H = C["pump"]            # reject +25 % in 24h
MIN_CANDLES = 60
MAX_CANDIDATES = 10
RISK_FULL_EUR = C["risk"]
RISK_HALF_EUR = C["small"]
COST_EXTRA = 2 * (C["fees"]["realiste"] + C["slip"])  # real scenario, both fees and adverse execution

STABLES = {'USDT', 'USDC', 'DAI', 'TUSD', 'PYUSD', 'USDG', 'USDD', 'FDUSD', 'EURT', 'EURR',
           'EURC', 'EURCV', 'EURQ', 'USD1', 'RLUSD', 'USDE', 'AUSD', 'EUROP', 'ZUSD', 'ZEUR'}
WRAPPED = {'WBTC', 'WETH', 'STETH', 'WSTETH', 'CBETH', 'RETH', 'CBBTC', 'TBTC', 'WEETH', 'BETH'}
RENAMES = {'XBT': 'BTC', 'XDG': 'DOGE'}


def now():
    return dt.datetime.now(UTC)


def iso(t):
    return t.isoformat()


def fetch_result(url, timeout=10, limit=5_000_000):
    request = urllib.request.Request(url, headers={
        'User-Agent': 'crypto-market-relay-scan/1.0', 'Accept': 'application/json',
        'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Response too large')
    data = json.loads(raw)
    if data.get('error'):
        raise ValueError('Kraken: ' + ', '.join(data['error']))
    return data['result']


# ---------- indicators (pure functions, unit-tested) ----------

def ema(values, n):
    if len(values) < n:
        raise ValueError('Not enough values for EMA')
    k = 2 / (n + 1)
    e = sum(values[:n]) / n
    for v in values[n:]:
        e = v * k + e * (1 - k)
    return e


def rsi(closes, n=14):
    if len(closes) <= n:
        raise ValueError('Not enough values for RSI')
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    avg_gain, avg_loss = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (n - 1) + max(d, 0)) / n
        avg_loss = (avg_loss * (n - 1) + max(-d, 0)) / n
    if avg_loss == 0:
        return 100.0
    return 100 - 100 / (1 + avg_gain / avg_loss)


def atr(highs, lows, closes, n=14):
    if len(closes) <= n:
        raise ValueError('Not enough values for ATR')
    trs = [0.0]
    for i in range(1, len(closes)):
        trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    value = sum(trs[1:n + 1]) / n
    for tr in trs[n + 1:]:
        value = (value * (n - 1) + tr) / n
    return value


# ---------- candles ----------

def parse_candles(rows, at_ts):
    """Drop the in-progress candle, require finite positive values and gap-free hourly spacing."""
    rows = list(rows)
    if rows and float(rows[-1][0]) + 3600 > at_ts:
        rows = rows[:-1]
    history=[]
    previous=None
    for r in reversed(rows[-720:]):
        try:
            ts,close=finite(r[0]),finite(r[4])
            if close<=0 or ts+3600>at_ts or (previous is not None and previous-ts!=3600):
                break
        except (ValueError,TypeError,KeyError,IndexError):
            break
        history.append(close)
        previous=ts
    rows = rows[-120:]
    if len(rows) < MIN_CANDLES:
        raise ValueError('Not enough complete candles')
    t = [float(r[0]) for r in rows]
    o, h, l, c, v = ([float(r[i]) for r in rows] for i in (1, 2, 3, 4, 6))
    for series in (o, h, l, c):
        if any(not math.isfinite(x) or x <= 0 for x in series):
            raise ValueError('Invalid candle price')
    if any(not math.isfinite(x) or x < 0 for x in v):
        raise ValueError('Invalid candle volume')
    if not all(map(math.isfinite,t)) or t[-1]+3600>at_ts:
        raise ValueError('Invalid candle time')
    recent = t[-MIN_CANDLES:]
    if any(recent[i + 1] - recent[i] != 3600 for i in range(len(recent) - 1)):
        raise ValueError('Gaps in hourly candles (illiquid pair)')
    return {'t': t, 'o': o, 'h': h, 'l': l, 'c': c, 'v': v, 'last_end': t[-1] + 3600, 'long_closes': list(reversed(history))}


def analyse(symbol, candles, spread, btc_change_24h):
    c, h, l, v = candles['c'], candles['h'], candles['l'], candles['v']
    e20, e50 = ema(c, 20), ema(c, 50)
    rsi14, atr14 = rsi(c), atr(h, l, c)
    change_4h = c[-1] / c[-5] - 1
    change_24h = c[-1] / c[-25] - 1
    mean_vol = sum(v[-21:-1]) / 20
    volume_ratio = v[-1] / mean_vol if mean_vol > 0 else 0.0
    breakout = c[-1] > max(h[-25:-1])
    points = {
        'tendance': 2 if c[-1] > e20 > e50 else 0,
        'rsi_50_70': 1 if 50 <= rsi14 <= 70 else 0,
        'momentum_4h': 1 if change_4h > 0 else 0,
        'volume': 2 if volume_ratio >= 1.5 else 0,
        'cassure_24h': 1 if breakout else 0,
        'force_relative_btc': 1 if (btc_change_24h is not None and change_24h > btc_change_24h) else 0,
        'liquidite_spread': 1 if spread <= 0.001 else 0,
    }
    stop_pct = min(max(C["atr"] * atr14 / c[-1], C["minStop"]), C["maxStop"])
    cost_pct = spread + COST_EXTRA
    try:
        patterns = candle_patterns.describe(candles)
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
        patterns = {'version': candle_patterns.VERSION, 'mode': 'observation_only', 'status': 'unavailable'}
    # Time-horizon research only: use closed, contiguous hourly observations;
    # 4-day evidence is not proof of a 2-week or long-term trend.
    h96 = len(c)>=97 and len(candles['t'])>=97 and all(
        b-a==3600 for a,b in zip(candles['t'][-97:-1],candles['t'][-96:]))
    change96 = c[-1]/c[-97]-1 if h96 else None
    long=candles.get('long_closes',[])
    change14=long[-1]/long[-337]-1 if len(long)>=337 else None
    change28=long[-1]/long[-673]-1 if len(long)>=673 else None
    horizon = dict(mode='experimental_observation',hours_history=max(96 if h96 else 0,len(long)-1),
                   trend_14d_aligned=bool(h96 and change14 is not None and change14>0),
                   trend_28d_aligned=bool(h96 and change14 is not None and change14>0 and change28 is not None and change28>0),
                   change_14d_pct=round(change14*100,3) if change14 is not None else None,
                   change_28d_pct=round(change28*100,3) if change28 is not None else None,
                   change_96h_pct=round(change96*100,3) if change96 is not None else None,
                   swing_aligned=bool(h96 and change96>0 and change_24h>0 and change_4h>0
                                      and c[-1]>e20>e50 and 50<=rsi14<=70),
                   short_breakout=bool(breakout and volume_ratio>=1.5 and change_4h>0),
                   weekly_plus='experimental_only_when_contiguous_history_available')
    return {
        'symbol': symbol,
        'patterns': patterns,
        'horizon_observation': horizon,
        'score_code': sum(points.values()),
        'score_code_max': 9,
        'points': points,
        'context_point_for_bot': 'macro/actualité : 0 ou 1 point à ajouter par le bot (total sur 10)',
        'close': c[-1], 'ema20': round(e20, 8), 'ema50': round(e50, 8),
        'rsi14': round(rsi14, 2), 'atr14': round(atr14, 8),
        'change_4h_pct': round(change_4h * 100, 3), 'change_24h_pct': round(change_24h * 100, 3),
        'volume_ratio_1h_vs_20h': round(volume_ratio, 3),
        'excluded_pump': change_24h > MAX_PUMP_24H,
        'suggested_stop_pct': round(stop_pct * 100, 3),
        'suggested_target_pct': round(stop_pct * C["target"] * 100, 3),
        'roundtrip_cost_pct': round(cost_pct * 100, 3),
        'indicative_position_eur_risk_1_50': round(RISK_FULL_EUR / (stop_pct + cost_pct), 2),
        'indicative_position_eur_risk_0_75': round(RISK_HALF_EUR / (stop_pct + cost_pct), 2),
        'last_candle_end_utc': iso(dt.datetime.fromtimestamp(candles['last_end'], UTC)),
    }


# ---------- universe ----------

def build_universe(pairs, tickers, minimum=C['legacyVolume']):
    # Historical API default kept for reproducing the original scan tests.
    universe, rejected = [], {}

    def reject(reason):
        rejected[reason] = rejected.get(reason, 0) + 1

    for key, pair in pairs.items():
        if pair.get('quote') not in ('ZEUR', 'EUR') or key.endswith('.d'):
            continue
        wsname = pair.get('wsname')
        if not wsname or '/' not in wsname:
            reject('no_wsname')
            continue
        base = wsname.split('/')[0]
        symbol = RENAMES.get(base, base)
        if pair.get('status', 'online') != 'online':
            reject('not_online')
        elif symbol in STABLES or symbol in WRAPPED:
            reject('stable_or_wrapped')
        elif key not in tickers:
            reject('no_ticker')
        else:
            tk = tickers[key]
            try:
                ask, bid, last = float(tk['a'][0]), float(tk['b'][0]), float(tk['c'][0])
                vwap, base_vol, day_open = float(tk['p'][1]), float(tk['v'][1]), float(tk['o'])
            except (KeyError, ValueError, IndexError, TypeError):
                reject('bad_ticker')
                continue
            if not all(map(math.isfinite, (ask,bid,last,day_open,vwap,base_vol))) or min(ask, bid, last, day_open) <= 0 or ask <= bid:
                reject('bad_quote')
                continue
            volume_eur = base_vol * (vwap if vwap > 0 else last)
            spread = (ask - bid) / bid
            if volume_eur <= 0 or volume_eur < minimum:
                reject('volume_below_1M_eur' if minimum==C['legacyVolume'] else 'volume_insuffisant')
            elif spread > MAX_SPREAD:
                reject('spread_above_0_30pct')
            elif last / day_open - 1 > MAX_PUMP_24H:
                reject('pump_above_25pct')
            else:
                universe.append({'key': key, 'symbol': symbol, 'pair': symbol + '/EUR',
                                 'ask': ask, 'bid': bid, 'last': last, 'spread': spread,
                                 'volume_eur_24h': round(volume_eur, 2),
                                 'change_since_utc_open_pct': round((last / day_open - 1) * 100, 3),
                                 'ordermin': pair.get('ordermin'), 'costmin': pair.get('costmin'),
                                 'lot_decimals': pair.get('lot_decimals')})
    return universe, rejected


def select(universe):
    """Top 5 by momentum since UTC open, top 3 by EUR volume, plus BTC and ETH."""
    chosen, seen = [], set()

    def add(item):
        if item['symbol'] not in seen and len(chosen) < MAX_CANDIDATES:
            seen.add(item['symbol'])
            chosen.append(item)

    by_symbol = {u['symbol']: u for u in universe}
    for symbol in ('BTC', 'ETH'):
        if symbol in by_symbol:
            add(by_symbol[symbol])
    for item in sorted(universe, key=lambda u: u['change_since_utc_open_pct'], reverse=True)[:5]:
        add(item)
    for item in sorted(universe, key=lambda u: u['volume_eur_24h'], reverse=True)[:3]:
        add(item)
    return chosen


# ---------- collection ----------

def kraken(sleep):
    started = now()
    pairs = fetch_result(KRAKEN + 'AssetPairs')
    tickers = fetch_result(KRAKEN + 'Ticker')
    universe, rejected = build_universe(pairs, tickers, MIN_VOLUME_EUR)
    chosen = list(universe)
    chosen.sort(key=lambda u: u['symbol'] != 'BTC')  # BTC first: needed for relative strength
    results, errors, btc_change = [], [], None
    from concurrent.futures import ThreadPoolExecutor
    def candles_for(item):
        try:
            raw = fetch_result(f"{KRAKEN}OHLC?pair={item['key']}&interval=60")
            rows = next(v for k, v in raw.items() if k != 'last')
            candles = parse_candles(rows, now().timestamp())
            if now().timestamp()-candles['last_end']>=3600:
                raise ValueError('stale candle')
            return candles
        except Exception as exc:
            return type(exc).__name__ + ': ' + str(exc)[:100]

    # Different pairs, one call per pair. Bound concurrency and stagger requests.
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = []
        for item in chosen:
            pending.append((item,pool.submit(candles_for,item)))
            time.sleep(sleep)
    for item,future in pending:
        try:
            candles = future.result()
            if isinstance(candles,str):
                raise ValueError(candles)
            entry = analyse(item['symbol'], candles, item['spread'], btc_change)
            if item['symbol'] == 'BTC':
                btc_change = entry['change_24h_pct'] / 100
            entry.update({k: item[k] for k in ('key', 'pair', 'ask', 'bid', 'last', 'volume_eur_24h',
                                              'change_since_utc_open_pct', 'ordermin', 'costmin',
                                              'lot_decimals')})
            entry['spread_pct'] = round(item['spread'] * 100, 4)
            entry['quote_source'] = 'kraken_ticker_no_event_timestamp'
            if entry['excluded_pump']:
                errors.append({'symbol': item['symbol'], 'error': 'pump_above_25pct_24h'})
            else:
                results.append(entry)
        except Exception as exc:
            errors.append({'symbol': item['symbol'], 'error': str(exc)[:160]})
    results.sort(key=lambda r: (r['score_code'], r['volume_eur_24h']), reverse=True)
    packet = {
        'schema_version': 1, 'mode': 'public_scan_only', 'collected_start': iso(started),
        'collected_end': iso(now()),
        'top3': [{k: r[k] for k in ('symbol', 'score_code', 'ask', 'bid', 'suggested_stop_pct')} for r in results[:3]],
        'run_id': os.environ.get('GITHUB_RUN_ID'),
        'source': 'kraken_public', 'execution_eligible': False,
        'note': ('Screening only. Kraken ticker has no event timestamp: re-read the live order book '
                 'at decision time, recheck fees, minimums, limits and the macro/news point.'),
        'filters': {'min_volume_eur_24h': MIN_VOLUME_EUR, 'max_spread': MAX_SPREAD,
                    'max_change_24h': MAX_PUMP_24H, 'stables_and_wrapped_excluded': True},
        'universe_eur_pairs_passing_filters': len(universe),
        'rejected_counts': rejected,
        'pairs_examined': len(universe)+sum(rejected.values()),
        'pairs_attempted': len(chosen),
        'pairs_scored': len(results),
        'candidates': results,
        'errors': errors,
    }
    return packet


CB = 'https://api.exchange.coinbase.com/products'


def coin(path):
    req = urllib.request.Request(CB + path, headers={'User-Agent':'relay/2'})
    with urllib.request.urlopen(req, timeout=6) as response:
        return json.load(response, parse_constant=finite, parse_float=finite)


def fallback(sleep):
    from decimal import Decimal
    products = [p for p in coin('') if p['quote_currency']=='EUR'
                and p['status']=='online' and not p.get('trading_disabled')
                and p['base_currency'] not in STABLES | WRAPPED]
    errors, candidates = [], []
    stats = coin('/stats')
    def volume(p):
        day = stats.get(p['id'], {}).get('stats_24hour', {})
        return finite(day.get('volume',0)) * finite(day.get('last',0))
    products.sort(key=lambda p: (p['base_currency'] not in ('BTC','ETH'), -volume(p)))
    btc = None
    extras = 0
    for p in products:
        sym, key = p['base_currency'], p['id']
        if sym not in ('BTC','ETH'):
            if extras >= 8:
                break
            extras += 1
        try:
            time.sleep(sleep)
            book = coin('/'+key+'/book?level=2')
            ask, bid = finite(book['asks'][0][0]), finite(book['bids'][0][0])
            spread = ask/bid - 1
            if volume(p)<MIN_VOLUME_EUR or not 0<spread<=MAX_SPREAD:
                continue
            url = '/'+key+'/candles?granularity=3600'
            hourly = {r[0]:r for r in coin(url)}
            end = int(now().timestamp())//3600*3600
            missing = sorted(set(range(end-MIN_CANDLES*3600,end,3600))-hourly.keys())
            if missing:
                more = coin(f'{url}&start={missing[0]}&end={missing[-1]+3600}')
                hourly.update({r[0]:r for r in more if r[0] in missing})
            rows = [[t,o,h,l,c,0,v] for t,l,h,o,c,v in sorted(hourly.values())]
            candles = parse_candles(rows, now().timestamp())
            if candles['last_end'] != end:
                raise ValueError('stale candle')
            a = analyse(sym,candles,spread,btc)
            if sym=='BTC':
                btc = a['change_24h_pct']/100
            if a['excluded_pump']:
                continue
            inc = Decimal(p['base_increment']).normalize()
            if inc.as_tuple().digits != (1,):
                raise ValueError('increment')
            a.update(key=key, pair=sym+'/EUR',ask=ask,bid=bid,volume_eur_24h=volume(p),
                     lot_decimals=-inc.as_tuple().exponent, ordermin=p.get('base_min_size') or str(inc),
                     costmin=p['min_market_funds'], spread_pct=spread*100)
            candidates.append(a)
        except Exception as e:
            errors.append(dict(symbol=sym,error=str(e)[:100]))
    if not candidates or btc is None:
        raise ValueError('Coinbase unavailable',errors)
    candidates.sort(key=lambda a:-a['score_code'])
    return dict(schema_version=1, mode='public_scan_only', source='coinbase_fallback',
                collected_end=iso(now()), candidates=candidates, errors=errors,
                top3=[{k:a[k] for k in ('symbol','score_code','ask','bid')} for a in candidates[:3]],
                universe_eur_pairs_passing_filters=len(candidates), execution_eligible=False)


def collect(sleep=C['scanPause']):
    try:
        packet = kraken(sleep)
        if any(a['symbol']=='BTC' for a in packet['candidates']):
            return packet
    except (OSError,ValueError,TypeError,KeyError,IndexError):
        pass
    return fallback(sleep)


def serialize(packet):
    head = ['schema_version', 'mode', 'collected_end', 'top3']
    lines = ['  ' + json.dumps(k) + ': ' + json.dumps(packet[k], separators=(',', ':'), allow_nan=False)
             for k in head]
    lines += ['  ' + json.dumps(k) + ': ' + json.dumps(v, indent=2, allow_nan=False).replace('\n', '\n  ')
              for k, v in packet.items() if k not in head]
    return '{\n' + ',\n'.join(lines) + '\n}\n'


if __name__ == '__main__':
    packet = collect()
    directory = Path('data')
    directory.mkdir(exist_ok=True)
    temp = directory / 'scan.tmp'
    temp.write_text(serialize(packet))
    temp.replace(directory / 'scan.json')
    print(json.dumps({'collected_end': packet['collected_end'], 'top3': packet['top3'],
                      'passing': packet['universe_eur_pairs_passing_filters'],
                      'errors': packet['errors']}))
