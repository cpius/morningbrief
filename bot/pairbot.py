#!/usr/bin/env python3
"""Pair bot, paper trading: every 5 minutes (GitHub Actions, .github/workflows/pairbot.yml, started by
Vercel's cron through /api/kick) it reads the pairs the
nightly scan identified (the live /pairs/ page), prices them on both order books and logs the pair trades it would
make. It places no orders and holds no trading key.

    python3 bot/pairbot.py --data <dir>     # one check; the log lives in <dir> (the bot-log branch in Actions)

The rules, agreed with Mads on 5 Dec 2026:
- Buys only, never sells. A pair bought is held to resolution, whatever happens to the legs.
- Only pairs the nightly identifier lists on /pairs/, only those the routine checked itself and didn't reject, and only
  the way round their rules allow: same rules either way, Kalshi YES wider with Polymarket NO, Kalshi YES narrower
  (Polymarket YES wider) with Kalshi NO + Polymarket YES, and (since 5 Dec 2026, for related markets) one YES always
  true with YES + YES, the two YES never both true with NO + NO.
- One buy per pair, ever: no top-ups, and nothing in a market you already hold on either venue. A pair is keyed by
  its Kalshi ticker and Polymarket market (the page's `key`): a Kalshi market can pair with its twin and with related
  Polymarket markets, but the bot buys at most one pair on any one Kalshi market and any one Polymarket market, ever.
  When several qualify at once, the best yearly rate goes first.
- Every pair bought must make at least MIN_TOT to resolution after both fees and MIN_ANN a year (to the later end plus
  SETTLE_DAYS, over at least MIN_DAYS), at the price of the last pair bought, not the average.
- Prices from both full order books, passing over levels of fewer than five shares or contracts. Kalshi's fee is
  7% x p x (1 - p) a contract (rounded up per fill to 1/100 of a cent), Polymarket's the market's own rate x p x (1 - p).
  A Polymarket order needs the market's orderMinSize in shares and at least $1.
- Only free cash, no top-ups: Polymarket's pUSD in the wallet and Kalshi's cash balance, less what open paper pairs
  tie up. No cap per pair beyond that. Out of cash on either venue: no trade.
- New pairs need Mads's approval (bot/approved.json, "tickers": pair keys; a Kalshi ticker alone is the pair with
  its twin, "<ticker>|<Polymarket id>" one with a related market). While paper trading, a pair that qualifies without
  it is logged as bought "awaiting approval", as if he had said yes.
- The thinner leg goes first (the venue with less depth at the prices used); the paper log fills both at one snapshot.
- Halts, cleared by hand (delete "halt" from state.json on the bot-log branch): FAIL_HALT checks in a row that can't
  get prices or cash, or the nightly review changing an open paper pair's rules relation, check or rejection.
- No new pair whose earlier end is less than NEAR_DAYS away.

Files in --data: state.json (paper pairs, halt, counters), log.jsonl (every event), LOG.md (the readable log).
"""
import argparse, datetime, json, math, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'hunt'))
import kalshi  # noqa: E402

PAIRS_URL = 'https://morningbrief.dorup.dk/pairs/'
GAMMA, CLOB, DATA = 'https://gamma-api.polymarket.com', 'https://clob.polymarket.com', 'https://data-api.polymarket.com'
WALLET = '0x9d4a9ff98bdce01ff8081362f676749db0c85887'  # mdorup's Polymarket proxy wallet
PUSD = '0xc011a7e12a19f7b1f670d46f03b03f3342e82dfb'   # Polymarket's collateral token on Polygon, 6 decimals
RPCS = ('https://polygon.drpc.org', 'https://polygon-bor-rpc.publicnode.com', 'https://1rpc.io/matic')
APPROVED = os.path.join(HERE, 'approved.json')
TZ = ZoneInfo('Europe/Copenhagen')
UA = kalshi.UA

MIN_TOT = 0.02       # each pair bought makes at least this to resolution after both fees ...
MIN_ANN = 0.30       # ... and at least this much a year
MIN_DAYS = 14        # annualize over at least this many days, as the pairs page does
SETTLE_DAYS = 3      # days added to the later end for settlement (UMA votes, Kalshi's next-morning close)
NEAR_DAYS = 2        # no new pair whose earlier end is closer than this
MIN_LOT = 5          # book levels of fewer than five shares or contracts are passed over
POLY_MIN_USD = 1.0   # Polymarket's smallest order in dollars; its share minimum is each market's orderMinSize
FAIL_HALT = 3        # this many checks in a row without prices or cash halt the bot
HEARTBEAT = 3600     # with nothing new, the log's "last check" line is saved at most this often (seconds)


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def http(url, data=None, tries=4, timeout=30):
    """GET (or POST `data` as JSON) and parse the JSON answer, retrying like kalshi.get()."""
    body = json.dumps(data).encode() if data is not None else None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=body, headers={**UA, 'Content-Type': 'application/json'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (400, 404) or i == tries - 1:
                raise
            time.sleep(kalshi.backoff(e, i))
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1 + i)


# ---------------------------------------------------------------- what the bot reads

def pairs_page():
    """The JSON block of the live /pairs/ page: the nightly identifier's pairs and the build's settings."""
    req = urllib.request.Request(f'{PAIRS_URL}?t={int(time.time())}', headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        html = r.read().decode()
    m = re.search(r'<script type="application/json" id="pairs-data">(.*?)</script>', html, re.S)
    if not m:
        raise ValueError('the pairs page has no pairs-data block')
    return json.loads(m.group(1))


def poly_cash():
    """Free cash on Polymarket: the wallet's pUSD, read on chain. None if no node answers."""
    call = {'to': PUSD, 'data': '0x70a08231' + WALLET[2:].rjust(64, '0')}  # balanceOf(wallet)
    for rpc in RPCS:
        try:
            r = http(rpc, {'jsonrpc': '2.0', 'id': 1, 'method': 'eth_call', 'params': [call, 'latest']}, tries=2)
            if r.get('result'):
                return int(r['result'], 16) / 1e6
        except Exception:
            continue
    return None


def kalshi_cash(creds):
    """Free cash on Kalshi (the account's cash balance), or None without a key or an answer."""
    if not creds:
        return None
    try:
        return float(kalshi.private_get('/portfolio/balance', creds)['balance_dollars'])
    except Exception:
        return None


def held(creds):
    """What you hold: (Polymarket token ids, both sides of every market held; Kalshi tickers, or None without a key)."""
    toks, url, cursor = set(), f'{DATA}/v2/positions?user={WALLET}&limit=500&sizeThreshold=0.01', None
    while True:
        d = http(url + (f'&cursor={urllib.parse.quote(cursor)}' if cursor else ''))
        for p in d.get('data') or []:
            toks |= {p.get('token_id'), p.get('opposite_token_id')} - {None}
        cursor = (d.get('pagination') or {}).get('next_cursor')
        if not cursor:
            break
    return toks, (set(kalshi.portfolio(creds)) if creds else None)


def poly_books(tokens):
    """{token: book} from the CLOB, 100 tokens a call."""
    out = {}
    for i in range(0, len(tokens), 100):
        for b in http(f'{CLOB}/books', [{'token_id': t} for t in tokens[i:i + 100]]):
            out[b['asset_id']] = b
    return out


def kalshi_asks(book, side):
    """The asks for one side of a Kalshi book, cheapest first, levels under MIN_LOT passed over. A YES ask is a NO
    bid the other way round (price 1 - bid), and a NO ask a YES bid."""
    bids = book.get('no_dollars' if side == 'YES' else 'yes_dollars') or []
    return sorted((round(1 - float(p), 4), float(s)) for p, s in bids if float(s) >= MIN_LOT and 0 < float(p) < 1)


def poly_asks(book, side):
    """The asks for one side of a Polymarket market from its YES book, cheapest first: a NO ask is a YES bid at
    1 - price (the CLOB matches the two), levels under MIN_LOT passed over."""
    if side == 'YES':
        lv = [(float(x['price']), float(x['size'])) for x in book.get('asks') or []]
    else:
        lv = [(round(1 - float(x['price']), 4), float(x['size'])) for x in book.get('bids') or []]
    return sorted((p, s) for p, s in lv if s >= MIN_LOT and 0 < p < 1)


# ---------------------------------------------------------------- the rules

def days_left(e, t):
    """(days to the later end plus settlement, days to the earlier end), from the pair's end dates."""
    def at(d):
        return datetime.datetime.fromisoformat(d).replace(tzinfo=datetime.timezone.utc)
    later, earlier = max(e['kend'], e['pend']), min(e['kend'], e['pend'])
    return (at(later) - t).total_seconds() / 86400 + SETTLE_DAYS, (at(earlier) - t).total_seconds() / 86400


WAYS = {'same': [('YES', 'NO'), ('NO', 'YES')], 'wider': [('YES', 'NO')], 'narrower': [('NO', 'YES')],
        'either': [('YES', 'YES')], 'exclusive': [('NO', 'NO')]}  # as PAIR_WAYS in hunt/hunt.py


def ways(e):
    """The ways round the pair's rules allow: (Kalshi side, Polymarket side)."""
    return WAYS.get(e['rel'], [])


def key(e):
    """A pair's key: the page's (hunt.py pair_key()), or its Kalshi ticker for a pair from before keys (a twin)."""
    return e.get('key') or e['ticker']


def why_not(e, done, toks, tickers, t):
    """Why pair e can't be bought now, or None. done: (Kalshi tickers, Polymarket ids) of every paper pair so far."""
    if not e.get('checked') or e.get('rejected'):
        return 'not checked by the routine' if not e.get('rejected') else 'rejected by the routine'
    if not ways(e):
        return f"rules relation {e.get('rel')!r}"
    if e['ticker'] in done[0] or str(e['pid']) in done[1]:
        return 'a pair on one of its markets bought before (no top-ups)'
    if e.get('held') or (tickers and e['ticker'] in tickers) or e.get('tok') in toks:
        return 'you hold it (no top-ups)'
    if e.get('pclosed') or (e.get('kq') or {}).get('status') not in (None, '', 'active', 'open'):
        return 'closed'
    if not e.get('tok'):
        return 'no Polymarket token'
    if days_left(e, t)[1] < NEAR_DAYS:
        return 'near resolution'
    return None


def kfee(p, n, mult):
    """Kalshi's fee on a fill of n contracts at p, rounded up to 1/100 of a cent."""
    return math.ceil(kalshi.TAKER * mult * p * (1 - p) * n * 1e4 - 1e-9) / 1e4


def unit(ka, pa, mult, rate):
    """One pair with both fees: a Kalshi contract at ka and a Polymarket share at pa."""
    return ka + kalshi.TAKER * mult * ka * (1 - ka) + pa + rate * pa * (1 - pa)


def walk(e, kside, pside, kasks, pasks, days, kcash, pcash):
    """Buy pairs from both books at once, cheapest first, while the last pair still makes MIN_TOT and MIN_ANN a year
    and the free cash lasts (kcash None: Kalshi's cash unknown, not limited). Returns the fills and why it stopped."""
    mult, rate = e.get('mult') or 1, e.get('fee') or 0
    kl, pl = [list(x) for x in kasks], [list(x) for x in pasks]
    i = j = 0
    kf, pf, kspend, pspend, stop, last = [], [], 0.0, 0.0, 'books ran out', None
    while i < len(kl) and j < len(pl):
        (ka, ks), (pa, ps) = kl[i], pl[j]
        u = unit(ka, pa, mult, rate)
        tot = 1 / u - 1
        if tot < MIN_TOT or tot * 365 / max(days, MIN_DAYS) < MIN_ANN:
            stop = 'next pair under the bar'
            break
        q = min(ks, ps)
        kc, pc = ka + kalshi.TAKER * mult * ka * (1 - ka), pa + rate * pa * (1 - pa)
        if kcash is not None and (kcash - kspend) / kc < q:
            q, stop = (kcash - kspend) / kc, 'Kalshi cash ran out'
        if (pcash - pspend) / pc < q:
            q, stop = (pcash - pspend) / pc, 'Polymarket cash ran out'
        q = math.floor(q * 100 + 1e-9) / 100
        if q <= 0:
            break
        kf.append((ka, q))
        pf.append((pa, q))
        kspend += ka * q + kfee(ka, q, mult)
        pspend += pa * q * (1 + rate * (1 - pa))
        last = u
        if stop.endswith('cash ran out'):
            break
        kl[i][1] -= q
        pl[j][1] -= q
        if kl[i][1] < 0.01:
            i += 1
        if pl[j][1] < 0.01:
            j += 1
    return kf, pf, kspend, pspend, last, stop


def merge(fills):
    """Fills at the same price as one, cheapest first: [[price, count]]."""
    out = {}
    for p, q in fills:
        out[p] = round(out.get(p, 0) + q, 2)
    return [[p, q] for p, q in sorted(out.items())]


def price(e, books, kbooks, t, kcash, pcash):
    """The best trade on pair e now (the way round that makes more), as a log record, or (None, the closest unit)."""
    days = days_left(e, t)[0]
    best, closest = None, None
    for kside, pside in ways(e):
        kasks = kalshi_asks(kbooks.get(e['ticker']) or {}, kside)
        pasks = poly_asks(books.get(e['tok']) or {}, pside)
        if not kasks or not pasks:
            continue
        u = unit(kasks[0][0], pasks[0][0], e.get('mult') or 1, e.get('fee') or 0)
        if closest is None or u < closest[0]:
            closest = (u, kside, pside, days)
        kf, pf, kspend, pspend, last, stop = walk(e, kside, pside, kasks, pasks, days, kcash, pcash)
        n = round(sum(q for _, q in kf), 2)
        if not n:
            continue
        cost = kspend + pspend
        rec = dict(key=key(e), kind=e.get('kind') or 'twin', ticker=e['ticker'], pid=e['pid'], tok=e['tok'], kname=e['kname'], pname=e['pname'], kurl=e['kurl'],
                   purl=e['purl'], rel=e['rel'], checked=e.get('checked'), rejected=e.get('rejected'), kside=kside,
                   pside=pside, n=n, kfills=merge(kf), pfills=merge(pf), kcost=round(kspend, 4), pcost=round(pspend, 4),
                   cost=round(cost, 4), tot=n / cost - 1, ann=(n / cost - 1) * 365 / max(days, MIN_DAYS),
                   last=round(last, 4), days=round(days, 1), ends=max(e['kend'], e['pend']), stop=stop,
                   kdepth=round(sum(s for p, s in kasks if p <= kf[-1][0]), 2),
                   pdepth=round(sum(s for p, s in pasks if p <= pf[-1][0]), 2))
        rec['first'] = 'Polymarket' if rec['pdepth'] <= rec['kdepth'] else 'Kalshi'
        if best is None or n - cost > best['n'] - best['cost']:
            best = rec
    return best, closest


def min_size(pid):
    """A Polymarket market's smallest order in shares (orderMinSize), 5 if Gamma doesn't say."""
    try:
        return float(http(f'{GAMMA}/markets/{pid}').get('orderMinSize') or 5)
    except Exception:
        return 5.0


def settle(rec):
    """Settle an open paper pair once both venues have: (payout, how) or None while either is open."""
    m = kalshi.get(f"{kalshi.API}/markets/{urllib.parse.quote(rec['ticker'])}")['market']
    g = http(f"{GAMMA}/markets/{rec['pid']}")
    if m.get('result') not in ('yes', 'no') or not g.get('closed') or g.get('umaResolutionStatus') != 'resolved':
        return None
    outs, px = json.loads(g.get('outcomes') or '[]'), [float(x) for x in json.loads(g.get('outcomePrices') or '[]')]
    pyes = px[outs.index('Yes')] if 'Yes' in outs else px[0]
    k = 1.0 if (m['result'] == 'yes') == (rec['kside'] == 'YES') else 0.0
    p = pyes if rec['pside'] == 'YES' else 1 - pyes
    return rec['n'] * (k + p), f"Kalshi {m['result'].upper()}, Polymarket YES {pyes:g}"


# ---------------------------------------------------------------- one check

def load(path, default):
    try:
        with open(path) as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default


def save(path, obj):
    with open(path + '.tmp', 'w') as fh:
        json.dump(obj, fh, indent=1, ensure_ascii=False)
    os.replace(path + '.tmp', path)


def check(data):
    t = now()
    sp, lp, mp = (os.path.join(data, f) for f in ('state.json', 'log.jsonl', 'LOG.md'))
    st = load(sp, {'pairs': [], 'fails': 0, 'halt': None, 'saved': None, 'since': t.isoformat(timespec='seconds')})
    approved = set(load(APPROVED, {}).get('tickers') or [])  # pair keys
    events = []

    def event(kind, **kw):
        events.append(dict(at=t.isoformat(timespec='seconds'), kind=kind, **kw))

    creds = kalshi.credentials()
    open_pairs = [r for r in st['pairs'] if r.get('status') == 'open']
    try:
        D = pairs_page()
        pc, kc = poly_cash(), kalshi_cash(creds)
        if pc is None:
            raise RuntimeError('no Polygon node answered for the Polymarket cash')
        if creds and kc is None:
            raise RuntimeError("Kalshi didn't give the cash balance")
        toks, tickers = held(creds)
        done = ({r['ticker'] for r in st['pairs']}, {str(r['pid']) for r in st['pairs']})
        cands = [e for e in D['pairs'] if not why_not(e, done, toks, tickers, t)]
        books = poly_books(sorted({e['tok'] for e in cands})) if cands else {}
        kbooks = kalshi.books(sorted({e['ticker'] for e in cands})) if cands else {}
    except Exception as ex:
        if st.get('halt'):  # halted already: nothing more to count
            return finish(st, events, t, sp, lp, mp)
        st['fails'] = st.get('fails', 0) + 1  # saved every time, so the count carries to the next check
        if st['fails'] == 1:  # once per outage, not every 5 minutes
            event('error', why=f'{type(ex).__name__}: {ex}'[:300])
        if st['fails'] >= FAIL_HALT:
            st['halt'] = dict(at=t.isoformat(timespec='seconds'),
                              why=f"{st['fails']} checks in a row without prices or cash ({type(ex).__name__}: {ex})"[:300])
            event('halt', why=st['halt']['why'])
        return finish(st, events, t, sp, lp, mp, force=True)
    recovered, st['fails'] = bool(st.get('fails')), 0

    page = {key(e): e for e in D['pairs']}
    for r in open_pairs:  # the nightly review changed its mind about a pair we hold: stop and look
        e = page.get(key(r))
        if e and (e['rel'], bool(e.get('checked')), e.get('rejected')) != (r['rel'], bool(r.get('checked')), r.get('rejected')):
            if not st.get('halt'):
                st['halt'] = dict(at=t.isoformat(timespec='seconds'),
                                  why=f"the nightly review changed {key(r)}: {r['rel']} → {e['rel']}, "
                                      f"checked {r.get('checked')} → {e.get('checked')}, rejected {e.get('rejected')!r}")
                event('halt', why=st['halt']['why'], ticker=key(r))

    if open_pairs and (not st.get('settled_at') or (t - datetime.datetime.fromisoformat(st['settled_at'])).total_seconds() >= HEARTBEAT):
        st['settled_at'] = t.isoformat(timespec='seconds')
        for r in open_pairs:
            try:
                s = settle(r)
            except Exception:
                s = None
            if s:
                r.update(status='settled', payout=round(s[0], 4), pnl=round(s[0] - r['cost'], 4), result=s[1],
                         settled=t.isoformat(timespec='seconds'))
                event('settle', ticker=r['ticker'], payout=r['payout'], pnl=r['pnl'], result=s[1])
    open_pairs = [r for r in st['pairs'] if r.get('status') == 'open']
    tied_k = sum(r['kcost'] for r in open_pairs)
    tied_p = sum(r['pcost'] for r in open_pairs)
    kfree = None if kc is None else max(0.0, kc - tied_k)
    pfree = max(0.0, pc - tied_p)
    closest, ready = None, []
    for e in cands:
        rec, near = price(e, books, kbooks, t, kfree, pfree)
        if near and (closest is None or near[0] < closest['unit']):
            closest = dict(unit=round(near[0], 4), ticker=key(e), kname=e['kname'], kside=near[1], pside=near[2],
                           tot=1 / near[0] - 1, ann=(1 / near[0] - 1) * 365 / max(near[3], MIN_DAYS))
        if rec:
            ready.append((rec['ann'], e))
    # the best yearly rate first; each priced again with the cash the ones before it left, and none on a market
    # (Kalshi or Polymarket) that has a paper pair already
    for _, e in sorted(ready, key=lambda x: -x[0]):
        rec = price(e, books, kbooks, t, kfree, pfree)[0]
        if (not rec or st.get('halt') or rec['ticker'] in {r['ticker'] for r in st['pairs']}
                or str(rec['pid']) in {str(r['pid']) for r in st['pairs']}):
            continue
        ms = min_size(e['pid'])
        if rec['n'] < max(ms, MIN_LOT) or rec['pcost'] < POLY_MIN_USD:
            print(f"skip {key(e)}: only {rec['n']:g} pairs (Polymarket needs {ms:g} shares and $1)")
            continue
        rec.update(at=t.isoformat(timespec='seconds'), status='open', approved=key(e) in approved,
                   kalshi_cash_checked=kc is not None)
        st['pairs'].append(rec)
        event('buy', **{k: rec[k] for k in ('key', 'ticker', 'pid', 'kside', 'pside', 'n', 'cost', 'tot', 'ann', 'approved')})
        kfree = None if kfree is None else max(0.0, kfree - rec['kcost'])
        pfree = max(0.0, pfree - rec['pcost'])
    st['view'] = dict(at=t.isoformat(timespec='seconds'), pairs=len(D['pairs']), eligible=len(cands), built=D.get('at'),
                      poly_cash=round(pc, 2), poly_free=round(pfree, 2), kalshi_checked=kc is not None,
                      kalshi_free_ok=None if kfree is None else kfree >= 1, closest=closest)
    return finish(st, events, t, sp, lp, mp, force=recovered)


def finish(st, events, t, sp, lp, mp, force=False):
    """Save the state and the log when something happened (or `force`), else the heartbeat about once an hour."""
    due = not st.get('saved') or (t - datetime.datetime.fromisoformat(st['saved'])).total_seconds() >= HEARTBEAT - 60
    if not events and not due and not force and os.path.exists(mp):
        return 0
    st['saved'] = t.isoformat(timespec='seconds')
    save(sp, st)
    with open(lp, 'a') as fh:
        for e in events:
            fh.write(json.dumps(e, ensure_ascii=False) + '\n')
    with open(mp, 'w') as fh:
        fh.write(render(st, lp))
    for e in events:
        print(json.dumps(e, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- LOG.md

def cph(iso):
    return datetime.datetime.fromisoformat(iso).astimezone(TZ).strftime('%-d %b %H:%M')


def pct(x):
    return f"{'+' if x >= 0 else '−'}{abs(x) * 100:.1f}%"


def yr(x):
    return f"{'' if x >= 0 else '−'}{abs(x) * 100:,.0f}%"


def legs(r):
    def avg(f):
        n = sum(q for _, q in f)
        return sum(p * q for p, q in f) / n if n else 0
    return (f"Kalshi {r['kside']} {avg(r['kfills']) * 100:.1f}¢ + Polymarket {r['pside']} {avg(r['pfills']) * 100:.1f}¢"
            f" ({r['first']} first)")


def render(st, lp):
    v = st.get('view') or {}
    out = ['# Pair bot: paper log', '',
           'No orders are placed. This is the log of pair trades the bot would have made, checked every 5 minutes '
           '(GitHub may run it less often). The rules are at the top of `bot/pairbot.py` on main.', '']
    if st.get('halt'):
        out += [f"**HALTED since {cph(st['halt']['at'])}:** {st['halt']['why']}. No new pairs until it is cleared "
                '(delete `halt` from `state.json` on this branch).', '']
    if v:
        kal = ('Kalshi cash checked' + ('' if v.get('kalshi_free_ok') else ', none free')) if v.get('kalshi_checked') \
            else 'Kalshi cash not checked (no KALSHI_KEY_ID / KALSHI_PRIVATE_KEY secret)'
        out += [f"Last saved check: {cph(v['at'])} CET · {v['eligible']} of {v['pairs']} pairs eligible "
                f"(pairs page built {v.get('built') or '?'}) · Polymarket free cash ${v['poly_free']:,.2f} "
                f"(wallet ${v['poly_cash']:,.2f}) · {kal}", '']
        c = v.get('closest')
        if c:
            out += [f"Closest eligible pair at the best asks: {c['kname']} (Kalshi {c['kside']} + Polymarket "
                    f"{c['pside']}) at {c['unit']:.3f}, {pct(c['tot'])} and {yr(c['ann'])} a year; the bar is "
                    f"{MIN_TOT * 100:.0f}% and {MIN_ANN * 100:.0f}% a year.", '']
    out += ['## Paper pairs', '']
    if st['pairs']:
        out += ['| Bought (CET) | Pair | Legs | Pairs | Cost | Return | Per yr | Ends | Status |',
                '|---|---|---|--:|--:|--:|--:|---|---|']
        for r in sorted(st['pairs'], key=lambda r: r['at'], reverse=True):
            status = (f"settled: ${r['payout']:,.2f}, {'+' if r['pnl'] >= 0 else '−'}${abs(r['pnl']):,.2f}"
                      if r.get('status') == 'settled' else 'open')
            if not r.get('approved'):
                status += ' · awaiting approval'
            if not r.get('kalshi_cash_checked'):
                status += ' · Kalshi cash not checked'
            out.append(f"| {cph(r['at'])} | [{r['kname']}]({r['kurl']}) / [{r['pname']}]({r['purl']}) | {legs(r)} | "
                       f"{r['n']:,.2f} | ${r['cost']:,.2f} | {pct(r['tot'])} | {yr(r['ann'])} | {r['ends']} | {status} |")
        opened = [r for r in st['pairs'] if r.get('status') == 'open']
        out += ['', f"Open: {len(opened)} paper pair{'' if len(opened) == 1 else 's'}, ${sum(r['cost'] for r in opened):,.2f} tied up. "
                    f"Settled P/L: ${sum(r.get('pnl') or 0 for r in st['pairs']):,.2f}.", '']
    else:
        out += ['None yet.', '']
    out += ['## Events', '']
    try:
        with open(lp) as fh:
            ev = [json.loads(x) for x in fh if x.strip()]
    except FileNotFoundError:
        ev = []
    for e in list(reversed(ev))[:50]:
        d = {k: x for k, x in e.items() if k not in ('at', 'kind')}
        out.append(f"- {cph(e['at'])} **{e['kind']}** " + ', '.join(
            f"{k} {x:.3f}" if isinstance(x, float) else f"{k} {x}" for k, x in d.items()))
    if not ev:
        out.append('None yet.')
    return '\n'.join(out) + '\n'


if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--data', required=True, help='folder for state.json, log.jsonl and LOG.md')
    args = a.parse_args()
    os.makedirs(args.data, exist_ok=True)
    sys.exit(check(args.data))
