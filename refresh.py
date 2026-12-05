#!/usr/bin/env python3
"""Rebuild the Polymarket portfolio dashboard (Nothing Ever Happens Book).

Fetches live positions and the last 24h of wallet activity, computes a
trade-adjusted 24h change per position, and writes portfolio/portfolio.html.
"""
import datetime, html, json, os, re, time, urllib.error, urllib.parse, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import pnl
from favicon import FAVICON

os.environ['TZ'] = 'Europe/Copenhagen'  # cloud runners are on UTC; all times on the page are Copenhagen
time.tzset()

WALLET = '0x9d4a9ff98bdce01ff8081362f676749db0c85887'
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'portfolio.html')
RESEARCH = os.path.join(HERE, 'research.json')  # "why it moved" notes, keyed by asset id
MAX_MOVE = 3.0  # cents; full width of the 24h bar
SIG_MOVE = 2.0  # cents; a position needs research when its price moves this much ...
SIG_USD = 10.0  # ... or its 24h $ change is at least this
SELL_DEPTH = 0.05  # sell value walks the bids from the best one down to this far below it (hunt/hunt.py has the same)
TRADE_DAYS = 7  # `trade:` lines in the output (for the routine's summary) cover fills from this many days
UA = {'User-Agent': 'Mozilla/5.0'}


def get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def pages(url):
    """Every row of a Data API v2 list, following its next_cursor (v2 has no offset)."""
    rows, cursor = [], None
    while True:
        d = get(url + (f'&cursor={urllib.parse.quote(cursor)}' if cursor else ''))
        rows += d['data']
        cursor = d['pagination'].get('next_cursor')
        if not cursor:
            return rows


NOW = int(time.time())
T0 = NOW - 86400
SNAP = datetime.datetime.fromtimestamp(NOW)
WIN = datetime.datetime.fromtimestamp(T0)
TODAY = SNAP.date()


def price_24h_ago(asset):
    """(price at T0, last price, 24h series) from CLOB history; Nones when the market has no recent history."""
    # retried: the CLOB sometimes answers 500 "pg: connection pool timeout" for one request in a dozen
    h = pnl.retrying(get, f'https://clob.polymarket.com/prices-history?market={asset}'
                     f'&startTs={T0 - 7200}&endTs={NOW}&fidelity=10').get('history', [])
    if not h:
        return None, None, []
    before = [x for x in h if x['t'] <= T0]
    start = before[-1] if before else h[0]
    series = [(T0, start['p'])] + [(x['t'], x['p']) for x in h if x['t'] > T0]
    return start['p'], h[-1]['p'], series


def book_bids(asset):
    """A token's bids, best first, as (price, shares); None when the CLOB doesn't answer."""
    try:
        k = pnl.retrying(get, f'https://clob.polymarket.com/book?token_id={asset}')
    except Exception as e:
        print(f'  sell: no order book for {asset} ({e})')
        return None
    return sorted(((float(o['price']), float(o['size'])) for o in k.get('bids') or []), reverse=True)


def sell_fill(bids, size):
    """Selling `size` shares now: (shares sold, cash). It takes the bids from the best one down to SELL_DEPTH below
    it; shares beyond those have no buyer near the price and stay unsold, rather than being priced at stray low bids.
    hunt/hunt.py's sell_fill() and its REFRESH_JS apply the same rule."""
    if not bids:
        return 0.0, 0.0
    floor = bids[0][0] - SELL_DEPTH - 1e-9
    left, cash = size, 0.0
    for px, sz in bids:
        if px < floor or left <= 1e-9:
            break
        take = min(left, sz)
        cash += take * px
        left -= take
    return size - left, cash


def load_paired():
    """The Polymarket tokens that are or were a cross-venue pair's leg (hunt.py's note_paired(), in the hunt's state).
    Since 5 Dec 2026 (Mads's request) the brief leaves them out of its positions, totals and Profit/Loss: the pairs
    page (/pairs/) has the pairs, both venues, with their own P/L."""
    try:
        with open(os.path.join(HERE, 'hunt', 'work', 'state.json')) as fh:
            return set(((json.load(fh).get('paired') or {}).get('poly') or {}))
    except (OSError, ValueError):
        print('  pairs: no hunt state, so no pair legs are left out')
        return set()


PAIRED = load_paired()

# ---- fetch ---------------------------------------------------------------
# Data API v2: snake_case rows; the default OPEN status includes redeemable winners, filter_amount is v1's sizeThreshold
positions_all = pages(f'https://data-api.polymarket.com/v2/positions?user={WALLET}&limit=500&filter_amount=0.1')
positions = [p for p in positions_all if p['token_id'] not in PAIRED]  # the pairs' legs are on the pairs page
activity_all = pages(f'https://data-api.polymarket.com/v2/activity?user={WALLET}&start={NOW - TRADE_DAYS * 86400}&limit=500')
activity = [a for a in activity_all if a['timestamp'] >= T0 and a.get('token_id') not in PAIRED]
if len(positions) < len(positions_all):
    print(f'  pairs: {len(positions_all) - len(positions)} pair legs left out of the positions, totals and Profit/Loss')

flows = defaultdict(lambda: dict(buy_sh=0.0, buy_cash=0.0, sell_sh=0.0, sell_cash=0.0))
meta = {}
for a in activity:
    if a['type'] == 'TRADE':
        f = flows[a['token_id']]
        if a['side'] == 'BUY':
            f['buy_sh'] += a['size']; f['buy_cash'] += a['usdc_size']
        else:
            f['sell_sh'] += a['size']; f['sell_cash'] += a['usdc_size']
        meta.setdefault(a['token_id'], a)
    elif a['type'] == 'REDEEM' and a.get('token_id'):
        # Treat a redemption as a sale at the payout: $1 a share for the winning side, $0 for the losing one.
        # v2 rows name the token actually redeemed; don't assume it was the winner (a lost Norway No once
        # showed up as Norway Yes −$79.50).
        f = flows[a['token_id']]
        f['sell_sh'] += a['size']; f['sell_cash'] += a['usdc_size']; f['redeemed'] = True
        meta.setdefault(a['token_id'], a)

rows = []
held = set()
for p in positions:
    held.add(p['token_id'])
    p24, _, series = price_24h_ago(p['token_id'])
    rows.append(dict(asset=p['token_id'], title=p['title'], outcome=p['outcome'], event=p['event_slug'],
                     end=p['end_date'], size=p['current_size'], avg=p['avg_price'], now=p['current_price'], p24=p24,
                     traded=p['entry_cost_usdc'], towin=p['current_size'], value=p['current_value'],
                     pnl=p['unrealized_pnl'], pct=p['percent_pnl'], redeemable=p['redeemable'], closed=False,
                     series=series))
for asset, a in meta.items():
    if asset in held:
        continue
    p24, last, series = price_24h_ago(asset)
    rows.append(dict(asset=asset, title=a['title'], outcome=a['outcome'], event=a.get('event_slug'),
                     end=None, size=0, avg=None, now=last if last is not None else 0, p24=p24,
                     traded=0, towin=0, value=0, pnl=0, pct=0, redeemable=False, closed=True,
                     series=series))

for r in rows:
    f = flows.get(r['asset'], dict(buy_sh=0, buy_cash=0, sell_sh=0, sell_cash=0))
    r['flows'] = f
    r['sh24'] = r['size'] - f['buy_sh'] + f['sell_sh']
    base = r['p24'] if r['p24'] is not None else r['now']
    # value now - value 24h ago - cash in + cash out (fees are inside usdc_size)
    r['d24'] = r['size'] * r['now'] - r['sh24'] * base - f['buy_cash'] + f['sell_cash']
    r['move'] = (r['now'] - base) * 100
    r['sig'] = abs(r['move']) >= SIG_MOVE or abs(r['d24']) >= SIG_USD

rows.sort(key=lambda r: -r['value'])
open_rows = [r for r in rows if not r['redeemable'] and not r['closed']]
closed = [r for r in rows if r['closed']]
resolved = [r for r in rows if r['redeemable']]

# Sell value: what each open position would bring if sold now (sell_fill); None when its order book didn't load.
with ThreadPoolExecutor(8) as ex:
    for r, bids in zip(open_rows, ex.map(book_bids, [r['asset'] for r in open_rows])):
        if bids is None:
            r['sell'] = None
            continue
        sold, cash = sell_fill(bids, r['size'])
        # gap: the price given up on the shares the bids take, against the mid; rest: the mid value of the shares they don't
        r['sell'] = dict(sold=sold, cash=cash, unsold=r['size'] - sold,
                         gap=cash - sold * r['now'], rest=(r['size'] - sold) * r['now'])

try:
    with open(RESEARCH) as fh:
        research = json.load(fh)
except FileNotFoundError:
    research = {}


# ---- formatting ----------------------------------------------------------
def cents(p):
    return f"{p*100:.2f}".rstrip('0').rstrip('.') + '¢'


def usd(x, sign=False):
    s = f"${abs(x):,.2f}"
    if not sign:
        return s
    if round(x, 2) == 0:
        return '$0.00'
    return ('+' if x > 0 else '−') + s


def tone(x):
    x = round(x, 2)
    return 'up' if x > 0 else 'down' if x < 0 else 'flat'


def fmt_date(d):
    return f"{d.day} {d.strftime('%b')} {d.year}"


def end_chip(end):
    if not end or end.startswith('1970'):
        return ''
    d = datetime.date.fromisoformat(end[:10])
    if d.month == 1 and d.day == 1:  # Polymarket lists "by 31 Dec" markets as ending 1 Jan
        d -= datetime.timedelta(days=1)
    if d < TODAY:
        return f'<span class="chip-warn">ended {fmt_date(d)} · awaiting resolution</span>'
    if d == TODAY:
        return '<span class="chip-warn">ends today</span>'
    return f'<span>ends {fmt_date(d)}</span>'


def bar(dc):
    frac = max(-1, min(1, dc / MAX_MOVE))
    w = abs(frac) * 50
    pos = f"left:50%;width:{w:.1f}%" if frac >= 0 else f"right:50%;width:{w:.1f}%"
    return f'<span class="rail" aria-hidden="true"><span class="fill {tone(dc)}" style="{pos}"></span></span>'


def spark(series, now, p24):
    """24h price line as inline SVG; dashed line marks the price 24h ago."""
    pts = series + [(NOW, now)] if series else [(T0, now), (NOW, now)]
    W, H, pad = 112, 30, 3
    ps = [p for _, p in pts]
    lo, hi = min(ps), max(ps)
    if hi - lo < 0.01:  # keep flat-ish lines from filling the box
        mid = (hi + lo) / 2
        lo, hi = mid - 0.005, mid + 0.005
    x = lambda t: (t - T0) / (NOW - T0) * W
    y = lambda p: pad + (hi - p) / (hi - lo) * (H - 2 * pad)
    line = ' '.join(f"{x(t):.1f},{y(p):.1f}" for t, p in pts)
    b = y(p24 if p24 is not None else now)
    # data-t/data-p feed the hover readout (HOVER_JS); one entry per polyline point.
    return (f'<svg class="spark {tone(now - (p24 if p24 is not None else now))}" viewBox="0 0 {W} {H}" '
            f'width="{W}" height="{H}" role="img" aria-label="24h price, {cents(lo)} to {cents(hi)}" '
            f'data-t="{" ".join(str(t) for t, _ in pts)}" data-p="{" ".join(f"{p:g}" for _, p in pts)}">'
            f'<line x1="0" x2="{W}" y1="{b:.1f}" y2="{b:.1f}" class="base"/>'
            f'<polyline points="{line}"/><circle cx="{x(NOW):.1f}" cy="{y(now):.1f}" r="2"/>'
            f'<g class="hover"><line y1="0" y2="{H}"/><circle r="2.5"/></g></svg>')


def why_box(r):
    """The research note for a significant mover, from research.json when it covers this window."""
    n = research.get(r['asset'])
    if not r['sig'] or not n or n.get('as_of', '') < f"{WIN:%Y-%m-%d}":
        return ''
    src = ' · '.join(f'<a href="{html.escape(s["url"])}">{html.escape(s["label"])}</a>' for s in n.get('sources', []))
    return (f'<div class="why-box"><span class="why-k">Why it moved</span>'
            f'<p>{html.escape(n["summary"])}</p>{f"<div class=why-src>{src}</div>" if src else ""}</div>')


def why(r):
    """Research row for a significant mover in this page's own positions table."""
    box = why_box(r)
    return f'<tr class="why"><td colspan="5">{box}</td></tr>' if box else ''


def sell_cell(r):
    """The Sell now column: cash for the whole position at the bids (sell_fill), its average price and what that
    gives up against the mid, and the shares no bid near the price would take (with their value at the mid)."""
    s = r['sell']
    if s is None:
        return '<td class="num"><span class="faint">–</span><div class="sub">no order book</div></td>'
    if s['sold'] < 0.005:
        return (f'<td class="num"><b>$0.00</b><div class="sub down">no bids for {usd(s["rest"])}</div></td>')
    out = (f'<td class="num"><b>{usd(s["cash"])}</b><div class="sub">at {cents(s["cash"] / s["sold"])} · '
           f'<span class="{tone(s["gap"])}">{usd(s["gap"], True)}</span></div>')
    if s['unsold'] >= 0.5:
        out += f'<div class="sub down">{s["unsold"]:,.0f} sh no bid</div><div class="sub">{usd(s["rest"])} at mid</div>'
    return out + '</td>'


def side(outcome):
    return f'<span class="side">{html.escape(outcome)}</span>'


def short(title):
    t = title[5:] if title.startswith('Will ') else title
    return t.rstrip('?')


tot_value = sum(r['value'] for r in open_rows)
tot_cost = sum(r['traded'] for r in open_rows)
tot_pnl = sum(r['pnl'] for r in open_rows)
tot_win = sum(r['towin'] for r in open_rows)
tot_d24 = sum(r['d24'] for r in open_rows)
closed_d24 = sum(r['d24'] for r in closed) + sum(r['d24'] for r in resolved)
d24_all = tot_d24 + closed_d24
redeem_value = sum(r['value'] for r in resolved)
priced = [r for r in open_rows if r['sell']]
tot_sell = sum(r['sell']['cash'] for r in priced)
sell_gap = sum(r['sell']['gap'] for r in priced)  # below the mid, on the shares the bids take
short_rows = [r for r in priced if r['sell']['unsold'] >= 0.5]
unsold_value = sum(r['sell']['rest'] for r in short_rows)  # at the mid, the shares no bid near the price takes
no_book = len(open_rows) - len(priced)

HUNT = os.path.join(HERE, 'site', 'hunt', 'summary.json')  # written by hunt/hunt.py build ...
HUNT_SECTION = os.path.join(HERE, 'hunt', 'work', 'section.html')  # ... with the page's Mispricing hunt section ...
HUNT_NAV = os.path.join(HERE, 'hunt', 'work', 'nav.json')  # ... and its tabs and Refresh button for the top menu


def load_hunt():
    try:
        with open(HUNT) as fh:
            h = json.load(fh)
    except (OSError, ValueError):
        print('  hunt: no summary, hunt parts left out')
        return None
    if h.get('day') != f'{TODAY}':
        print(f"  hunt: summary is from {h.get('day')}, hunt parts left out")
        return None
    return h


hunt = load_hunt()


def fair_chip(r):
    """This position's fair value and hold-vs-sell from today's hunt."""
    v = ((hunt or {}).get('positions') or {}).get(r['asset'])
    if not v or v.get('fair') is None:
        return ''
    if v.get('tot') is None:
        return f'<a class="fair" href="#hunt-positions">fair {cents(v["fair"])}</a>'
    t = v['tot']
    tone_cls = 'down' if t < 0 else 'up' if t >= 0.02 else ''
    return f'<a class="fair {tone_cls}" href="#hunt-positions">fair {cents(v["fair"])} · hold vs sell {t * 100:+.1f}%</a>'


trs = []
for r in open_rows:
    f = r['flows']
    notes = []
    if f['buy_sh']: notes.append(f"bought {f['buy_sh']:,.0f} in last 24h")
    if f['sell_sh']: notes.append(f"sold {f['sell_sh']:,.0f} in last 24h")
    dc = r['move']
    move_lbl = f"{'+' if dc > 0.05 else '−' if dc < -0.05 else '±'}{abs(dc):.1f}¢"
    p24 = r['p24'] if r['p24'] is not None else r['now']
    link = f"https://polymarket.com/event/{html.escape(r['event'])}" if r['event'] else '#'
    trs.append(f'''
<tr>
  <td class="mkt"><a href="{link}">{html.escape(r['title'])}</a>
    <div class="meta">{side(r['outcome'])}<span>{usd(r['traded'])} traded</span>{end_chip(r['end'])}{fair_chip(r)}</div></td>
  <td class="num">{cents(r['avg'])}<span class="arrow">→</span><b>{cents(r['now'])}</b><div class="sub {tone(r['pnl'])}">{usd(r['pnl'], True)} ({r['pct']:+.1f}%)</div></td>
  {sell_cell(r)}
  <td class="chart">{spark(r['series'], r['now'], r['p24'])}</td>
  <td class="d24">
    <div class="d24-top"><b class="{tone(r['d24'])}">{usd(r['d24'], True)}</b>{bar(dc)}</div>
    <div class="sub">{cents(p24)} → {cents(r['now'])} <span class="{tone(dc)}">{move_lbl}</span></div>
    {''.join(f'<div class="note">{n}</div>' for n in notes)}
  </td>
</tr>{why(r) if r['sig'] else ''}''')

movers = sorted([r for r in open_rows + closed if round(r['d24'], 2) != 0], key=lambda r: -abs(r['d24']))[:3]


def closed_item(r):
    f = r['flows']
    verb = 'Redeemed' if f.get('redeemed') else 'Sold'
    parts = [f"{verb} {f['sell_sh']:,.1f} shares for {usd(f['sell_cash'])} after fees."]
    if f['buy_sh']:
        parts.insert(0, f"Bought {f['buy_sh']:,.1f} for {usd(f['buy_cash'])}.")
    if r['p24'] is not None:
        parts.append(f"Price 24h ago was {cents(r['p24'])}, so this "
                     f"{'added' if r['d24'] >= 0 else 'cost'} <b class=\"{tone(r['d24'])}\">{usd(r['d24'], True)}</b> for the day.")
    return (f'<li><span class="li-title">{html.escape(r["title"])} {side(r["outcome"])}</span>'
            f'<span class="li-body">{" ".join(parts)}</span></li>')


# ---- weather: Saturn nights from the east balcony + today in Copenhagen -----
# Method from the ASICAP sessions: cloud per model over the hours Saturn is above ~25°,
# and seeing ranked by 925 hPa wind (sharp night 09-26: 4-6 m/s, blurry 09-27: 16-19 m/s).
# Only low and mid cloud blocks Saturn: 03 Oct read 97% total cloud, all of it high cirrus, and imaged fine.
LAT, LON = 55.69, 12.56
MODELS = [('ecmwf_ifs025', 'ECMWF'), ('icon_seamless', 'ICON'), ('gfs_seamless', 'GFS'),
          ('dmi_seamless', 'DMI'), ('metno_seamless', 'MetNo')]
LOCAL_ONLY_DAYS = 3  # DMI and MetNo repeat ECMWF after ~2.5 days, so only count them for the first nights
# (evening date, roof clearance, passes az 195°), minutes after that evening's midnight
SATURN = [(datetime.date(2026, 9, 16), 1271, 1625), (datetime.date(2026, 10, 4), 1201, 1550),
          (datetime.date(2026, 11, 1), 1031, 1373), (datetime.date(2026, 12, 1), 988, 1251),
          (datetime.date(2027, 1, 20), 1022, 1058)]
WMO = {0: 'clear', 1: 'mostly clear', 2: 'partly cloudy', 3: 'overcast', 45: 'fog', 48: 'fog',
       51: 'drizzle', 53: 'drizzle', 55: 'drizzle', 61: 'light rain', 63: 'rain', 65: 'heavy rain',
       80: 'showers', 81: 'showers', 82: 'heavy showers', 95: 'thunderstorms', 96: 'thunderstorms', 99: 'thunderstorms'}


def saturn_window(d):
    """(start, end) when Saturn is above ~25° and still inside the east balcony's clear arc, or None."""
    for (d0, c0, e0), (d1, c1, e1) in zip(SATURN, SATURN[1:]):
        if d0 <= d <= d1:
            f = (d - d0).days / (d1 - d0).days
            start = c0 + (c1 - c0) * f + 120  # ~2 h after clearing the roof
            end = e0 + (e1 - e0) * f
            if start >= end:
                return None
            midnight = datetime.datetime.combine(d, datetime.time())
            return midnight + datetime.timedelta(minutes=start), midnight + datetime.timedelta(minutes=end)
    return None


RETRY_WAITS = (5, 10, 20, 40, 60, 90)  # about 4 in 10 TLS handshakes from cloud IPs fail at random


def retryable(e):
    return getattr(e, 'code', None) in (429, 500, 502, 503, 504) or any(s in str(e) for s in ('timed out', 'EOF occurred'))


def get_patiently(url):
    """Open-Meteo rate-limits shared cloud IPs (429) and the multi-model call can be slow: back off and retry."""
    for wait in (*RETRY_WAITS, None):
        try:
            return get(url, timeout=90)
        except Exception as e:
            if wait is None or not retryable(e):
                raise
            print(f"  weather: {e}, retrying in {wait}s")
            time.sleep(wait)


def fetch_failure(e):
    """Why the forecast request failed, in words for the report."""
    code = getattr(e, 'code', None)
    if code:
        try:  # Open-Meteo explains refusals in a JSON body: {"error": true, "reason": "..."}
            detail = 'Its reply: ' + json.load(e)['reason']
        except Exception:
            detail = ''
        what = ('blocked the request (HTTP 429, rate limited)' if code == 429 else
                f'refused the request (HTTP {code} {e.reason})' if code < 500 else
                f'had a server error (HTTP {code} {e.reason})')
    elif 'timed out' in str(e) or isinstance(e, urllib.error.URLError):
        what, detail = 'could not be reached', f'Error: {getattr(e, "reason", e)}'
    else:
        what, detail = 'sent a forecast this script could not read', f'Error: {type(e).__name__}: {e}'
    msg = f'Open-Meteo {what} at {datetime.datetime.now():%H:%M}'
    if retryable(e):
        msg += f', and again on {len(RETRY_WAITS)} retries over {sum(RETRY_WAITS) / 60:.1f} min'
    return f'{msg}. {detail}'.strip()


def fetch_weather():
    base = (f'https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}'
            '&timezone=Europe/Copenhagen&wind_speed_unit=ms')
    hourly = get_patiently(base + '&forecast_days=8&models=' + ','.join(m for m, _ in MODELS) +
                 '&hourly=cloud_cover_low,cloud_cover_mid,cloud_cover_high,wind_speed_925hPa,temperature_2m,dew_point_2m')['hourly']
    today = get_patiently(base + '&forecast_days=1&daily=weather_code,temperature_2m_max,temperature_2m_min,'
                'precipitation_sum,precipitation_probability_max,wind_speed_10m_max,sunset')['daily']
    idx = {t: i for i, t in enumerate(hourly['time'])}
    nights = []
    for n in range(7):
        d = TODAY + datetime.timedelta(days=n)
        w = saturn_window(d)
        if not w or w[1] <= SNAP:
            continue
        hours, h = [], w[0].replace(minute=0)
        while h < w[1]:
            if f'{h:%Y-%m-%dT%H:00}' in idx:
                hours.append(idx[f'{h:%Y-%m-%dT%H:00}'])
            h += datetime.timedelta(hours=1)
        if not hours:
            continue
        use = [(m, lbl) for m, lbl in MODELS if n < LOCAL_ONLY_DAYS or m not in ('dmi_seamless', 'metno_seamless')]
        mean = lambda k: sum(hourly[k][i] for i in hours) / len(hours)
        # Blocking cloud per hour is the thicker of the low and mid layers; high cirrus is reported separately.
        cloud = {lbl: sum(max(hourly[f'cloud_cover_low_{m}'][i], hourly[f'cloud_cover_mid_{m}'][i])
                          for i in hours) / len(hours) for m, lbl in use}
        high = sorted(mean(f'cloud_cover_high_{m}') for m, _ in use)
        wind = sorted(mean(f'wind_speed_925hPa_{m}') for m, _ in use)
        spread = sorted(min(hourly[f'temperature_2m_{m}'][i] - hourly[f'dew_point_2m_{m}'][i] for i in hours)
                        for m, _ in use)
        cl = sorted(cloud.values())
        nights.append(dict(date=d, start=w[0], end=w[1], cloud=cloud, cloud_med=cl[len(cl) // 2],
                           wind=wind[len(wind) // 2], wind_lo=wind[0], wind_hi=wind[-1],
                           dew=spread[len(spread) // 2], high=high[len(high) // 2]))
    return nights, today


def verdict(n):
    if n['cloud_med'] <= 30:
        if n['wind'] <= 7:
            return 'up', 'Go: clear, steady air'
        if n['wind'] <= 12:
            return 'flat', 'Clear, fair seeing'
        return 'flat', 'Clear, poor seeing'
    if n['cloud_med'] <= 60:
        return 'flat', 'Maybe'
    return 'down', 'Out'


def weather_section():
    try:
        nights, today = fetch_weather()
    except Exception as e:  # the portfolio must still build when the forecast is down, but say why it is missing
        msg = fetch_failure(e)
        print(f"  weather: skipped ({msg})")
        return ('<section class="weather" id="weather"><h2>Weather</h2>'
                f'<p class="wx-today"><span class="chip-warn">No forecast today</span> {html.escape(msg)}</p>'
                '</section>')
    day = (f"{WMO.get(today['weather_code'][0], 'mixed')}, "
           f"{today['temperature_2m_min'][0]:.0f}–{today['temperature_2m_max'][0]:.0f} °C, "
           f"rain {today['precipitation_sum'][0]:.1f} mm ({today['precipitation_probability_max'][0]}%), "
           f"wind up to {today['wind_speed_10m_max'][0]:.0f} m/s · sunset {today['sunset'][0][11:]}")
    print(f"  weather today: {day}")
    rows = []
    for n in nights:
        t, label = verdict(n)
        cells = ''
        for _, lbl in MODELS:
            v = n['cloud'].get(lbl)
            cells += (f'<td class="num cc" style="--c:{min(v, 100):.0f}">{v:.0f}%</td>' if v is not None
                      else '<td class="num faint" title="Repeats ECMWF this far out">–</td>')
        dew = ' <span class="chip-warn">dew</span>' if n['dew'] <= 2 else ''
        if n['cloud_med'] <= 60 and n['high'] > 50:
            dew = f' <span class="chip-warn" title="High cloud {n["high"]:.0f}%">cirrus</span>' + dew
        rows.append(f'<tr><td class="mkt"><b>{n["date"]:%a} {n["date"].day} {n["date"]:%b}</b>'
                    f'<div class="sub">{n["start"]:%H:%M}–{n["end"]:%H:%M}</div></td>{cells}'
                    f'<td class="num"><b>{n["wind"]:.0f} m/s</b><div class="sub">{n["wind_lo"]:.0f}–{n["wind_hi"]:.0f}</div></td>'
                    f'<td><span class="verdict {t}">{label}</span>{dew}</td></tr>')
        print(f"  saturn night {n['date']:%a %d %b} {n['start']:%H:%M}-{n['end']:%H:%M}: "
              f"low/mid cloud median {n['cloud_med']:.0f}% {dict((k, round(v)) for k, v in n['cloud'].items())} "
              f"high {n['high']:.0f}%, 925hPa {n['wind']:.0f} m/s, dew spread {n['dew']:.1f} °C -> {label}")
    heads = ''.join(f'<th>{lbl}</th>' for _, lbl in MODELS)
    if rows:
        table = ('<div class="table-box"><table class="wx"><thead><tr><th>Night · Saturn &gt;25°</th>'
                 f'{heads}<th>Wind 925 hPa</th><th style="text-align:left">Verdict</th></tr></thead>'
                 f'<tbody>{"".join(rows)}</tbody></table></div>')
    else:
        table = '<p class="wx-note">Saturn is outside the east balcony window this week.</p>'
    return ('<section class="weather" id="weather"><h2>Weather</h2>'
            f'<p class="wx-today"><b>Copenhagen today:</b> {html.escape(day)}</p>'
            f'<h3>Saturn nights from the east balcony</h3>{table}'
            '<p class="wx-note">Cloud is each model\'s average low and mid cloud over the hours Saturn is above ~25° '
            'and inside the balcony\'s clear arc. High cirrus is left out because bright Saturn images through it; '
            '"cirrus" flags nights where most models expect it. Wind at 925 hPa (~800 m up) sets the seeing: 4–6 m/s gave the sharp 26 Sep night, '
            '16–19 m/s the blurry 27 Sep one. "Dew" means the air comes within 2 °C of its dew point. '
            'DMI and MetNo repeat ECMWF after about 2.5 days, so they are left out beyond that. Forecasts: Open-Meteo.</p>'
            '</section>')


def hunt_section():
    """The Positions table and the Mispricing hunt (their own styles and scripts, all scoped to #hunt-scope), if
    hunt/hunt.py built them today, with this script's figures filled into the Positions table (fill_positions)."""
    if not hunt:
        return ''
    try:
        with open(HUNT_SECTION) as fh:
            section = fh.read()
    except OSError:
        print('  hunt: no hunt/work/section.html, hunt section left out')
        return ''
    h = hunt
    print(f"  hunt: {h['main']} main picks, {h['hold']} with the APR reward, {h['new']} new, {h['dropped']} dropped; "
          f"{h.get('held', 0)} positions, {len(h.get('held_above') or [])} with the bid above fair")
    return fill_positions(section)


def price(p):
    return f'{p:.3g}'  # as the hunt writes prices


def pm_pl(pl, base):
    """A P/L as Polymarket's positions list writes it: +$45.20 (1.65%), -$0.57 (0.07%)."""
    return f"{'+' if round(pl, 2) >= 0 else '-'}${abs(pl):,.2f} ({abs(pl / base * 100) if base else 0:.2f}%)"


def value_cell(r):
    """The Positions list's Value: the position at Polymarket's mid and its P/L against shares × average price, as
    Polymarket's own list shows them (REFRESH_JS redoes it after a refresh)."""
    base = r['size'] * r['avg']
    pl = r['value'] - base
    return (f'<td class="num c-val" data-k="Value" data-v="{r["value"]:.2f}"><b>{usd(r["value"])}</b>'
            f'<div class="sub {tone(pl)}">{pm_pl(pl, base)}</div></td>')


def d24_cell(r, why=False):
    """The Positions list's 24H: the price chart, the change in value net of the day's trades and the move in cents,
    any trades of the day, and a pointer to the "Why it moved" note in the row's details when there is one."""
    f, dc = r['flows'], r['move']
    move = f"{'+' if dc > 0.05 else '−' if dc < -0.05 else '±'}{abs(dc):.1f}¢"
    notes = [f"bought {f['buy_sh']:,.0f} in last 24h"] if f['buy_sh'] else []
    if f['sell_sh']:
        notes.append(f"sold {f['sell_sh']:,.0f} in last 24h")
    return (f'<td class="d24" data-k="24h" data-v="{r["d24"]:.2f}">{spark(r["series"], r["now"], r["p24"])}'
            f'<div class="d24-l"><b class="{tone(r["d24"])}">{usd(r["d24"], True)}</b><span class="mv {tone(dc)}">{move}</span></div>'
            + ''.join(f'<div class="d24-note">{n}</div>' for n in notes)
            + ('<div class="pm-why">Why it moved ▾</div>' if why else '') + '</td>')


def fill_positions(section):
    """Fill in the hunt's Positions table (hunt.py's pos_cell): each position's Value and 24h cells, a "Why it moved" row
    under a big mover, and the totals. A position this run doesn't hold keeps its dashes."""
    if 'data-pos="' not in section:
        return section
    placed = section
    rows = {r['asset']: r for r in open_rows}
    missing = set()

    def cell(m):
        r = rows.get(m.group(2))
        if not r:
            missing.add(m.group(2))
            return m.group(0)
        return value_cell(r) if m.group(1) == 'value' else d24_cell(r, bool(why_box(r)))

    def note(m):  # in the row under the position (more_row)
        r = rows.get(m.group(1))
        return why_box(r) if r else ''

    def note_row(m):  # a position without reasoning gets that row only for a note
        box = note(m)
        return (f'\n<tr class="more"><td class="n"></td><td class="more-body" colspan="{int(m.group(2)) - 1}">{box}</td></tr>'
                if box else '')

    no_bid = f'<div class="sub down">{usd(unsold_value)} finds no bid</div>' if short_rows else ''
    pm_base = sum(r['size'] * r['avg'] for r in open_rows)  # Traded as Polymarket's list counts it: shares × average
    foot = dict(traded=f'<b>{usd(pm_base)}</b>',
                value=f'<b>{usd(tot_value)}</b><div class="sub {tone(tot_value - pm_base)}">{pm_pl(tot_value - pm_base, pm_base)}</div>',
                sell=(f'<b>{usd(tot_sell)}</b><div class="sub">sell now</div>'
                      f'<div class="sub {tone(sell_gap)}">{usd(sell_gap, True)} below the mid</div>{no_bid}'),
                d24=f'<b class="{tone(tot_d24)}">{usd(tot_d24, True)}</b><div class="sub">24 hours</div>')
    section = re.sub(r'<td [^>]*data-pos="(value|d24):(\d+)"[^>]*>.*?</td>', cell, section, flags=re.S)
    section = re.sub(r'<!--pos:why:(\d+)-->', note, section)
    section = re.sub(r'<!--pos:whyrow:(\d+):(\d+)-->', note_row, section)
    section = re.sub(r'<!--pos:foot:(\w+)-->', lambda m: foot.get(m.group(1), ''), section)
    if missing:
        print(f'  positions: {len(missing)} in the hunt\'s table but not held now, left with dashes')
    absent = [r for r in open_rows if f'data-pos="value:{r["asset"]}"' not in placed]
    if absent:  # bought after the hunt's build: not on the page until it builds again
        print(f'  positions: WARNING {len(absent)} held but not in the hunt\'s table until hunt.py builds again: '
              + '; '.join(f"{r['title']} {r['outcome']}" for r in absent))
    return section


def hunt_nav():
    """The hunt's tabs and Refresh button for the top menu (hunt/hunt.py build writes them with the section)."""
    if not hunt_html:
        return [], ''
    try:
        with open(HUNT_NAV) as fh:
            n = json.load(fh)
    except (OSError, ValueError):
        print('  hunt: no hunt/work/nav.json, the menu gets one Hunt tab')
        return [('Hunt', 'hunt', None)], ''
    return [tuple(t) for t in n['tabs']], n['button']


def top_menu():
    """The menu at the top of the page: a tab per main section, the hunt's main parts among them, in page order (no
    Weather or Closed tabs since 17 Nov, at Mads's request). It sticks to the top of the window while the page scrolls,
    and NAV_JS lights the tab of the section being read."""
    tabs, button = hunt_nav()
    groups = [[('Summary', 'summary', None)] + ([('Profit/Loss', 'pnl', None)] if pnl_html else []) +
              [('Positions', 'hunt-positions', hunt.get('held')) if positions_in_hunt else ('Positions', 'positions', len(open_rows))],
              tabs]
    # a tab is a section of this page (#id) or a page of its own ('/pairs/')
    tab = lambda label, to, n: (f'<a href="{to if to.startswith("/") else "#" + to}">{html.escape(label)}'
                                f'{f"<span>{n}</span>" if n is not None else ""}</a>')
    sep = '<span class="sep" aria-hidden="true"></span>'
    return (f'<nav class="topnav" aria-label="Sections"><div class="tabs">'
            f'{sep.join("".join(tab(*t) for t in g) for g in groups if g)}</div>{button}</nav>')


def recent_trades():
    """Fills from the last TRADE_DAYS days, grouped by market, side and price so a limit order's fills read as one line."""
    groups = {}
    for a in activity_all:
        if a['type'] != 'TRADE' or a['timestamp'] < NOW - TRADE_DAYS * 86400:
            continue
        g = groups.setdefault((a['token_id'], a['side'], round(a['price'], 4)), dict(a, shares=0.0, cash=0.0, fills=0, t0=a['timestamp'], t1=a['timestamp']))
        g['shares'] += a['size']; g['cash'] += a['usdc_size']; g['fills'] += 1
        g['t0'] = min(g['t0'], a['timestamp']); g['t1'] = max(g['t1'], a['timestamp'])
    now_by_asset = {r['asset']: r['now'] for r in rows}
    out = []
    for g in sorted(groups.values(), key=lambda g: -g['t1']):
        now = now_by_asset.get(g['token_id'])
        if now is None:
            now = price_24h_ago(g['token_id'])[1]
        g['now'] = now
        if now is not None:
            sgn = 1 if g['side'] == 'BUY' else -1
            g['move'] = (now - g['price']) * 100
            g['since'] = sgn * (now - g['price']) * g['shares']  # buys: gain since the fill; sells: gain vs still holding
        out.append(g)
    return out


def print_trades(trades):
    """`trade:` lines for the routine's summary; the page no longer lists trades."""
    when = lambda t: f"{datetime.datetime.fromtimestamp(t):%a %d %b %H:%M}"
    for g in trades:
        verb = 'Bought' if g['side'] == 'BUY' else 'Sold'
        fills = f"{g['fills']} fills" if g['fills'] > 1 else '1 fill'
        print(f"  trade: {when(g['t1'])} {verb} {g['shares']:,.2f} {g['outcome']} {short(g['title'])} at {cents(g['price'])}"
              f" ({fills}), now {cents(g['now']) if g['now'] is not None else '?'}"
              + (' (pair leg: on the pairs page)' if g['token_id'] in PAIRED else ''))


def pnl_section():
    """Polymarket's Profit/Loss chart with its swings labelled (pnl.py); the brief still builds without it."""
    try:
        return pnl.section(get, pages, WALLET, NOW, exclude=PAIRED)
    except Exception as e:
        print(f'  pnl: chart left out ({type(e).__name__}: {e})')
        return ''


pnl_html = pnl_section()
print_trades(recent_trades())
weather_html = weather_section()
hunt_html = hunt_section()
# Since 28 Nov 2026 (Mads's request) the hunt's Positions table, with this page's Value, 24h and "Why it moved" in it,
# is the page's only positions table; this page's own table shows only when the hunt didn't build that one today.
positions_in_hunt = 'id="hunt-positions"' in hunt_html
menu_html = top_menu()

lower = []
if closed:
    lower.append(f'<section id="closed"><h2>Closed in the last 24h</h2><ul>{"".join(closed_item(r) for r in closed)}</ul></section>')

value_sub = f"{len(open_rows)} open positions"
sell_sub = f'<span class="s"><span class="{tone(sell_gap)}">{usd(sell_gap, True)}</span> below the mid</span>'
if short_rows:
    sell_sub += f'<span class="s"><span class="down">{usd(unsold_value)}</span> finds no bid</span>'
if no_book:
    sell_sub += f'<span class="s">{no_book} without an order book</span>'
if redeem_value > 0.005:
    value_sub += f" · +{usd(redeem_value)} to redeem"

# Hover readout for the 24h charts (and Recent moves' charts): time (Copenhagen), price and change since the chart's start at the nearest point.
HOVER_JS = r"""<div id="spark-tip" hidden></div>
<script>
(() => {
  const tip = document.getElementById('spark-tip');
  const when = new Intl.DateTimeFormat('en-GB', { weekday: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Copenhagen' });
  const c = p => (p * 100).toFixed(2).replace(/\.?0+$/, '') + '¢';
  const bind = svg => {
    const ts = svg.dataset.t.split(' ').map(Number), ps = svg.dataset.p.split(' ').map(Number);
    const xy = svg.querySelector('polyline').getAttribute('points').split(' ').map(s => s.split(',').map(Number));
    const W = svg.viewBox.baseVal.width, line = svg.querySelector('.hover line'), dot = svg.querySelector('.hover circle');
    const show = e => {
      const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * W;
      let i = 0;
      for (let j = 1; j < xy.length; j++) if (Math.abs(xy[j][0] - x) < Math.abs(xy[i][0] - x)) i = j;
      const [px, py] = xy[i], d = (ps[i] - ps[0]) * 100;
      line.setAttribute('x1', px); line.setAttribute('x2', px);
      dot.setAttribute('cx', px); dot.setAttribute('cy', py);
      svg.classList.add('on');
      const sign = Math.abs(d) < 0.05 ? '±' : d > 0 ? '+' : '−';
      tip.innerHTML = `<span class="t">${when.format(ts[i] * 1000)}</span>${c(ps[i])} <span class="${d > 0.05 ? 'up' : d < -0.05 ? 'down' : 'flat'}">${sign}${Math.abs(d).toFixed(1)}¢</span>`;
      tip.style.left = (r.left + px / W * r.width) + 'px';
      tip.style.top = r.top + 'px';
      tip.hidden = false;
    };
    svg.addEventListener('pointermove', show);
    svg.addEventListener('pointerdown', show);
    svg.addEventListener('pointerleave', () => { svg.classList.remove('on'); tip.hidden = true; });
  };
  document.querySelectorAll('svg.spark[data-t]').forEach(bind);
  window.sparkHover = bind;  // the Recent moves card (hunt.py's REFRESH_JS) binds the charts it draws after a refresh
  addEventListener('scroll', () => { tip.hidden = true; document.querySelectorAll('svg.spark.on').forEach(s => s.classList.remove('on')); }, { passive: true });
})();
</script>"""


# The top menu's tabs: light the one of the section being read. A clicked tab stays lit until the reader scrolls themselves.
NAV_JS = r"""<script>
(() => {
  const bar = document.querySelector('.topnav'), nav = bar && bar.querySelector('.tabs');
  if (!nav) return;
  let links = [], targets = [], pinned = null, queued = false;  // pinned: the tab just clicked, lit until the reader scrolls
  const scan = () => {
    links = [...nav.querySelectorAll('a[href^="#"]')];  // a tab to another page (All pairs) is never lit
    targets = links.map(a => document.getElementById(a.hash.slice(1)));
  };
  scan();
  const light = i => {  // i < 0: no tab
    links.forEach((a, j) => j === i ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current'));
    if (i < 0) return;
    const a = links[i], l = a.offsetLeft, r = l + a.offsetWidth;  // keep the lit tab in view when the tabs scroll sideways
    if (l < nav.scrollLeft || r > nav.scrollLeft + nav.clientWidth) nav.scrollLeft = l - 8;
  };
  const update = () => {
    queued = false;
    if (pinned && pinned.isConnected) return light(links.indexOf(pinned));
    const line = bar.getBoundingClientRect().bottom + 32;
    let i = 0;
    targets.forEach((t, j) => { if (t && t.getBoundingClientRect().top <= line) i = j; });
    if (innerHeight + scrollY >= document.documentElement.scrollHeight - 2)  // at the bottom: short last sections never reach the line
      targets.forEach((t, j) => { if (t && t.getBoundingClientRect().top < innerHeight - 48) i = Math.max(i, j); });
    // past the end of that tab's part (into a part with no tab: Slower, Dropped, the weather), light the tab of the part
    // around it (Hunt), or none
    const past = t => t.getBoundingClientRect().bottom <= line, last = targets[i];
    if (last && past(last)) i = targets.findIndex(t => t && t !== last && t.contains(last) && !past(t));
    if (bar.getBoundingClientRect().top > 1) i = 0;  // the menu hasn't stuck yet: still at the top
    light(i);
  };
  nav.addEventListener('click', e => { const a = e.target.closest('a'); if (a) { pinned = a; light(links.indexOf(a)); } });
  ['wheel', 'touchstart', 'keydown'].forEach(ev => addEventListener(ev, () => { pinned = null; }, { passive: true }));
  addEventListener('scroll', () => { if (!queued) { queued = true; requestAnimationFrame(update); } }, { passive: true });
  // the hunt's Refresh adds a Recent moves tab while its card shows, and the card's × takes it away
  new MutationObserver(() => { scan(); update(); }).observe(nav, { childList: true });
  pinned = links.find(a => a.hash === location.hash) || null;
  update();
  // A link straight to a section (/#hunt-main, the old /hunt/ address) lands short: the browser scrolls to it before the
  // P/L card draws its chart and notes, which push everything below down. Jump again once the page has settled
  // (loaded, fonts in, two frames for the card's ResizeObserver), unless the reader has started scrolling.
  const root = document.documentElement, smooth = () => root.classList.add('smooth');
  const target = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1)));
  if (!target) return smooth();
  let moved = false;
  ['wheel', 'touchstart', 'keydown', 'pointerdown'].forEach(ev => addEventListener(ev, () => { moved = true; }, { once: true, passive: true }));
  const loaded = document.readyState === 'complete' ? null : new Promise(r => addEventListener('load', r, { once: true }));
  Promise.all([loaded, document.fonts && document.fonts.ready])
    .then(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))))
    .then(() => { if (!moved) target.scrollIntoView(); smooth(); });
})();
</script>"""


# This page's own positions table: only when the hunt's Positions table isn't on the page (positions_in_hunt)
own_table = f'''<div class="table-box" id="positions">
    <table>
      <thead><tr><th>Market</th><th>Avg → Now</th><th title="Selling the whole position now: the bids from the best one down to {SELL_DEPTH * 100:.0f}¢ below it take what they can, at the average price shown, which gives up the amount beside it against the mid. Shares beyond those bids find no buyer near the price; their value at the mid is under them.">Sell now</th><th style="text-align:left">24h chart</th><th class="d24h">Last 24h</th></tr></thead>
      <tbody>{''.join(trs)}</tbody>
      <tfoot><tr>
        <td class="mkt">Total, {len(open_rows)} open positions</td>
        <td class="num">{usd(tot_value)}<div class="sub {tone(tot_pnl)}">{usd(tot_pnl, True)}</div></td>
        <td class="num">{usd(tot_sell)}<div class="sub {tone(sell_gap)}">{usd(sell_gap, True)} below the mid</div>{f'<div class="sub down">{usd(unsold_value)} finds no bid</div>' if short_rows else ''}</td><td></td>
        <td class="d24"><div class="d24-top"><b class="{tone(tot_d24)}">{usd(tot_d24, True)}</b></div><div class="sub">open positions only</div></td>
      </tr></tfoot>
    </table>
  </div>'''

page = f'''<title>Nothing Ever Happens Book</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700&family=IBM+Plex+Mono:wght@400;500;600&family=Inter:wght@400;500;600&family=Schibsted+Grotesk:wght@400;500;600&display=swap">
<style>
:root {{
  --ground: #F3F5F9;
  --surface: #FFFFFF;
  --surface-2: #EEF1F7;
  --ink: #141A26;
  --muted: #5D6679;
  --faint: #8A93A6;
  --rule: #DCE1EA;
  --accent: #2F4BCF;
  --up: #177A47;
  --down: #BD3434;
  --warn-bg: #FFF1D6;
  --warn-ink: #8A5300;
  --rail: #E3E7EF;
  --display: "Bricolage Grotesque", "Schibsted Grotesk", system-ui, sans-serif;
  --body: "Schibsted Grotesk", system-ui, -apple-system, "Segoe UI", sans-serif;
  --mono: "IBM Plex Mono", ui-monospace, "SF Mono", Menlo, monospace;
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    --ground: #0D111A; --surface: #141A25; --surface-2: #1A2130; --ink: #E7EAF1; --muted: #9AA3B5;
    --faint: #6E7789; --rule: #262E3D; --accent: #8CA0FF; --up: #4FC98C; --down: #F27A7A;
    --warn-bg: #3A2A0B; --warn-ink: #F5C165; --rail: #232B3A;
  }}
}}
:root[data-theme="dark"] {{
  --ground: #0D111A; --surface: #141A25; --surface-2: #1A2130; --ink: #E7EAF1; --muted: #9AA3B5;
  --faint: #6E7789; --rule: #262E3D; --accent: #8CA0FF; --up: #4FC98C; --down: #F27A7A;
  --warn-bg: #3A2A0B; --warn-ink: #F5C165; --rail: #232B3A;
}}
* {{ box-sizing: border-box; }}
body {{ background: var(--ground); color: var(--ink); font-family: var(--body); font-size: 15px; line-height: 1.5; }}
.wrap {{ max-width: 1360px; margin: 0 auto; padding: 40px 28px 64px; display: grid; grid-template-columns: minmax(0, 1fr); gap: 32px; }}
/* tabs and in-page links scroll smoothly; NAV_JS turns it on once a link straight to a section has landed */
@media (prefers-reduced-motion: no-preference) {{ html.smooth {{ scroll-behavior: smooth; }} }}
a {{ color: inherit; text-decoration: none; }}
a:hover {{ color: var(--accent); }}
a:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 2px; }}
.up {{ color: var(--up); }} .down {{ color: var(--down); }} .flat {{ color: var(--muted); }}

header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: end; gap: 12px 32px; }}
h1 {{ font-family: var(--display); font-weight: 700; font-size: clamp(30px, 4vw, 42px); line-height: 1.05; letter-spacing: -.02em; margin: 0; text-wrap: balance; }}
.stamp {{ font-family: var(--mono); font-size: 12.5px; color: var(--muted); text-align: right; line-height: 1.6; }}

.topnav {{ position: sticky; top: 0; z-index: 10; display: flex; align-items: stretch; gap: 10px; margin: 0 -28px; padding: 0 16px; min-width: 0;
           background: var(--ground); box-shadow: inset 0 -1px var(--rule); }}
.topnav .tabs {{ flex: 1; min-width: 0; display: flex; gap: 2px; overflow-x: auto; scrollbar-width: none; }}
.topnav .tabs::-webkit-scrollbar {{ display: none; }}
.topnav .tabs a {{ flex: none; display: flex; align-items: center; gap: 7px; padding: 12px 10px 10px;
                   font-size: 13.5px; font-weight: 600; color: var(--muted); white-space: nowrap; border-bottom: 2px solid transparent; }}
.topnav .tabs a:hover {{ color: var(--ink); }}
.topnav .tabs a[aria-current] {{ color: var(--ink); border-bottom-color: var(--accent); }}
.topnav .tabs a span {{ font-family: var(--mono); font-size: 11.5px; font-weight: 500; padding: 0 6px; border-radius: 999px;
                        background: var(--surface-2); color: var(--muted); }}
.topnav .tabs a[aria-current] span {{ background: color-mix(in srgb, var(--accent) 18%, transparent); color: var(--accent); }}
.topnav .sep {{ flex: none; width: 1px; margin: 12px 8px; background: var(--rule); }}
#summary, #pnl, #positions, #weather, #closed {{ scroll-margin-top: 64px; }}
/* the page's Refresh button (hunt/hunt.py's REFRESH_JS runs it, and pnl.py's JS redraws the P/L card on it), styled here so it is ready at first paint */
#hunt-refresh {{ flex: none; align-self: center; display: inline-flex; align-items: center; gap: 6px; padding: 5px 12px;
                 font: 600 13px var(--body); color: var(--accent); background: var(--surface); cursor: pointer;
                 border: 1px solid color-mix(in srgb, var(--accent) 40%, transparent); border-radius: 999px; }}
#hunt-refresh:hover {{ background: color-mix(in srgb, var(--accent) 10%, var(--surface)); }}
#hunt-refresh:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
#hunt-refresh:disabled {{ cursor: progress; opacity: .7; }}
#hunt-refresh .when {{ font-family: var(--mono); font-weight: 500; font-size: 12px; color: var(--muted); }}
#hunt-refresh .when:empty {{ display: none; }}
#hunt-refresh.busy span[aria-hidden] {{ animation: hunt-spin 1s linear infinite; }}
#hunt-refresh.err {{ color: var(--down); border-color: color-mix(in srgb, var(--down) 50%, transparent); }}
@media (prefers-reduced-motion: reduce) {{ #hunt-refresh.busy span[aria-hidden] {{ animation: none; }} }}

.summary {{ display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); border-top: 2px solid var(--ink); border-bottom: 1px solid var(--rule); }}
.stat {{ padding: 16px 20px 18px 0; display: grid; gap: 4px; align-content: start; }}
.stat + .stat {{ padding-left: 20px; border-left: 1px solid var(--rule); }}
.stat .k {{ font-size: 12px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); font-weight: 600; }}
.stat .v {{ font-family: var(--mono); font-size: 24px; font-weight: 500; letter-spacing: -.02em; font-variant-numeric: tabular-nums; }}
.stat .s {{ font-family: var(--mono); font-size: 12.5px; color: var(--muted); }}
.stat.hot {{ background: var(--surface-2); padding-left: 20px; }}

.table-box {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; min-width: 760px; }}
th {{ text-align: right; font-size: 12px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); font-weight: 600; padding: 14px 16px 10px; border-bottom: 1px solid var(--rule); white-space: nowrap; }}
th:first-child {{ text-align: left; padding-left: 20px; }}
th.d24h {{ text-align: left; color: var(--accent); }}
td {{ padding: 14px 16px; border-bottom: 1px solid var(--rule); vertical-align: top; }}
tr:last-child td {{ border-bottom: 0; }}
tbody tr:hover td {{ background: var(--surface-2); }}
td.mkt {{ padding-left: 20px; max-width: 340px; }}
td.mkt a {{ font-weight: 500; line-height: 1.35; display: block; }}
.meta {{ display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; margin-top: 6px; font-size: 12.5px; color: var(--muted); }}
.side {{ font-family: var(--mono); font-size: 11.5px; font-weight: 600; padding: 1px 7px; border-radius: 4px; border: 1px solid var(--rule); color: var(--ink); background: var(--surface-2); }}
.chip-warn {{ background: var(--warn-bg); color: var(--warn-ink); padding: 1px 7px; border-radius: 4px; font-weight: 600; }}
td.num {{ text-align: right; font-family: var(--mono); font-size: 14px; font-variant-numeric: tabular-nums; white-space: nowrap; color: var(--muted); }}
td.num b {{ color: var(--ink); font-weight: 500; }}
.arrow {{ color: var(--faint); margin: 0 5px; }}
.sub {{ font-family: var(--mono); font-size: 12.5px; margin-top: 3px; color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; }}
td.d24 {{ background: color-mix(in srgb, var(--accent) 4%, transparent); min-width: 210px; }}
.d24-top {{ display: flex; align-items: center; gap: 12px; font-family: var(--mono); font-size: 14px; font-variant-numeric: tabular-nums; }}
.d24-top b {{ font-weight: 600; min-width: 72px; }}
.rail {{ position: relative; width: 72px; height: 8px; background: var(--rail); border-radius: 2px; flex: none; }}
.rail::after {{ content: ""; position: absolute; left: 50%; top: -3px; bottom: -3px; width: 1px; background: var(--faint); }}
.fill {{ position: absolute; top: 0; bottom: 0; border-radius: 1px; }}
.fill.up {{ background: var(--up); }} .fill.down {{ background: var(--down); }}
td.chart {{ width: 140px; }}
.spark {{ display: block; overflow: visible; }}
.spark polyline {{ fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linejoin: round; stroke-linecap: round; }}
.spark circle {{ fill: currentColor; }}
.spark .base {{ stroke: var(--faint); stroke-width: 1; stroke-dasharray: 2 3; }}
.spark.flat {{ color: var(--faint); }}
.spark {{ cursor: crosshair; touch-action: pan-y; }}
.spark .hover {{ visibility: hidden; }}
.spark.on .hover {{ visibility: visible; }}
.spark .hover line {{ stroke: var(--muted); stroke-width: 1; }}
.spark .hover circle {{ fill: var(--surface); stroke: currentColor; stroke-width: 1.6; }}
#spark-tip {{ position: fixed; z-index: 10; pointer-events: none; transform: translate(-50%, calc(-100% - 10px)); background: var(--surface); color: var(--ink); border: 1px solid var(--rule); border-radius: 6px; padding: 4px 8px; font: 12px/1.4 var(--mono); font-variant-numeric: tabular-nums; white-space: nowrap; box-shadow: 0 2px 8px rgb(0 0 0 / .12); }}
#spark-tip .t {{ color: var(--muted); margin-right: 6px; }}
tr.why td {{ padding: 0 16px 16px 20px; }}
tr:has(+ tr.why) td {{ border-bottom: 0; }}
tbody tr.why:hover td {{ background: transparent; }}
.why-box {{ border-left: 3px solid var(--accent); background: var(--surface-2); border-radius: 0 6px 6px 0; padding: 10px 14px; display: grid; gap: 4px; max-width: 90ch; }}
.why-k {{ font-size: 11.5px; letter-spacing: .06em; text-transform: uppercase; color: var(--accent); font-weight: 600; }}
.why-box p {{ margin: 0; font-size: 14px; }}
.why-src {{ font-size: 12.5px; color: var(--muted); }}
.why-src a {{ text-decoration: underline; text-underline-offset: 2px; }}
.note {{ display: inline-block; margin-top: 6px; font-size: 12px; color: var(--accent); font-weight: 500; }}
tfoot td {{ border-top: 2px solid var(--ink); border-bottom: 0; font-weight: 600; background: var(--surface-2); }}
tfoot td.num {{ color: var(--ink); }}

.weather {{ display: grid; gap: 10px; }}
.weather h2 {{ margin: 0; }}
.weather h3 {{ font-size: 15px; font-weight: 600; margin: 8px 0 0; }}
.wx-today {{ margin: 0; font-size: 14.5px; }}
.wx-note {{ margin: 0; color: var(--muted); font-size: 13px; max-width: 90ch; }}
table.wx {{ min-width: 640px; }}
table.wx td {{ padding: 10px 14px; vertical-align: middle; }}
td.cc {{ background: color-mix(in srgb, var(--faint) calc(var(--c) * 0.35%), transparent); }}
td.faint {{ color: var(--faint); }}
.verdict {{ font-weight: 600; font-size: 13.5px; white-space: nowrap; }}
a.fair {{ font-family: var(--mono); font-size: 11.5px; padding: 1px 7px; border-radius: 4px; border: 1px dashed var(--rule); }}
a.fair.up {{ color: var(--up); }} a.fair.down {{ color: var(--down); border-color: color-mix(in srgb, var(--down) 45%, transparent); }}
.page-foot {{ border-top: 1px solid var(--rule); padding-top: 16px; font-size: 13.5px; color: var(--muted); }}
.page-foot a {{ color: var(--accent); font-weight: 600; }}
.lower {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 32px; }}
h2 {{ font-family: var(--display); font-size: 19px; font-weight: 600; letter-spacing: -.01em; margin: 0 0 10px; }}
ul {{ list-style: none; margin: 0; padding: 0; display: grid; gap: 12px; }}
li {{ display: grid; gap: 3px; padding-top: 12px; border-top: 1px solid var(--rule); }}
.li-title {{ font-weight: 500; }}
.li-body {{ color: var(--muted); font-size: 14px; max-width: 62ch; }}
.li-body b {{ font-family: var(--mono); font-weight: 600; }}
code {{ font-family: var(--mono); font-size: 12.5px; }}

@media (min-width: 821px) and (max-width: 1180px) {{  /* six stats don't fit one row here: two rows of three */
  #summary {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
  #summary .stat:nth-child(4) {{ padding-left: 0; border-left: 0; }}
  #summary .stat:nth-child(n+4) {{ border-top: 1px solid var(--rule); }}
  #summary .stat.hot:nth-child(4) {{ padding-left: 20px; }}
}}
@media (max-width: 820px) {{
  .summary {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .stat, .stat + .stat {{ padding: 14px 14px 14px 0; border-left: 0; border-bottom: 1px solid var(--rule); }}
  .stat.hot {{ padding-left: 14px; grid-column: 1 / -1; order: -1; }}
  .stamp {{ text-align: left; }}
}}
@media (max-width: 720px) {{
  .topnav {{ padding: 0 4px; gap: 4px; }}
  #hunt-refresh {{ padding: 5px 10px; margin-right: 8px; }}
  #hunt-refresh .lbl {{ display: none; }}
}}
@media print {{
  .topnav {{ display: none; }}
}}
</style>

<div class="wrap">
  <header>
    <div>
      <h1>Nothing Ever Happens Book</h1>
      <!--BRIEF-->
    </div>
    <div class="stamp">{fmt_date(SNAP)}, {SNAP:%H:%M}</div>
  </header>

  {menu_html}

  <section class="summary" id="summary" aria-label="Portfolio summary">
    <div class="stat"><span class="k">Value</span><span class="v">{usd(tot_value)}</span><span class="s">{value_sub}</span></div>
    <div class="stat" title="What selling every open position now would bring: each sells into the bids from the best one down to {SELL_DEPTH * 100:.0f}¢ below it, and that gives up the amount under it against the mid. Shares beyond those bids find no buyer near the price; the red line is their value at the mid, which a sale now would not get."><span class="k">Sell now</span><span class="v">{usd(tot_sell)}</span>{sell_sub}</div>
    <div class="stat"><span class="k">Traded</span><span class="v">{usd(tot_cost)}</span><span class="s">cost basis</span></div>
    <div class="stat"><span class="k">Unrealized P&amp;L</span><span class="v {tone(tot_pnl)}">{usd(tot_pnl, True)}</span><span class="s">{tot_pnl/tot_cost*100:+.2f}% on cost</span></div>
    <div class="stat"><span class="k">To win</span><span class="v">{usd(tot_win)}</span><span class="s">if every position pays $1</span></div>
    <div class="stat hot"><span class="k">24h change</span><span class="v {tone(d24_all)}">{usd(d24_all, True)}</span><span class="s">open {usd(tot_d24, True)} · closed {usd(closed_d24, True)}</span></div>
  </section>

  {pnl_html}

  {'' if positions_in_hunt else own_table}

  {hunt_html}

  {weather_html}

  {f'<div class="lower">{"".join(lower)}</div>' if lower else ''}
  <!--LOG-->
</div>
{HOVER_JS}
{NAV_JS}
'''

with open(OUT, 'w') as fh:
    fh.write(page)

# "The Morning Report" button, Vercel site only (the artifact sandbox may block YouTube frames).
# Plays the first seconds of the licensed YouTube upload in YouTube's own player; nothing is hosted here.
BRIEF_VIDEO, BRIEF_END = 'J0CASZfnVS8', 20
BRIEF = f"""<div class="brief">
        <button type="button" id="brief-play">▶ The Morning Report</button>
        <div id="brief-player" hidden><div class="brief-frame"></div><button type="button" id="brief-close" aria-label="Close player">×</button></div>
      </div>
      <style>
      .brief {{ margin-top: 12px; display: grid; gap: 10px; justify-items: start; }}
      #brief-play {{ font: 600 13px var(--body); color: var(--accent); background: color-mix(in srgb, var(--accent) 10%, transparent); border: 1px solid color-mix(in srgb, var(--accent) 30%, transparent); border-radius: 999px; padding: 5px 14px; cursor: pointer; }}
      #brief-play:hover {{ background: color-mix(in srgb, var(--accent) 18%, transparent); }}
      #brief-player {{ position: relative; }}
      #brief-player iframe {{ display: block; width: 356px; max-width: calc(100vw - 32px); aspect-ratio: 356 / 200; border: 0; border-radius: 8px; }}
      #brief-close {{ position: absolute; top: -10px; right: -10px; width: 24px; height: 24px; border-radius: 50%; border: 1px solid var(--rule); background: var(--surface); color: var(--ink); cursor: pointer; line-height: 1; }}
      </style>
      <script>
      (() => {{
        const box = document.getElementById('brief-player'), frame = box.querySelector('.brief-frame');
        document.getElementById('brief-play').addEventListener('click', () => {{
          frame.innerHTML = '<iframe src="https://www.youtube-nocookie.com/embed/{BRIEF_VIDEO}?autoplay=1&start=0&end={BRIEF_END}&rel=0&playsinline=1" title="The Morning Report" allow="autoplay; encrypted-media"></iframe>';
          box.hidden = false;
        }});
        document.getElementById('brief-close').addEventListener('click', () => {{ frame.innerHTML = ''; box.hidden = true; }});
      }})();
      </script>"""

# Link to the routine's run log (site/log/, written by runlog.py) at the foot of the page; Vercel site only.
LOG_LINK = ('<footer class="page-foot"><a href="log/">Run log →</a> '
            'How each morning\'s run went: every stage, research subagent and plan usage.</footer>')

# Standalone copy for the Vercel site; the artifact adds this document skeleton itself.
os.makedirs(os.path.join(HERE, 'site'), exist_ok=True)
with open(os.path.join(HERE, 'site', 'index.html'), 'w') as fh:
    fh.write('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
             '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
             '<meta name="robots" content="noindex">\n'
             f'<link rel="icon" type="image/svg+xml" href="{FAVICON}">\n'
             '<style>body { margin: 0; }</style>\n'
             f"{page.replace('<!--BRIEF-->', BRIEF).replace('<!--LOG-->', LOG_LINK)}\n</html>\n")

print(f"wrote {OUT}")
print(f"snapshot {SNAP:%Y-%m-%d %H:%M}  value {usd(tot_value)}  pnl {usd(tot_pnl, True)}  24h {usd(d24_all, True)} "
      f"(open {usd(tot_d24, True)}, closed {usd(closed_d24, True)})")
print(f"sell now {usd(tot_sell)} ({usd(sell_gap, True)} against the mid on the shares the bids take); {len(short_rows)} positions "
      f"have shares no bid within {SELL_DEPTH * 100:.0f}¢ of the best takes, {usd(unsold_value)} at the mid"
      + (f"; {no_book} without an order book" if no_book else ''))
for r in resolved:
    verdict = f"won, redeem for {usd(r['value'])}" if r['now'] >= 0.5 else f"lost, cost {usd(r['traded'])}"
    print(f"  resolved: {r['title']} {r['outcome']} ({verdict}, 24h {usd(r['d24'], True)})")
for r in movers:
    print(f"  mover: {short(r['title'])} {r['outcome']} {usd(r['d24'], True)}")
for r in open_rows + closed:
    if r['sig']:
        state = 'ok' if research.get(r['asset'], {}).get('as_of', '') >= f"{WIN:%Y-%m-%d}" else 'MISSING'
        print(f"  research {state}: {r['asset']}  {r['title']} {r['outcome']} {r['move']:+.1f}¢ {usd(r['d24'], True)}")
for r in open_rows:
    print(f"  {r['title'][:50]:50} {r['outcome']:3} {cents(r['p24'] if r['p24'] is not None else r['now']):>7} -> {cents(r['now']):>7}  24h {usd(r['d24'], True):>9}  value {usd(r['value']):>9}")
