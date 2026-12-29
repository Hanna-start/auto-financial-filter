"""List-following simulation over the screener's own historical runs.

Rule (user request 2026-12-01): at the first run buy 1 share of every finalist; at each later run
buy 1 share of newly listed finalists and sell every held stock that left the list; hold the rest.
Prices = the close stored in each run's xlsx (that run's price date). Final value = last run's close.
No fees, taxes, dividends, FX. Same-price-date duplicate runs collapse to the latest run.
Splits: xlsx closes are raw (unadjusted); a position held across a split keeps split-multiplied shares
(split events from yfinance). Each position is also cross-checked against yfinance split-adjusted closes.
Benchmark: each buy amount goes into the market index on the same date and leaves on the same sell date.
"""
import logging
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, yfinance as yf
logging.getLogger('yfinance').setLevel(logging.CRITICAL)
SUFFIX = {'KOSPI': '.KS', 'KOSDAQ': '.KQ', 'US_SP500': '', 'US_ALL': ''}
INDEX = {'KOSPI': '^KS11', 'KOSDAQ': '^KQ11', 'US_SP500': '^GSPC', 'US_ALL': '^GSPC'}


def yf_hist(sym):
    try:
        h = yf.Ticker(sym).history(start='2026-05-25', end='2026-12-03', auto_adjust=False)
        return h if not h.empty else None
    except Exception:
        return None


def close_on(h, d):
    c = h['Close'][h.index.strftime('%Y-%m-%d') <= d]
    return float(c.iloc[-1]) if len(c) else None


def split_factor(h, d0, d1):
    if h is None or 'Stock Splits' not in h:
        return 1.0
    sp = h['Stock Splits']
    days = h.index.strftime('%Y-%m-%d')
    f = 1.0
    for v in sp[(days > d0) & (days <= d1) & (sp > 0)]:
        f *= float(v)
    return f
import sys, re, glob, json, openpyxl
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'backtest' / 'output'
MARKETS = {'KOSPI': '코스피_분기_결과', 'KOSDAQ': '코스닥_분기_결과',
           'US_SP500': '미국_분기_결과', 'US_ALL': '미국전체_분기_결과'}


def load_runs(prefix):
    runs = {}
    for f in sorted(glob.glob(str(ROOT / 'results' / f'{prefix}_2*.xlsx'))):
        ws = openpyxl.load_workbook(f, read_only=True).worksheets[0]
        it = ws.iter_rows(values_only=True)
        hdr = next(it)
        pcol = next(i for i, h in enumerate(hdr) if h and str(h).startswith('현재가'))
        pdate = re.search(r'(\d{4}-\d{2}-\d{2})', hdr[pcol]).group(1)
        scol = hdr.index('결과단계')
        rows = {}
        for r in it:
            if r[0] is None:
                continue
            rows[str(r[0])] = {'name': r[1], 'price': r[pcol], 'final': r[scol] == '최종후보'}
        runs[pdate] = {'file': Path(f).name, 'rows': rows}   # later file with same price date wins
    return dict(sorted(runs.items()))


def simulate(runs, hist=None, idx=None):
    hist = hist or {}
    held, trades, realized, invested = {}, [], 0.0, 0.0
    events = []
    dates = list(runs)
    for d in dates:
        rows = runs[d]['rows']
        finals = {c for c, v in rows.items() if v['final']}
        sold = bought = 0
        for c in sorted(set(held) - finals):
            px = rows.get(c, {}).get('price')
            if px is None:
                raise RuntimeError(f'{d} {c}: no sell price in run')
            f = split_factor(hist.get(c), held[c]['date'], d)
            pnl = px * f - held[c]['cost']
            realized += pnl; sold += 1
            trades.append({'date': d, 'side': 'SELL', 'code': c, 'name': held[c]['name'],
                           'price': px, 'split_factor': f, 'cost': held[c]['cost'], 'pnl': pnl, 'bought': held[c]['date']})
            del held[c]
        for c in sorted(finals - set(held)):
            px = rows[c]['price']
            if px is None:
                raise RuntimeError(f'{d} {c}: finalist without price')
            held[c] = {'cost': px, 'date': d, 'name': rows[c]['name']}
            invested += px; bought += 1
            trades.append({'date': d, 'side': 'BUY', 'code': c, 'name': rows[c]['name'], 'price': px})
        events.append({'date': d, 'file': runs[d]['file'], 'finals': len(finals), 'bought': bought, 'sold': sold})
    last = runs[dates[-1]]['rows']
    open_pos = []
    for c, h in held.items():
        f = split_factor(hist.get(c), h['date'], dates[-1])
        open_pos.append({'code': c, 'name': h['name'], 'bought': h['date'], 'cost': h['cost'], 'date': dates[-1],
                         'price': last[c]['price'], 'split_factor': f, 'pnl': last[c]['price'] * f - h['cost']})
    unrealized = sum(p['pnl'] for p in open_pos)
    positions = [t for t in trades if t['side'] == 'SELL'] + open_pos
    # benchmark: same money, same dates, in the index
    bench = None
    if idx is not None:
        bench = sum(p['cost'] * (close_on(idx, p['date']) / close_on(idx, p['bought']) - 1) for p in positions)
    # cross-check each position against yfinance split-adjusted closes
    checks = []
    for p in positions:
        h = hist.get(p['code'])
        if h is None:
            checks.append({'code': p['code'], 'status': 'no_yf_data'}); continue
        a, b = close_on(h, p['bought']), close_on(h, p['date'])
        ours = (p['pnl'] + p['cost']) / p['cost'] - 1
        ref = b / a - 1 if a and b else None
        checks.append({'code': p['code'], 'name': p['name'], 'bought': p['bought'], 'end': p['date'],
                       'ours': ours, 'yf': ref, 'gap': None if ref is None else ours - ref})
    return {'benchmark_pnl': bench, 'checks': checks,'events': events, 'trades': trades, 'open': open_pos, 'invested_total': invested,
            'realized': realized, 'unrealized': unrealized, 'total_pnl': realized + unrealized,
            'return_on_invested': (realized + unrealized) / invested if invested else None}


if __name__ == '__main__':
    OUT.mkdir(exist_ok=True)
    summary = {}
    for m, prefix in MARKETS.items():
        runs = load_runs(prefix)
        codes = sorted({c for r in runs.values() for c, v in r['rows'].items() if v['final']})
        with ThreadPoolExecutor(max_workers=8) as ex:
            hs = list(ex.map(lambda c: yf_hist(c + SUFFIX[m]), codes))
        hist = {c: h for c, h in zip(codes, hs) if h is not None}
        res = simulate(runs, hist, yf_hist(INDEX[m]))
        big = [x for x in res['checks'] if x.get('gap') is not None and abs(x['gap']) > 0.10]
        res['check_summary'] = {'positions': len(res['checks']), 'no_yf_data': sum(x.get('status') == 'no_yf_data' for x in res['checks']),
                                'gap_over_10pct': len(big)}
        (OUT / f'list_follow_{m}.json').write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
        summary[m] = {k: res[k] for k in ('invested_total', 'realized', 'unrealized', 'total_pnl', 'return_on_invested', 'benchmark_pnl', 'check_summary')}
        print(m, json.dumps(summary[m], ensure_ascii=False, default=float))
    (OUT / 'list_follow_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
