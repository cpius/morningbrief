"""The hunt's Kalshi leg: sweep Kalshi's open markets, pick the candidates, price Kalshi's fee, and pair each Kalshi
market with the Polymarket candidate that asks about the same thing (its "twin").

Kalshi (kalshi.com) is a US exchange regulated by the CFTC. Its contracts pay $1 like Polymarket's, but it keeps balances
in USD on its own books, so there are no wallets or holders to read. Its market data needs no account:
api.elections.kalshi.com/trade-api/v2 serves every exchange market, not only elections. hunt.py uses this module in
`scan` (the candidates go into the full review's batches, next to their Polymarket twins), `ingest` (KFLAG and PAIR
lines) and `build` (the hunt's Kalshi part). Nothing here buys anything. Only the standard library is used.

Matching is by words and dates: the words of the event title and outcome, weighted by how rare they are across both
venues (a name like "hegseth" counts for much more than "trump"), and end dates within MATCH_DAYS of each other. A
match only proposes a twin: the research subagent reads both rule texts and says whether they ask the same thing
("same"), whether the Kalshi YES covers more cases ("wider") or fewer ("narrower"), whether one of the two YES always
comes true ("either") or both never can ("exclusive"), or "different". Every relation but "different" makes a
cross-venue pair (hunt.PAIR_WAYS says which sides).

Besides its twin, a Kalshi market can have related Polymarket markets (related()): the same topic, a different question,
such as "SpaceX launches Starship flight 16 before Jan 1" against "fewer than 5 Starship launches reach space in 2026".
They are reviewed the same way and pair the same way; a pair of related markets is often the cheap one, because each
venue prices its own question.

The account part (credentials(), portfolio(), sell_ladder()) reads the owner's own open Kalshi positions, so the brief
can treat a Polymarket position hedged on Kalshi as one pair. It signs GET requests with a read-only API key (Ed25519)
and never places orders.
"""
import base64, datetime, hashlib, json, math, os, re, time, unicodedata, urllib.error, urllib.parse, urllib.request
from collections import Counter, defaultdict

API = 'https://api.elections.kalshi.com/trade-api/v2'
WEB = 'https://kalshi.com/markets'
UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36'}

# Kalshi's own event categories. Sports, Crypto, Financials (index and FX ranges), Commodities and Mentions (what a
# speaker says) are left out, like the Polymarket sweep's sports, crypto and mention markets.
CATEGORIES = {'Politics', 'World', 'Elections', 'Economics', 'Companies', 'Science and Technology', 'Health', 'AI',
              'Social', 'Business', 'Entertainment', 'Climate and Weather'}
MIN_OI = 5000         # a market goes to the full review with at least this many contracts open (Kalshi publishes no
                      # $ liquidity; 5,000 keeps about 700 markets, a quarter more than the Polymarket review) ...
MATCH_MIN_OI = 1000   # ... or with this many if it has a Polymarket twin, which can make a cross-venue pair
MAX_SPREAD = 0.15     # same bars as hunt.candidate_markets(): two-sided, spread at most 15¢ ...
MID_RANGE = (0.05, 0.95)  # ... mid between 5% and 95% ...
DAYS_RANGE = (4, 900)     # ... and 4 days to about 2.5 years to go
TAKER = 0.07          # Kalshi's taker fee per contract: TAKER x fee_multiplier x price x (1 - price) ...
MATCH_DAYS = 7        # twins end within this many days of each other ...
MATCH_SCORE = 0.5     # ... their words other than the outcome's overlap at least this much (see match()) ...
SUBJECT_COVER = 0.8   # ... and the outcome's own words (a name) appear on the other side
RELATED_TOPIC = 0.7   # a related market (related()): its event title shares this much of the shorter title's topic ...
RELATED_MAX = 3       # ... at most this many per Kalshi market, the closest first ...
RELATED_GATE = 1.0    # ... and some way round of the two costs less than this, both fees in, at the scan's prices


def backoff(e, i):
    """Seconds to wait before retry i+1 after HTTPError e. A 429 (rate limit) waits what its Retry-After header asks,
    else 5, 10, 20, 40, 60 s: on 2 Dec 2026 the old 2+4+6 s gave up and the whole day's review ran without Kalshi."""
    if e.code != 429:
        return 1 + i
    try:
        return min(120.0, max(1.0, float(e.headers.get('Retry-After'))))
    except (TypeError, ValueError, AttributeError):
        return min(60, 5 * 2 ** i)


def get(url, tries=6, timeout=30):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (400, 404) or i == tries - 1:
                raise
            time.sleep(backoff(e, i))
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1 + i)


def fee(price, mult=1.0):
    """Kalshi's taker fee per contract bought at `price` (dollars). The exchange rounds an order's total fee up to the
    next cent, which only matters for orders of a few contracts; this is the per-contract rate for a real-sized order."""
    return TAKER * mult * price * (1 - price)


def cost(price, mult=1.0):
    """What one contract costs at `price` with the taker fee."""
    return price + fee(price, mult)


def url(series, event):
    return f'{WEB}/{series.lower()}/{event.lower()}' if event else f'{WEB}/{series.lower()}'


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _day(s):
    try:
        return str(datetime.datetime.fromisoformat(str(s).replace('Z', '+00:00')).date())
    except ValueError:
        return None


def sweep():
    """Every open Kalshi event in CATEGORIES with its markets, plus each series' fee multiplier.
    Returns (events, fee multiplier by series ticker, number of open events of all categories)."""
    events, cursor, total = [], '', 0
    while True:
        d = get(f'{API}/events?status=open&with_nested_markets=true&limit=200'
                + (f'&cursor={urllib.parse.quote(cursor)}' if cursor else ''), timeout=60)
        total += len(d.get('events') or [])
        events += [e for e in d.get('events') or [] if e.get('category') in CATEGORIES]
        cursor = d.get('cursor')
        if not cursor or not d.get('events'):
            break
    mult = {}
    try:  # one call lists every series with its fee type; quadratic_with_maker_fees has the same taker fee
        for s in get(f'{API}/series', timeout=60).get('series') or []:
            mult[s['ticker']] = float(s.get('fee_multiplier') if s.get('fee_multiplier') is not None else 1)
    except Exception as e:
        print(f'kalshi: series fees unavailable ({e}); assuming the standard fee')
    return events, mult, total


def slim(e, m, mult):
    """One Kalshi market in the hunt's terms. id is "K:<ticker>", so it never collides with a Polymarket market id."""
    yb, ya, nb, na = (_f(m.get(k)) for k in ('yes_bid_dollars', 'yes_ask_dollars', 'no_bid_dollars', 'no_ask_dollars'))
    rules = (m.get('rules_primary') or '').strip()
    return dict(id='K:' + m['ticker'], ticker=m['ticker'], event=e['event_ticker'], series=e.get('series_ticker') or '',
                title=e.get('title') or '', sub=e.get('sub_title') or '', option=m.get('yes_sub_title') or '',
                q=m.get('title') or e.get('title') or '', rules=rules[:900],
                fine=(m.get('rules_secondary') or '').strip()[:900],
                end=_day(m.get('close_time')),  # the deadline; Kalshi's expected_expiration_time is often earlier than it, so unused
                yes_bid=yb, yes_ask=ya, no_bid=nb, no_ask=na, mult=mult.get(e.get('series_ticker'), 1.0),
                oi=round(_f(m.get('open_interest_fp')) or 0), vol=round(_f(m.get('volume_fp')) or 0),
                category=e.get('category') or '', url=url(e.get('series_ticker') or '', e['event_ticker']))


def candidates(events, mult, today, noise_title, noise_q, min_oi=MATCH_MIN_OI):
    """Kalshi markets worth a look, by the same bars as the Polymarket candidates: live, two-sided, spread at most
    MAX_SPREAD, mid in MID_RANGE, DAYS_RANGE to go, not noise, plus at least min_oi contracts open.
    Returns {event ticker: (event, [slim market, ...])}."""
    out = {}
    for e in events:
        if noise_title.search(e.get('title') or ''):
            continue
        ms = []
        for m in e.get('markets') or []:
            if m.get('status') not in ('active', 'open'):
                continue
            k = slim(e, m, mult)
            if None in (k['yes_bid'], k['yes_ask'], k['end']) or not k['yes_bid'] or not k['yes_ask']:
                continue
            mid = (k['yes_bid'] + k['yes_ask']) / 2
            days = (datetime.date.fromisoformat(k['end']) - today).days
            text = ' '.join((k['q'], k['option']))
            if (k['yes_ask'] - k['yes_bid'] > MAX_SPREAD or not MID_RANGE[0] <= mid <= MID_RANGE[1]
                    or not DAYS_RANGE[0] <= days <= DAYS_RANGE[1] or k['oi'] < min_oi or noise_q.search(text)):
                continue
            ms.append(dict(k, mid=mid, days=days))
        if ms:
            out[e['event_ticker']] = (e, ms)
    return out


# ---------------------------------------------------------------- matching

_MONTHS = ('january february march april may june july august september october november december '
           'jan feb mar apr jun jul aug sep sept oct nov dec').split()
_STOP = set(('will the a an of in on at to by be is are was for and or as with before after end its it this that than '
             'from who what which when how does do did any new next his her their there yes no market markets win '
             'winner happen occur during year officially publicly announce announced announces').split()) | set(_MONTHS)
_SYN = {'leave': 'out', 'leaves': 'out', 'left': 'out', 'depart': 'out', 'departs': 'out', 'departure': 'out',
        'exit': 'out', 'exits': 'out', 'resign': 'out', 'resigns': 'out', 'removed': 'out', 'ousted': 'out',
        'u': 'us', 'usa': 'us', 'america': 'us', 'american': 'us', 'states': 'us', 'united': 'us',
        'pm': 'minister', 'prime': 'minister', 'premier': 'minister', 'secdef': 'defense', 'shut': 'shutdown',
        'impeached': 'impeach', 'impeachment': 'impeach', 'invoked': 'invoke', 'invokes': 'invoke',
        'nominee': 'nominate', 'nominated': 'nominate', 'nomination': 'nominate', 'confirmed': 'confirm',
        'arrested': 'arrest', 'indicted': 'charge', 'charged': 'charge', 'truce': 'ceasefire',
        'hike': 'increase', 'hikes': 'increase', 'raise': 'increase', 'raises': 'increase', 'cut': 'decrease',
        'cuts': 'decrease', 'lower': 'decrease', 'lowers': 'decrease', 'maintain': 'hold', 'unchanged': 'hold',
        'bp': 'bps', 'administration': 'admin', 'secretary': 'sec'}


def words(*texts):
    """The words that say what a market is about: accents folded, dates, stop words and plural s taken out."""
    s = unicodedata.normalize('NFKD', ' '.join(t or '' for t in texts)).encode('ascii', 'ignore').decode().lower()
    s = re.sub(r"'s\b|’s\b", '', s)
    toks = re.findall(r'[a-z]+|\d+(?:\.\d+)?%?', s)
    out, prev = set(), ''
    for t in toks:
        month_day = prev in _MONTHS and re.fullmatch(r'\d{1,2}', t)
        prev = t
        if t in _STOP or month_day or re.fullmatch(r'20[2-3]\d', t) or re.fullmatch(r'\d{1,2}(st|nd|rd|th)', t):
            continue
        t = _SYN.get(t, t)
        if len(t) > 4 and t.endswith('s') and not t.endswith('ss'):
            t = t[:-1]
        if len(t) > 1 or t.isdigit():
            out.add(t)
    return out


def match(kalshi, poly):
    """Propose a Polymarket twin for each Kalshi market.

    kalshi: [slim Kalshi market]; poly: [dict(id, title, q, g, end)] for the Polymarket candidate markets.
    Returns {Kalshi id: (Polymarket id, score)} for each Kalshi market's best match. Words are weighted by rarity,
    log(N / markets using it) over both venues. A match must:
      - end within MATCH_DAYS of it;
      - share the subject: the outcome's own words (a name, "Hike 25bps"; not a date or "Yes") on either side appear,
        by weight, at least SUBJECT_COVER on the other;
      - share the frame: the rest of the words, subjects taken out, overlap by at least MATCH_SCORE (weighted Jaccard).
        This keeps "Kentucky Democratic primary: Newsom" off "Newsom wins the Democratic nomination", and
        "Hegseth out as Secretary of Defense" off "Hegseth leaves the Trump administration"."""
    kdocs = {k['id']: words(k['title'], k['sub'], k['option'], k['q']) for k in kalshi}
    ksub = {k['id']: words(k['option']) for k in kalshi}
    pdocs = {p['id']: words(p['title'], p['q'], p['g']) for p in poly}
    psub = {p['id']: words(p['g']) for p in poly}
    df = Counter(t for d in list(kdocs.values()) + list(pdocs.values()) for t in d)
    n = len(kdocs) + len(pdocs)
    idf = {t: math.log(n / c) for t, c in df.items()}
    w = lambda ws: sum(idf.get(t, 0) for t in ws)
    index = defaultdict(set)
    for pid, d in pdocs.items():
        for t in d:
            if idf[t] > 2:  # look only at Polymarket markets sharing at least one rare-ish word
                index[t].add(pid)
    pend = {p['id']: datetime.date.fromisoformat(p['end']) for p in poly if p.get('end')}
    out = {}
    for k in kalshi:
        kd, ks = kdocs[k['id']], ksub[k['id']]
        end = datetime.date.fromisoformat(k['end'])
        best = None
        for pid in set().union(*(index.get(t, ()) for t in kd)) if kd else ():
            if pid not in pend or abs((end - pend[pid]).days) > MATCH_DAYS:
                continue
            pd, ps = pdocs[pid], psub[pid]
            if (ks and w(ks & pd) < SUBJECT_COVER * w(ks)) or (ps and w(ps & kd) < SUBJECT_COVER * w(ps)):
                continue
            kf, pf = kd - ks - ps, pd - ks - ps
            score = w(kf & pf) / (w(kf | pf) or 1)
            if score >= MATCH_SCORE and (best is None or score > best[1]):
                best = (pid, round(score, 3))
        if best:
            out[k['id']] = best
    return out


def topic(*texts):
    """words() without the numbers and ordinal endings, which differ between ladder rungs, and with "-ches" plurals
    folded ("launches" -> "launch"): what a title is about."""
    return {re.sub(r'(ch|sh|x|ss)e$', r'\1', t) for t in words(*texts) if not re.fullmatch(r'\d+(?:\.\d+)?%?|st|nd|rd|th', t)}


def cheapest_way(k, p):
    """The cheapest of the four ways to buy one side of Kalshi market k and one side of Polymarket market p (both
    fees in), or None without asks. k: a slim Kalshi market; p: dict(bid, ask, fee) of the Polymarket YES."""
    ka = dict(YES=k.get('yes_ask'), NO=k.get('no_ask') or (1 - k['yes_bid'] if k.get('yes_bid') else None))
    pa = dict(YES=p.get('ask'), NO=1 - p['bid'] if p.get('bid') else None)
    costs = [cost(x, k.get('mult', 1)) + y + (p.get('fee') or 0) * y * (1 - y)
             for x in ka.values() for y in pa.values() if x and y and 0 < x < 1 and 0 < y < 1]
    return min(costs) if costs else None


def related(kalshi, poly, twins):
    """Propose related Polymarket markets for each Kalshi market: the same topic, a question that may differ.

    kalshi, poly: as for match() (poly also with bid, ask, fee); twins: match()'s answer, whose twin is left out.
    Returns {Kalshi id: [(Polymarket id, score)]}, at most RELATED_MAX each, closest first. A related market must:
      - end within MATCH_DAYS;
      - have an event title on the same topic: the words of the two titles (topic()) overlap by at least RELATED_TOPIC
        of the shorter one's weight (rarer words weigh more, as in match());
      - share the subject where there is one: a named outcome ("Marco Rubio") appears, by weight, at least
        SUBJECT_COVER on the other side, so one candidate is never related to another; a number or a date is no
        subject, so the rungs of two ladders can relate;
      - make some way round of the two cost less than RELATED_GATE at the scan's prices: a pair that can't be bought
        under $1 needs no review.
    This only proposes: the reviewer says how the rules relate, and most proposals are "different"."""
    kt = {k['id']: topic(k['title']) for k in kalshi}
    pt = {p['id']: topic(p['title']) for p in poly}
    kd = {k['id']: topic(k['title'], k['sub'], k['option'], k['q']) for k in kalshi}
    pd = {p['id']: topic(p['title'], p['q'], p['g']) for p in poly}
    ks = {k['id']: topic(k['option']) for k in kalshi}
    ps = {p['id']: topic(p['g']) for p in poly}
    df = Counter(t for d in list(kd.values()) + list(pd.values()) for t in d)
    n = len(kd) + len(pd)
    idf = {t: math.log(n / c) for t, c in df.items()}
    w = lambda ws: sum(idf.get(t, 0) for t in ws)
    index = defaultdict(set)
    for pid, d in pt.items():
        for t in d:
            index[t].add(pid)
    pm = {p['id']: p for p in poly}
    pend = {p['id']: datetime.date.fromisoformat(p['end']) for p in poly if p.get('end')}
    out = {}
    for k in kalshi:
        kid, title = k['id'], kt[k['id']]
        end = datetime.date.fromisoformat(k['end'])
        twin = (twins.get(kid) or (None,))[0]
        found = []
        for pid in set().union(*(index[t] for t in title if idf.get(t, 0) >= 3)) if title else ():
            if pid == twin or pid not in pend or abs((end - pend[pid]).days) > MATCH_DAYS:
                continue
            score = w(title & pt[pid]) / (min(w(title), w(pt[pid])) or 1)
            if score < RELATED_TOPIC:
                continue
            if (ks[kid] and w(ks[kid] & pd[pid]) < SUBJECT_COVER * w(ks[kid])) or \
                    (ps[pid] and w(ps[pid] & kd[kid]) < SUBJECT_COVER * w(ps[pid])):
                continue
            c = cheapest_way(k, pm[pid])
            if c is None or c >= RELATED_GATE:
                continue
            found.append((pid, round(score, 3), c))
        if found:
            found.sort(key=lambda x: (-x[1], x[2], x[0]))
            out[kid] = [(pid, score) for pid, score, _ in found[:RELATED_MAX]]
    return out


def quotes(tickers, min_size=0, depth=0):
    """Live prices for some Kalshi markets: {ticker: dict(yes_bid, yes_ask, no_bid, no_ask, yes_bid_size, yes_ask_size,
    status, result)}. A NO ask is a YES bid the other way round, so its size is yes_bid_size. With min_size, a best
    level holding fewer contracts than that is passed over: those markets' books are read and the best level of at
    least min_size is quoted instead (none left: no quote on that side). With depth, every market's book is read and
    each quote also carries its asks on both sides (ladder(): ya, na, at most depth levels each)."""
    out, tickers = {}, sorted(set(tickers))
    for i in range(0, len(tickers), 50):
        part = ','.join(tickers[i:i + 50])
        for m in get(f'{API}/markets?tickers={urllib.parse.quote(part, safe=",")}&limit=100').get('markets') or []:
            out[m['ticker']] = dict(yes_bid=_f(m.get('yes_bid_dollars')), yes_ask=_f(m.get('yes_ask_dollars')),
                                    no_bid=_f(m.get('no_bid_dollars')), no_ask=_f(m.get('no_ask_dollars')),
                                    yes_bid_size=_f(m.get('yes_bid_size_fp')), yes_ask_size=_f(m.get('yes_ask_size_fp')),
                                    status=m.get('status'), result=m.get('result') or '')
    thin = [t for t, q in out.items() if min_size and any(q[s] and q[s] < min_size for s in ('yes_bid_size', 'yes_ask_size'))]
    try:
        for t, book in books(sorted(out) if depth else thin).items():
            if t in out:  # with depth the book's best levels are quoted, so they agree with its ladder
                out[t].update(top(book, min_size), **(ladder(book, min_size, depth) if depth else {}))
    except Exception as ex:  # those keep Kalshi's own best level
        print(f'kalshi: order books unavailable ({ex!r})')
    return out


def books(tickers):
    """Order books for some Kalshi markets: {ticker: orderbook_fp}, whose yes_dollars and no_dollars are the bids on
    each side as [price, size] pairs, best last."""
    out = {}
    for i in range(0, len(tickers), 50):
        q = '&'.join('tickers=' + urllib.parse.quote(t) for t in tickers[i:i + 50])
        for b in get(f'{API}/markets/orderbooks?{q}').get('orderbooks') or []:
            out[b['ticker']] = b.get('orderbook_fp') or {}
    return out


def top(book, min_size=0):
    """The best bids and asks of an order book (books()), passing over levels of fewer than min_size contracts. An
    ask on one side is a bid on the other: YES ask = 1 − the best NO bid, with its size."""
    def best(levels):
        ok = [(_f(p), _f(s)) for p, s in levels or [] if _f(p) and (_f(s) or 0) >= max(min_size, 1e-9)]
        return max(ok) if ok else (None, None)
    (yb, ybs), (nb, nbs) = best(book.get('yes_dollars')), best(book.get('no_dollars'))
    one = lambda x: round(1 - x, 4) if x is not None else None
    return dict(yes_bid=yb, no_bid=nb, yes_ask=one(nb), no_ask=one(yb), yes_bid_size=ybs, yes_ask_size=nbs)


def ladder(book, min_size=0, depth=10):
    """The asks of an order book (books()) on each side, best first, at most depth levels, passing over levels of fewer
    than min_size contracts: dict(ya=[[price, size], ...], na=[...]). A YES ask is 1 − a NO bid, with its size."""
    def asks(levels):
        ok = sorted(((_f(p), _f(s)) for p, s in levels or [] if _f(p) and (_f(s) or 0) >= max(min_size, 1e-9)), reverse=True)
        return [[round(1 - p, 4), s] for p, s in ok[:depth]]
    return dict(ya=asks(book.get('no_dollars')), na=asks(book.get('yes_dollars')))



# ---------------------------------------------------------------- the account (read-only)

KEY_FILE = os.path.expanduser('~/.config/kalshi/private-key.pem')  # line 1 "KALSHI_KEY_ID=<id>", then the PEM
_ED25519_PKCS8 = bytes.fromhex('302e020100300506032b657004220420')  # what precedes the 32-byte seed in a PKCS8 Ed25519 key


def credentials():
    """(key id, Ed25519 seed) for the account's read-only API key, or None. From the environment (KALSHI_KEY_ID and
    KALSHI_PRIVATE_KEY: the PEM, or just the base64 line between its markers), else from KEY_FILE."""
    kid, key = os.environ.get('KALSHI_KEY_ID', '').strip(), os.environ.get('KALSHI_PRIVATE_KEY', '').strip()
    if not (kid and key) and os.path.exists(KEY_FILE):
        text = open(KEY_FILE).read()
        kid = next((l.split('=', 1)[1].strip() for l in text.splitlines() if l.startswith('KALSHI_KEY_ID=')), '')
        key = text[text.find('-----BEGIN'):] if '-----BEGIN' in text else ''
    if not (kid and key):
        return None
    body = ''.join(l for l in key.replace('\\n', '\n').splitlines() if l.strip() and not l.startswith('-----'))
    der = base64.b64decode(body)
    if not der.startswith(_ED25519_PKCS8) or len(der) != 48:
        raise ValueError('the Kalshi key is not an Ed25519 PKCS8 key')
    return kid, der[16:]


# Ed25519 signing (RFC 8032, section 6), for when the cryptography package is missing. Kalshi signs nothing secret
# back, so constant-time doesn't matter here; cryptography is used when it is installed.
_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P


def _add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    A, B = (y1 - x1) * (y2 - x2) % _P, (y1 + x1) * (y2 + x2) % _P
    C, D = 2 * t1 * t2 * _D % _P, 2 * z1 * z2 % _P
    E, F, G, H = B - A, D - C, D + C, B + A
    return E * F % _P, G * H % _P, F * G % _P, E * H % _P


def _mul(k, pt):
    q = (0, 1, 1, 0)
    while k:
        if k & 1:
            q = _add(q, pt)
        pt, k = _add(pt, pt), k >> 1
    return q


def _enc(pt):
    x, y, z, _ = pt
    zi = pow(z, _P - 2, _P)
    x, y = x * zi % _P, y * zi % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, 'little')


def _base():
    y = 4 * pow(5, _P - 2, _P) % _P
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P:
        x = x * pow(2, (_P - 1) // 4, _P) % _P
    if x & 1:
        x = _P - x
    return x, y, 1, x * y % _P


def _sign_py(seed, msg):
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], 'little') & ((1 << 254) - 8) | (1 << 254)
    G = _base()
    A = _enc(_mul(a, G))
    r = int.from_bytes(hashlib.sha512(h[32:] + msg).digest(), 'little') % _L
    R = _enc(_mul(r, G))
    k = int.from_bytes(hashlib.sha512(R + A + msg).digest(), 'little') % _L
    return R + int.to_bytes((r + k * a) % _L, 32, 'little')


_ED25519 = []  # [Ed25519PrivateKey or None] once the first sign() has tried the cryptography package


def sign(seed, msg):
    """Ed25519 signature of msg, by the cryptography package when it loads, else by _sign_py (RFC 8032, same bytes).
    The cloud routine's system copy of cryptography is broken: importing it raises pyo3's PanicException, which derives
    from BaseException, not Exception (3 Dec 2026 scan crash). So any import failure falls back, and only once."""
    if not _ED25519:
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException:
            Ed25519PrivateKey = None
        _ED25519.append(Ed25519PrivateKey)
    if _ED25519[0] is None:
        return _sign_py(seed, msg)
    return _ED25519[0].from_private_bytes(seed).sign(msg)


def private_get(path, creds, tries=5):
    """A signed GET of the account's own data: `path` from /trade-api/v2 on, query string included."""
    kid, seed = creds
    full = '/trade-api/v2' + path
    for i in range(tries):
        ts = str(int(time.time() * 1000))
        sig = base64.b64encode(sign(seed, (ts + 'GET' + full.split('?')[0]).encode())).decode()
        req = urllib.request.Request(API.rsplit('/trade-api', 1)[0] + full, headers=dict(
            UA, **{'KALSHI-ACCESS-KEY': kid, 'KALSHI-ACCESS-TIMESTAMP': ts, 'KALSHI-ACCESS-SIGNATURE': sig,
                   'Accept': 'application/json'}))
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404) or i == tries - 1:
                raise
            time.sleep(backoff(e, i) if e.code == 429 else 2 * (i + 1))


def portfolio(creds):
    """The account's open positions: {ticker: dict(side, count, cost, fees)}. `count` is contracts held, `cost` what
    they cost (Kalshi's market exposure, before fees) and `fees` the fees paid on the market so far."""
    out, cursor = {}, ''
    while True:
        d = private_get('/portfolio/positions?limit=200&count_filter=position'
                        + (f'&cursor={urllib.parse.quote(cursor)}' if cursor else ''), creds)
        for m in d.get('market_positions') or []:
            n = _f(m.get('position_fp')) or 0
            if abs(n) < 1e-9:
                continue
            out[m['ticker']] = dict(side='YES' if n > 0 else 'NO', count=round(abs(n), 2),
                                    cost=round(_f(m.get('market_exposure_dollars')) or 0, 4),
                                    fees=round(_f(m.get('fees_paid_dollars')) or 0, 4))
        cursor = d.get('cursor')
        if not cursor or not d.get('market_positions'):
            return out


def sell_ladder(ticker, side):
    """Bids for `side` of a market, best first, as [(price, contracts)]. Selling NO hits the NO bids."""
    ob = get(f'{API}/markets/{urllib.parse.quote(ticker)}/orderbook').get('orderbook_fp') or {}
    key = 'no_dollars' if side == 'NO' else 'yes_dollars'
    return sorted(((float(p), float(q)) for p, q in ob.get(key) or []), reverse=True)
