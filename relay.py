"""Public market observations only. No account or trading endpoints."""
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import time
import urllib.request
from decimal import Decimal

UTC = dt.timezone.utc
MAX_AGE = 900

def now():
    return dt.datetime.now(UTC).timestamp()

def iso(t):
    return dt.datetime.fromtimestamp(float(t), UTC).isoformat()

def timestamp(value):
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()

def fresh(t, at):
    return t is not None and 0 <= at - t <= MAX_AGE

def endpoints(exchange, asset):
    if exchange == 'bitstamp':
        base = 'https://www.bitstamp.net/api/v2/'
        pair = asset.lower() + 'eur'
        return {'ticker': f'{base}ticker/{pair}/', 'book': f'{base}order_book/{pair}/',
                'trades': f'{base}transactions/{pair}/?time=minute'}
    if exchange == 'kraken':
        base = 'https://api.kraken.com/0/public/'
        pair = ('XBT' if asset == 'BTC' else asset) + 'EUR'
        return {'ticker': f'{base}Ticker?pair={pair}', 'book': f'{base}Depth?pair={pair}&count=20',
                'trades': f'{base}Trades?pair={pair}&count=50'}
    base = f'https://api.exchange.coinbase.com/products/{asset}-EUR/'
    return {'ticker': base + 'ticker', 'book': base + 'book?level=2', 'trades': base + 'trades?limit=50'}

def fetch(url):
    start = now()
    request = urllib.request.Request(url, headers={'User-Agent': 'crypto-market-relay/1.0', 'Accept': 'application/json', 'Cache-Control': 'no-cache'})
    # One attempt per endpoint. No retries on rate limits, no credentials.
    with urllib.request.urlopen(request, timeout=7) as response:
        raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError('Response too large')
        data = json.loads(raw)
        return {'url': url, 'requested_at': iso(start), 'received_at': iso(now()),
                'http_date': response.headers.get('Date'), 'cache_age': response.headers.get('Age'),
                'sha256': hashlib.sha256(raw).hexdigest(), 'data': data}

def kraken_data(data):
    if data['error']:
        raise ValueError('Kraken: ' + ', '.join(data['error']))
    return next(v for k, v in data['result'].items() if k != 'last')

def normalize(exchange, asset, responses, at):
    t, b, trades = [responses[k]['data'] for k in ('ticker', 'book', 'trades')]
    if exchange == 'kraken':
        t, b, trades = map(kraken_data, (t, b, trades))
        volume, last = t['v'][1], t['c'][0]
        ticker_at, book_at = None, None
        ticks = [{'id': str(x[6]) if len(x) > 6 else None, 'price': str(x[0]), 'amount': str(x[1]), 'timestamp': float(x[2])} for x in trades]
    elif exchange == 'bitstamp':
        volume, last = t['volume'], t['last']
        ticker_at, book_at = timestamp(t['timestamp']), timestamp(b['timestamp'])
        ticks = [{'id': str(x['tid']), 'price': str(x['price']), 'amount': str(x['amount']), 'timestamp': timestamp(x['date'])} for x in trades]
    else:
        volume, last = t['volume'], t['price']
        ticker_at, book_at = timestamp(t.get('time')), timestamp(b.get('time'))
        ticks = [{'id': str(x['trade_id']), 'price': str(x['price']), 'amount': str(x['size']), 'timestamp': timestamp(x['time'])} for x in trades]
    bids, asks = b['bids'][:20], b['asks'][:20]
    if not bids or not asks or not ticks:
        raise ValueError('Missing book or trades')
    for row in bids + asks:
        if any(not Decimal(str(v)).is_finite() or Decimal(str(v)) <= 0 for v in row[:2]):
            raise ValueError('Invalid price/size')
    bid, ask = Decimal(str(bids[0][0])), Decimal(str(asks[0][0]))
    if ask <= bid:
        raise ValueError('Crossed/locked book')
    if any(Decimal(str(bids[i][0])) < Decimal(str(bids[i+1][0])) for i in range(len(bids)-1)) or any(Decimal(str(asks[i][0])) > Decimal(str(asks[i+1][0])) for i in range(len(asks)-1)):
        raise ValueError('Unsorted book')
    if not Decimal(str(volume)).is_finite() or Decimal(str(volume)) < 0:
        raise ValueError('Invalid volume')
    for tick in ticks:
        if tick['timestamp'] is None or any(not Decimal(tick[k]).is_finite() or Decimal(tick[k]) <= 0 for k in ('price', 'amount')):
            raise ValueError('Invalid trade')
    latest = max(x['timestamp'] for x in ticks)
    reasons = []
    if not fresh(latest, at): reasons.append('trade_stale_or_future')
    if not fresh(book_at, at): reasons.append('book_time_missing_stale_or_future')
    if exchange == 'kraken': reasons.append('ticker_has_no_event_timestamp')
    elif not fresh(ticker_at, at): reasons.append('ticker_stale_or_future')
    return {'exchange': exchange, 'pair': asset + '/EUR', 'market_type': 'spot',
            'last': str(last), 'bid': str(bid), 'ask': str(ask), 'spread': str(ask-bid),
            'volume_24h_base': str(volume), 'volume_unit': asset,
            'ticker_timestamp': ticker_at, 'ticker_time_semantics': 'last_trade' if exchange == 'coinbase' else 'snapshot' if exchange == 'bitstamp' else 'unavailable',
            'book_timestamp': book_at, 'book_time_semantics': 'snapshot' if book_at else 'unavailable; Kraken level timestamps are not snapshot timestamps',
            'bids': bids, 'asks': asks, 'book_levels_retained': 20,
            'trades': sorted(ticks, key=lambda x:x['timestamp'], reverse=True)[:50],
            'latest_trade_timestamp': latest, 'freshness_checked_at': iso(at),
            'freshness_blockers': reasons, 'timestamp_checks_passed': not reasons,
            'execution_eligible': False, 'eligibility_note': 'Data only; consumer must recheck age, provider delay, fees, state, signal and unchanged risk rules.',
            'provenance': {k:{a:v for a,v in r.items() if a != 'data'} for k,r in responses.items()}}

def collect_market(exchange, asset):
    responses, errors = {}, {}
    for kind, url in endpoints(exchange, asset).items():
        try: responses[kind] = fetch(url)
        except Exception as exc: errors[kind] = {'url': url, 'error': str(exc), 'at': iso(now())}
        time.sleep(0.35)
    if errors:
        return {'exchange': exchange, 'pair': asset+'/EUR', 'status': 'error', 'errors': errors, 'execution_eligible': False}
    try:
        return dict(normalize(exchange, asset, responses, now()), status='ok')
    except Exception as exc:
        return {'exchange': exchange, 'pair': asset+'/EUR', 'status': 'invalid', 'error': str(exc), 'execution_eligible': False}

def collect_exchange(exchange):
    return [collect_market(exchange, asset) for asset in ('BTC', 'ETH')]

def screening_market(market):
    """Small derived preview for screening, never sufficient for execution."""
    fields = ('exchange', 'pair', 'status', 'market_type', 'last', 'bid', 'ask', 'spread',
              'volume_24h_base', 'volume_unit', 'ticker_timestamp', 'ticker_time_semantics',
              'book_timestamp', 'latest_trade_timestamp', 'freshness_blockers')
    view = {key: market[key] for key in fields if key in market}
    view['execution_eligible'] = False
    if market.get('status') != 'ok':
        view['error'] = str(market.get('error', market.get('errors', 'unknown')))[:160]
    else:
        trades = market.get('trades', [])
        view['sample_count'] = len(trades)
        if trades:
            view['sample_oldest_time'] = trades[-1]['timestamp']
            view['sample_oldest_price'] = trades[-1]['price']
            view['sample_latest_price'] = trades[0]['price']
        view['top_bid_amount'] = market['bids'][0][1]
        view['top_ask_amount'] = market['asks'][0][1]
    return view

def serialize_packet(packet):
    """Keep the original complete packet; put the compact preview on the first 10 lines."""
    header = {k: v for k, v in packet.items() if k != 'markets'}
    keys = ['screening', 'packet_id', 'collected_start', 'collected_end', 'run_id',
            'run_attempt', 'schema_version', 'mode', 'max_age_seconds']
    lines = ['  ' + json.dumps(k) + ': ' + json.dumps(header[k], separators=(',', ':'), allow_nan=False)
             for k in keys]
    lines += ['  ' + json.dumps(k) + ': ' + json.dumps(v, allow_nan=False)
              for k, v in header.items() if k not in keys]
    lines.append('  "markets": ' + json.dumps(packet['markets'], indent=2, allow_nan=False))
    return '{\n' + ',\n'.join(lines) + '\n}\n'

def collect():
    start = now()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        markets = [m for group in pool.map(collect_exchange, ('bitstamp','kraken','coinbase')) for m in group]
    packet = {'schema_version': 1, 'mode': 'public_market_data_only', 'collected_start': iso(start),
              'collected_end': iso(now()), 'max_age_seconds': MAX_AGE, 'markets': markets,
              'run_id': os.environ.get('GITHUB_RUN_ID'), 'run_attempt': os.environ.get('GITHUB_RUN_ATTEMPT')}
    packet['screening'] = [screening_market(m) for m in markets]
    packet['packet_id'] = 'CRYPTO-' + hashlib.sha256(json.dumps(packet, sort_keys=True).encode()).hexdigest()[:20]
    return packet

if __name__ == '__main__':
    packet = collect()
    directory = Path('data')
    directory.mkdir(exist_ok=True)
    temp = directory / 'latest.tmp'
    temp.write_text(serialize_packet(packet))
    temp.replace(directory / 'latest.json')
    print(json.dumps({'packet_id': packet['packet_id'], 'collected_end':packet['collected_end'], 'markets':[{k:m.get(k) for k in ('exchange','pair','status','freshness_blockers','error')} for m in packet['markets']]}))
