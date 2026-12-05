"""Profit/loss chart for the brief: Polymarket's own P/L line, its biggest swings labelled with the positions behind them.

The line is `trade_pnl` from the Data API, the number polymarket.com plots under Profit/Loss. The API only records a
new value every few hours. To say what drove a swing, every position is rebuilt from the wallet's fills and the Data
API's price history and its P/L is compared across the same two moments. Over the last month the same rebuild also
fills in the line between two recorded values, so a stretch with no update doesn't show as flat.
"""
import bisect, datetime, json, os, re, time, urllib.parse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

DATA = 'https://data-api.polymarket.com/v2'
HOUR, DAY = 3600, 86400
PERIODS = [('1D', 'Past day', DAY), ('1W', 'Past week', 7 * DAY), ('1M', 'Past month', 30 * DAY),
           ('1Y', 'Past year', 365 * DAY), ('YTD', 'Year to date', None), ('ALL', 'All time', None)]
SWING = 0.08      # a swing is a run that reverses by less than this share of the period's range
QUIET = 0.04      # ... and it splits where the line holds flat for this share of the period (an hour at least)
MOVE_MIN = 0.04   # a swing smaller than this share of the period's range gets no note
MAX_NOTES = 5     # swings labelled per period
MAX_DRIVERS = 3   # positions named per swing
DRIVER_MIN = 0.05  # ... each at least this share of the swing
STALE = 3 * HOUR  # when the API's last recorded value is this old, the line carries on as a dashed estimate
TAIL_DRIVERS = 4  # positions named under the estimate's note, either way
FINE = 29 * DAY   # how far back the Data API's half-hourly prices reach, so the gaps between recorded values can be filled
FILL_STEPS = (1800, 3600, 7200, 21600, 43200)  # a filled gap gets a point every this many seconds: the finest step
FILL_POINTS = 200                              # ... that keeps the period under this many points (1W hourly, as the site)
FILL_MISS = (40, 0.25)  # a gap is filled only when the rebuild lands within $40, or 25% of its own range, of the next value
WORKERS = 8       # price histories fetched at once (the Data API took 16 without a 503 on 15 Nov; 3 was 5x slower)


def cents(p):
    return f'{p * 100:.1f}'.rstrip('0').rstrip('.') + '¢'


# ---- short market names for the chart's callouts --------------------------------------------------------
# labels.json maps a market question, without its deadline, to a hand-written name ("Supreme Court vacancy").
# A market it does not know gets a name from the rules below. Neither ever ends in "…".
LABELS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'labels.json')
NAME_MAX = 30  # characters a rule-made name may run to
MONTHS = (r'(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?'
          r'|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)')
DEADLINE = re.compile(rf'\s+(?:in|by|before|after|until|through|on)\s+(?:the\s+)?(?:end\s+of\s+)?'
                      rf'(?:{MONTHS}(?:\s+\d{{1,2}}(?:st|nd|rd|th)?)?(?:,?\s+\d{{4}})?|\d{{4}})$', re.I)
WORD = r'(?:(?<=\s)|^)'  # the start of a word, but not the tail of a hyphenated name ("Wan-an")
TIGHTER = [(r'\bPrime Minister\b', 'PM'), (r'\bUnited Arab Emirates\b', 'UAE'), (r'\bUnited States\b|\bU\.S\.(?=\s|$)', 'US'),
           (r'\bGulf Cooperation Council\b', 'GCC'), (r'\bmilitary clash\b', 'clash'), (WORD + r'be part of\b', 'in'),
           (WORD + r'be in\b', 'in'), (WORD + r'be (?:the )?next\b', 'next'),
           (WORD + r'(?:officially|formally|publicly)\s+', ''), (WORD + r'(?:the|a|an|his|her|their)\s+', '')]
PREPOSITION = re.compile(r'\s(?:of|in|as|by|against|after|from|to|with|on|for|through|over|at)\s')
DANGLING = {'a', 'an', 'and', 'as', 'at', 'be', 'by', 'for', 'from', 'in', 'next', 'of', 'on', 'or', 'the', 'to', 'with', 'x'}


def question(title):
    """A market's question without "?" or its deadline: every rung of a date ladder gives the same text."""
    s = re.sub(r'\s+', ' ', title).strip().rstrip('?').strip()
    while DEADLINE.search(s):
        s = DEADLINE.sub('', s)
    return s


def load_labels():
    try:
        with open(LABELS_FILE) as fh:
            return {question(k).lower(): v for k, v in json.load(fh).items()}
    except (OSError, ValueError) as e:
        print(f'  pnl: no labels.json, callout names come from the rules ({e})')
        return {}


def rule_name(title):
    """A short name worked out from the question itself, for a market labels.json does not cover."""
    s = re.sub(r'^Will\s+', '', question(title), flags=re.I)
    s = re.sub(r'^(.+?)\s+out\s+as\s+.+$', r'\1 out', s, flags=re.I)  # "X out as Secretary of Defense" -> "X out"
    for pattern, shorter in TIGHTER:
        s = re.sub(pattern, shorter, s, flags=re.I)
    s = re.sub(r'\s+', ' ', s).strip()
    won = re.match(r'^(.+?) (wins?) (.+)$', s)
    if len(s) > NAME_MAX and won:  # "X win <long object>": keep the object's last words, with its year if that fits
        head, words = f'{won[1]} {won[2]} ', won[3].split()
        tails = [' '.join(words[i:]) for i in range(len(words)) if words[i].lower() not in DANGLING]
        if re.fullmatch(r'\d{4}', words[0]):
            tails.insert(1, f'{words[0]} {words[-1]}')
        s = head + next((t for t in tails if len(head + t) <= NAME_MAX), words[-1])
    while len(s) > NAME_MAX:  # drop a trailing "of Germany", "against Iran", ...
        cuts = [c for c in PREPOSITION.finditer(s) if ' ' in s[:c.start()]]
        if not cuts:
            break
        s = s[:cuts[-1].start()]
    while len(s) > NAME_MAX and ' ' in s:
        s = s.rsplit(' ', 1)[0]
    words = s.split()
    while len(words) > 1 and words[-1].lower().strip(',;:') in DANGLING:
        words.pop()
    s = ' '.join(words).rstrip(',;:-')
    return s[:1].upper() + s[1:]


def retrying(get, url, tries=4):
    """The Data API sheds load with 503s; wait a little longer each time."""
    for n in range(tries):
        try:
            return get(url)
        except Exception:
            if n == tries - 1:
                raise
            time.sleep(1.5 * (n + 1))


def swings(vals, share=SWING):
    """Zigzag legs of a series: (start index, end index) pairs between turning points that reverse by the threshold."""
    if len(vals) < 2:
        return []
    thr = (max(vals) - min(vals)) * share
    if thr <= 0:
        return []
    lo = hi = 0
    pivots, up, ext = None, None, None
    for i, v in enumerate(vals):
        if pivots is None:  # until the first move of threshold size, track both extremes
            if v < vals[lo]: lo = i
            if v > vals[hi]: hi = i
            if vals[hi] - vals[lo] >= thr:
                first, ext = (lo, hi) if lo < hi else (hi, lo)
                pivots, up = [first], lo < hi
        elif up:
            if v > vals[ext]: ext = i
            elif vals[ext] - v >= thr: pivots.append(ext); up, ext = False, i
        else:
            if v < vals[ext]: ext = i
            elif v - vals[ext] >= thr: pivots.append(ext); up, ext = True, i
    if pivots is None:
        return []
    pivots.append(ext)
    return list(zip(pivots, pivots[1:]))


def moves(times, legs, span, share=QUIET):
    """Each zigzag leg split where the drawn line holds flat for a while, so a day that climbs in steps gets a note
    per step. The line holds each recorded value until the hour before the next one."""
    gap = max(HOUR, span * share)
    out = []
    for a, b in legs:
        s = a
        for i in range(a + 1, b):
            if times[i + 1] - HOUR - times[i] >= gap:
                out.append((s, i))
                s = i
        out.append((s, b))
    return out


class Book:
    """Every position the wallet has held: share count and cash over time, and a price for any moment. The tokens in
    `exclude` (a cross-venue pair's Polymarket legs) are kept apart: total() and drivers() leave them out and paired()
    is their P/L alone."""

    def __init__(self, get, pages, wallet, now, exclude=()):
        self.now = now
        self.exclude = set(exclude)
        self.labels = load_labels()
        self.pages = lambda url: retrying(pages, url, tries=6)
        act = self.pages(f'{DATA}/activity?user={wallet}&limit=500')
        self.events, self.meta = defaultdict(list), {}
        for a in sorted(act, key=lambda a: a['timestamp']):
            tok = a.get('token_id')
            if not tok:
                continue
            if a['type'] == 'TRADE':  # price x size, not usdc_size: trade P/L is before fees
                s = 1 if a['side'] == 'BUY' else -1
                self.events[tok].append((a['timestamp'], s * a['size'], -s * a['price'] * a['size'], 'trade'))
            elif a['type'] == 'REDEEM':
                self.events[tok].append((a['timestamp'], -a['size'], a['usdc_size'], 'redeem'))
            else:
                continue
            self.meta.setdefault(tok, a)
        self.prices = {}
        with ThreadPoolExecutor(WORKERS) as ex:
            for tok, series in ex.map(self._history, list(self.events)):
                self.prices[tok] = series

    def held(self, tok, t0, t1):
        """Whether the wallet held any of this token between t0 and t1."""
        h = 0.0
        for ts, dh, *_ in self.events[tok]:
            if ts > t1:
                break
            if ts >= t0 and (h > 1e-6 or dh > 0):
                return True
            h += dh
        return h > 1e-6

    def _history(self, tok):
        """Price points for one token from the Data API, whose marks the P/L snapshots use: half-hourly over the
        last month, 12-hourly before that. A resolved market's series ends with its payout."""
        first = self.events[tok][0][0]
        queries = []
        if first < self.now - 29 * DAY:
            queries.append('interval=max')
        if self.held(tok, self.now - 31 * DAY, self.now):
            queries.append('interval=1m&bucket_seconds=1800')
        pts = {}
        for q in queries:
            try:
                for x in self.pages(f'{DATA}/prices-history?token_id={tok}&{q}'):
                    pts[x['timestamp']] = x['price']
            except Exception as e:
                print(f"  pnl: no price history for {self.meta[tok]['title'][:40]} ({q}): {e}")
        return tok, sorted(pts.items())

    def price(self, tok, t):
        p = self.prices.get(tok)
        if not p:
            return None
        return p[max(bisect.bisect_right(p, (t, 9)) - 1, 0)][1]  # the bucket that starts at or before t

    def state(self, tok, t):
        """(shares, cash, price, P/L) of one token at time t."""
        h = c = 0.0
        for ts, dh, dc, _ in self.events[tok]:
            if ts > t:
                break
            h += dh; c += dc
        p = self.price(tok, t)
        return h, c, p, c + (h * p if abs(h) > 1e-6 and p is not None else 0.0)

    def total(self, t):
        """Every position's P/L together at time t, the pairs' legs left out."""
        return sum(self.state(tok, t)[3] for tok in self.events if tok not in self.exclude)

    def paired(self, t):
        """The pairs' Polymarket legs' P/L together at time t."""
        return sum(self.state(tok, t)[3] for tok in self.events if tok in self.exclude)

    def drivers(self, t0, t1):
        """Positions ranked by how much their P/L changed between t0 and t1, the pairs' legs left out."""
        out = []
        for tok, events in self.events.items():
            if tok in self.exclude:
                continue
            h0, _, p0, v0 = self.state(tok, t0)
            h1, _, p1, v1 = self.state(tok, t1)
            if abs(v1 - v0) < 0.005:
                continue
            a = self.meta[tok]
            p0, p1 = (p0 if h0 > 1e-6 else None), (p1 if h1 > 1e-6 else None)
            def fill(kind, side):  # average price of the window's buys (side 1), sells or redemptions (side -1)
                n = c = 0.0
                for ts, dh, dc, k in events:
                    if k == kind and t0 < ts <= t1 and dh * side > 0:
                        n += abs(dh); c += abs(dc)
                return c / n if n > 1e-9 else None
            # how it ended: what a redemption paid (100¢ won, 0¢ lost), else the price it sold at once all is gone
            paid = fill('redeem', -1)
            end = paid if paid is not None else fill('trade', -1) if p1 is None else None
            if p0 is None:
                buy = fill('trade', 1)
                move = (f"bought{' ' + cents(buy) if buy is not None else ''} → {cents(end)}" if end is not None
                        else f'new, now {cents(p1)}' if p1 is not None else 'bought and sold')
            else:
                move = f"{cents(p0)} → {cents(end) if end is not None else cents(p1) if p1 is not None else 'sold'}"
            known = self.labels.get(question(a['title']).lower())
            out.append(dict(d=v1 - v0, title=a['title'], side=a['outcome'], move=move,
                            short=known or rule_name(a['title']), by_rule=not known,
                            url=f"https://polymarket.com/event/{a['event_slug']}" if a.get('event_slug') else ''))
        return sorted(out, key=lambda r: -abs(r['d']))


def snapshots(points):
    """The hours on which the API recorded a new value: (time, P/L)."""
    out, block = [], None
    for x in points:
        if x['source_block'] != block:
            out.append((x['timestamp'], x['trade_pnl']))
            block = x['source_block']
    return out


def filled_gaps(total, snaps, since):
    """The gaps between recorded values that the positions fill in: {gap start: (gap end, the line's value at t)}.

    The API takes a snapshot only every few hours, at no fixed time: on 29-30 Nov at 12, 18, 19, 23, 02, 03, 10 and 13,
    and the line drawn straight from 03 to 10 hid a $180 swing. Inside a gap the line follows the rebuilt P/L from the
    value recorded at its start; whatever the rebuild misses at the next value is spread evenly across the gap, so the
    line still meets every recorded value. On 1-30 Nov the rebuild missed by $9 typically, but it can be far off when a
    snapshot itself is (23 Nov 11:00 said -$298 against -$63 rebuilt): such a gap keeps the plain line."""
    out = {}
    for (ta, va), (tb, vb) in zip(snaps, snaps[1:]):
        if ta < since:
            continue
        b0 = total(ta)
        miss = vb - va - (total(tb) - b0)
        seen = [total(t) for t in range(ta, tb + 1, FILL_STEPS[0])]
        if abs(miss) > max(FILL_MISS[0], FILL_MISS[1] * (max(seen) - min(seen))):
            continue
        out[ta] = (tb, lambda t, ta=ta, va=va, tb=tb, b0=b0, miss=miss: va + total(t) - b0 + miss * (t - ta) / (tb - ta))
    return out


def tail_note(book, tail):
    """The estimated stretch as one more note: its change, and the positions that moved most since, either way."""
    (ta, va), (tb, vb) = tail[0], tail[-1]
    d = vb - va
    shown = book.drivers(ta, tb)[:TAIL_DRIVERS]
    mid = min(tail[1:], key=lambda q: abs(q[0] - (ta + tb) / 2))  # pinned on the tail's middle hour: it wanders both ways
    return dict(t0=ta, t1=tb, d=d, drivers=shown, rest=d - sum(r['d'] for r in shown), rebuilt=d, est=True,
                at=mid[0], v=mid[1])


def without_pairs(points, book):
    """Polymarket's line less the pairs' Polymarket legs (Book.paired()): each recorded value less their P/L at the
    hour it was recorded, so the hours that repeat a value still repeat it. Before the first pair the line is as is."""
    off, block = 0.0, None
    for x in points:
        if x['source_block'] != block:
            block, off = x['source_block'], book.paired(x['timestamp'])
        x['trade_pnl'] -= off


def build(get, pages, wallet, now, exclude=()):
    """Chart data per period: the line, the headline change and the labelled swings. `exclude`: the tokens of the
    pairs' Polymarket legs, whose P/L the line leaves out (the pairs page has it)."""
    points = retrying(get, f'{DATA}/user-pnl?user={wallet}&interval=all&fidelity=1h')['data']['points']
    points = [x for x in points if x.get('trade_pnl') is not None]
    try:
        book = Book(get, pages, wallet, now, exclude)
    except Exception as e:  # the line still stands without the positions behind it
        print(f'  pnl: swings left unexplained ({type(e).__name__}: {e})' + ('; the pairs stay in the line' if exclude else ''))
        book = None
    pairs_out = bool(exclude and book)
    if pairs_out:
        without_pairs(points, book)
        print(f"  pnl: {len(book.exclude & set(book.events))} pair legs left out of the line, "
              f"{book.paired(now):+,.2f} of P/L now")
    first_t, last_t, last_v = points[0]['timestamp'], points[-1]['timestamp'], points[-1]['trade_pnl']
    snaps = snapshots(points)
    recorded, rec_v = snaps[-1]  # the API's last new value; the hourly points after it repeat it
    # Once that value is STALE the line carries on as an estimate, hour by hour to now: the last value, moved by what
    # every position has done since (the wallet's fills and the Data API's prices, as for the swings). On 1-15 Nov
    # that matched each step the API later recorded to $8 typically, $32 at most. Without the positions it is held.
    tail = None
    if now - recorded >= STALE:
        times = list(range(recorded, now, HOUR)) + [now]
        if book:
            at_rec = book.total(recorded)
            tail = [(t, rec_v + book.total(t) - at_rec) for t in times]
        else:
            tail = [(recorded, rec_v), (now, rec_v)]
    gaps = {}
    if book:
        memo = {}
        total = lambda t: memo[t] if t in memo else memo.setdefault(t, book.total(t))
        gaps = filled_gaps(total, snaps, now - FINE)
    jan1 = datetime.datetime(datetime.datetime.fromtimestamp(now).year, 1, 1).timestamp()
    out = []
    for key, label, span in PERIODS:
        start = jan1 if key == 'YTD' else first_t if span is None else last_t - span + HOUR
        if start <= first_t:  # the wallet is younger than the window: measured from zero, like the site
            start = first_t
        else:
            start = next(x['timestamp'] for x in points if x['timestamp'] >= start)
        fill = next((s for s in FILL_STEPS if (last_t - start) / s <= FILL_POINTS), FILL_STEPS[-1])
        # (shown from, value, recorded at, filled to the next point): the window's opening value, each value recorded
        # inside it and, inside a filled gap, a point every `fill` seconds
        inside = [s for s in snaps if s[0] <= start][-1:] + [s for s in snaps if s[0] > start]
        series = []
        for ta, va in inside:
            g = gaps.get(ta)
            if ta >= start:
                series.append((ta, va, ta, bool(g)))
            elif g and start < g[0]:  # the window opens inside a filled gap: on the filled line
                series.append((start, g[1](start), start, True))
            else:
                series.append((start, va, ta, False))
            if g:
                series += [(t, g[1](t), t, True) for t in range(ta - ta % fill + fill, g[0], fill) if t > start]
        base = 0.0 if start == first_t else series[0][1]
        notes = []
        vals = [s[1] for s in series]
        for a, b in moves([s[0] for s in series], swings(vals), last_t - start):
            d = series[b][1] - series[a][1]
            if abs(d) < MOVE_MIN * (max(vals) - min(vals)):
                continue
            # pinned on the step that carries the swing past its halfway mark: the middle of a filled stretch, or of
            # the hour a plain line ramps over
            step = next(i for i in range(a + 1, b + 1) if abs(series[i][1] - series[a][1]) >= abs(d) / 2)
            t0 = series[step - 1][0] if series[step - 1][3] else max(series[step - 1][0], series[step][0] - HOUR)
            note = dict(t0=series[a][0], t1=series[b][0], d=d, drivers=[], rest=None, rebuilt=None,
                        at=(t0 + series[step][0]) / 2, v=(series[step][1] + series[step - 1][1]) / 2 - base)
            if book:
                ranked = book.drivers(series[a][2], series[b][2])
                note['rebuilt'] = sum(r['d'] for r in ranked)
                note['drivers'] = [r for r in ranked if r['d'] * d > 0 and abs(r['d']) >= DRIVER_MIN * abs(d)][:MAX_DRIVERS]
                if abs(note['rebuilt'] - d) <= 0.35 * abs(d):  # else the rebuild is too far off to speak for the rest
                    note['rest'] = d - sum(r['d'] for r in note['drivers'])
            notes.append(note)
        notes = sorted(sorted(notes, key=lambda n: -abs(n['d']))[:MAX_NOTES], key=lambda n: n['t0'])
        tail_p = None
        if tail:
            inside = [(t, v) for t, v in tail if t >= start]
            ref = base if recorded >= start else inside[0][1]  # a window opening after the last value starts on the estimate
            tail_p = [(t, v - ref) for t, v in inside]
            if book and tail_p[-1][0] > tail_p[0][0]:
                notes.append(tail_note(book, tail_p))
        # outside the filled gaps a plateau-and-ramp line: each recorded value is held until the hour before the next
        # one; a stale last value isn't held, the tail takes over from it
        line = []
        for (t, v, _, filled), nxt in zip(series, series[1:] + [(last_t + HOUR, None, None, False)]):
            line.append((t, v - base))
            if not filled and nxt[0] - HOUR > t and not (tail and nxt[1] is None):
                line.append((nxt[0] - HOUR, v - base))
        fills = [(max(ta, start), tb) for ta, (tb, _) in sorted(gaps.items()) if tb > start]
        out.append(dict(key=key, label=label, t0=start, t1=tail[-1][0] if tail else last_t, change=last_v - base,
                        line=line, notes=notes, recorded=recorded, tail=tail_p, est=bool(tail and book), fills=fills,
                        pairs_out=pairs_out))
    return out


CSS = """
.pnl { background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; padding: 20px 20px 16px; display: grid; gap: 14px; min-width: 0; }
.pnl-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: start; gap: 10px 24px; }
.pnl h2 { margin: 0 0 2px; }
.pnl-pairs { font: 500 12.5px var(--body); color: var(--muted); margin-left: 8px; letter-spacing: 0; vertical-align: 2px; }
a.pnl-pairs { color: var(--accent); }
.pnl-v { font-family: var(--mono); font-size: 28px; font-weight: 500; letter-spacing: -.02em; }
.pnl-k { font-size: 13px; color: var(--muted); margin-left: 10px; }
.pnl-ctl { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px 14px; }
.pnl-status { font: 500 12px var(--mono); color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; cursor: default; }
.pnl-status:empty { display: none; }
.pnl-status.err { color: var(--down); }
.pnl-tabs { display: flex; gap: 2px; }
.pnl-tabs button { font: 600 12.5px var(--mono); color: var(--muted); background: none; border: 0; border-radius: 6px; padding: 5px 10px; cursor: pointer; }
.pnl-tabs button:hover { color: var(--ink); background: var(--surface-2); }
.pnl-tabs button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.pnl-tabs button[aria-selected="true"] { color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, transparent); }
.pnl-plot { position: relative; min-width: 0; }
.pnl-plot svg { display: block; width: 100%; overflow: visible; cursor: crosshair; touch-action: pan-y; }
.pnl-plot .grid { stroke: var(--rule); stroke-width: 1; }
.pnl-plot .zero { stroke: var(--faint); stroke-width: 1; }
.pnl-plot .tick { font: 11px var(--mono); fill: var(--muted); font-variant-numeric: tabular-nums; }
.pnl-plot .area { fill: var(--accent); opacity: .1; }
.pnl-plot .line { fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.pnl-plot .end { fill: var(--accent); stroke: var(--surface); stroke-width: 2; }
.pnl-plot .line.held { stroke-dasharray: 5 5; stroke-linecap: butt; opacity: .7; }
.pnl-plot .end.est { fill: var(--surface); stroke: var(--accent); }
.pnl-est { display: inline-block; white-space: nowrap; font: 500 13px var(--mono); margin-left: 10px; font-variant-numeric: tabular-nums; cursor: help; }
.pnl-tag { font-size: 12.5px; color: var(--muted); font-style: italic; }
.pnl-plot .stale text { font: 11.5px var(--body); fill: var(--muted); paint-order: stroke; stroke: var(--surface); stroke-width: 3px; stroke-linejoin: round; }
.pnl-plot .band { fill: var(--accent); opacity: 0; transition: opacity .12s; }
.pnl-plot .band.on { opacity: .1; }
.pnl-plot .leader { stroke: var(--faint); stroke-width: 1; }
.pnl-plot .badge { cursor: default; outline: none; }
.pnl-plot .badge circle { fill: var(--surface); stroke: var(--ink); stroke-width: 1.5; }
.pnl-plot .badge text { font: 600 11px var(--mono); fill: var(--ink); text-anchor: middle; }
.pnl-plot .badge.on circle, .pnl-plot .badge:focus-visible circle { fill: var(--ink); }
.pnl-plot .badge.on text, .pnl-plot .badge:focus-visible text { fill: var(--surface); }
.pnl-plot .callout text { paint-order: stroke; stroke: var(--surface); stroke-width: 3px; stroke-linejoin: round; }
.pnl-plot .callout .amt { font: 600 12px var(--mono); }
.pnl-plot .callout .amt.up { fill: var(--up); } .pnl-plot .callout .amt.down { fill: var(--down); }
.pnl-plot .callout .who { font: 11.5px var(--body); fill: var(--muted); }
.pnl-plot .cross { stroke: var(--muted); stroke-width: 1; }
.pnl-plot .dot { fill: var(--surface); stroke: var(--accent); stroke-width: 2; }
.pnl-plot .hover { visibility: hidden; }
.pnl-plot.on .hover { visibility: visible; }
.pnl-tip { position: absolute; z-index: 5; pointer-events: none; transform: translate(-50%, calc(-100% - 12px)); background: var(--surface); color: var(--ink); border: 1px solid var(--rule); border-radius: 6px; padding: 4px 8px; font: 12px/1.4 var(--mono); font-variant-numeric: tabular-nums; white-space: nowrap; box-shadow: 0 2px 8px rgb(0 0 0 / .12); }
.pnl-tip .t { color: var(--muted); margin-right: 8px; }
.pnl-tip b { font-weight: 600; }
.pnl-tip .held { color: var(--muted); margin-left: 8px; }
ol.pnl-notes { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 400px), 1fr)); gap: 0 28px; }
.pnl-notes li { display: grid; grid-template-columns: 22px minmax(0, 1fr); gap: 6px 10px; align-content: start; padding: 12px 8px; border-top: 1px solid var(--rule); }
.pnl-notes li.on { background: var(--surface-2); }
.pnl-notes li.pnl-none { display: block; color: var(--muted); font-size: 14px; }
.pnl-n { width: 20px; height: 20px; border-radius: 50%; border: 1.5px solid var(--ink); font: 600 11px/17px var(--mono); text-align: center; margin-top: 1px; }
.pnl-what { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; }
.pnl-what b { font: 600 15px var(--mono); font-variant-numeric: tabular-nums; }
.pnl-when { font-size: 12.5px; color: var(--muted); }
.pnl-why { grid-column: 2; display: grid; gap: 5px; font-size: 14px; min-width: 0; }
.pnl-drv { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 0 14px; align-items: baseline; }
.pnl-drv a { font-weight: 500; }
.pnl-drv .side { margin-left: 2px; }
.pnl-num { text-align: right; white-space: nowrap; }
.pnl-num b { font: 600 13.5px var(--mono); font-variant-numeric: tabular-nums; }
.pnl-px, .pnl-rest { font: 12.5px var(--mono); color: var(--muted); font-variant-numeric: tabular-nums; }
.pnl-px { display: block; }
@media (max-width: 820px) {
  .pnl { padding: 16px 14px 12px; }
}
@media (max-width: 560px) {
  .pnl-drv { grid-template-columns: minmax(0, 1fr); }
  .pnl-num { text-align: left; }
  .pnl-px { display: inline; margin-left: 8px; }
}
"""

JS = r"""
(() => {
  const root = document.getElementById('pnl');
  if (!root) return;
  let periods, byKey;
  const load = data => {
    periods = data;
    byKey = Object.fromEntries(periods.map(p => [p.key, p]));
    for (const p of periods) if (p.same) Object.assign(p, byKey[p.same], { key: p.key, label: p.label });
  };
  load(JSON.parse(document.getElementById('pnl-data').textContent));

  const NS = 'http://www.w3.org/2000/svg';
  const el = (tag, attrs, parent, text) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text != null) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  };
  const h = (tag, cls, parent, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  };
  const dtf = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Copenhagen', weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  const parts = t => {
    const o = {};
    for (const { type, value } of dtf.formatToParts(t * 1000)) o[type] = value;
    return { wd: o.weekday, d: +o.day, mon: o.month, y: +o.year, h: +o.hour % 24, hm: `${o.hour}:${o.minute}` };
  };
  const tone = x => Math.abs(x) < 0.005 ? 'flat' : x > 0 ? 'up' : 'down';
  const usd = (x, digits = 2) => {
    const s = '$' + Math.abs(x).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
    return Math.abs(x) < 0.005 ? s : (x > 0 ? '+' : '−') + s;
  };
  const range = (p, t0, t1) => {
    const a = parts(t0), b = parts(t1);
    if (p.t1 - p.t0 > 45 * 86400) return `${a.d} ${a.mon} – ${b.d} ${b.mon}`;
    if (a.d === b.d && a.mon === b.mon) return `${a.wd} ${a.d} ${a.mon}, ${a.hm}–${b.hm}`;
    return `${a.wd} ${a.d} ${a.mon} ${a.hm} – ${b.wd} ${b.d} ${b.mon} ${b.hm}`;
  };
  const clock = (t, ref) => {  // a time on the Copenhagen clock, with its day when that isn't ref's
    const a = parts(t), b = parts(ref);
    if (a.d === b.d && a.mon === b.mon) return a.hm;
    return ref - t < 6 * 86400 ? `${a.wd} ${a.hm}` : `${a.d} ${a.mon} ${a.hm}`;
  };
  // Polymarket's last recorded value, when the chart carries on past it with a dashed tail; else null.
  const heldFrom = p => p.tail ? p.recorded : null;
  const estNow = p => p.est && p.tail ? p.tail[p.tail.length - 1][1] : null;
  const niceStep = raw => {
    const k = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / k;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * k;
  };

  // Time ticks on the Copenhagen clock: hours for a day or two, days for a week, Mondays for a month, months beyond.
  function timeTicks(t0, t1, room) {
    let ticks = rawTicks(t0, t1, room);
    const each = Math.max(...ticks.map(k => k[1].length), 1) * 6.6 + 14;  // 11px mono label plus a gap
    while (ticks.length > 1 && ticks.length * each > room) ticks = ticks.filter((_, i) => i % 2 === 0);
    return ticks;
  }
  function rawTicks(t0, t1, room) {
    const span = t1 - t0, out = [];
    if (span <= 2.2 * 86400) {
      const step = room < 420 ? 6 : 3;
      for (let t = Math.ceil(t0 / 3600) * 3600; t <= t1; t += 3600) {
        const p = parts(t);
        if (p.h % step === 0) out.push([t, p.h === 0 ? `${p.wd} ${p.d}` : p.hm]);
      }
      return out;
    }
    let t = Math.ceil(t0 / 3600) * 3600;
    while (parts(t).h !== 0) t += 3600;
    const days = [];
    while (t <= t1) {
      days.push([t, parts(t)]);
      t += 86400;
      const hr = parts(t).h;  // daylight-saving change: stay on local midnight
      if (hr === 23) t += 3600; else if (hr === 1) t -= 3600;
    }
    if (span <= 10 * 86400) return days.map(([t, p]) => [t, `${p.wd} ${p.d}`]);
    if (span <= 62 * 86400) return days.filter(([, p]) => p.wd === 'Mon').map(([t, p]) => [t, `${p.d} ${p.mon}`]);
    return days.filter(([, p]) => p.d === 1).map(([t, p]) => [t, p.mon === 'Jan' ? `${p.y}` : p.mon]);
  }

  // Smooth line through the points without overshooting them (monotone cubic, as on polymarket.com).
  function smooth(pts) {
    const n = pts.length;
    if (n < 3) return 'M' + pts.map(p => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join('L');
    const d = [], m = new Array(n);
    for (let i = 0; i < n - 1; i++) d.push((pts[i + 1][1] - pts[i][1]) / Math.max(pts[i + 1][0] - pts[i][0], 1e-6));
    m[0] = d[0]; m[n - 1] = d[n - 2];
    for (let i = 1; i < n - 1; i++) m[i] = d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2;
    for (let i = 0; i < n - 1; i++) {
      if (d[i] === 0) { m[i] = m[i + 1] = 0; continue; }
      const a = m[i] / d[i], b = m[i + 1] / d[i], s = a * a + b * b;
      if (s > 9) { const k = 3 / Math.sqrt(s); m[i] = k * a * d[i]; m[i + 1] = k * b * d[i]; }
    }
    let path = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
    for (let i = 0; i < n - 1; i++) {
      const w = (pts[i + 1][0] - pts[i][0]) / 3;
      path += `C${(pts[i][0] + w).toFixed(1)},${(pts[i][1] + m[i] * w).toFixed(1)} ${(pts[i + 1][0] - w).toFixed(1)},${(pts[i + 1][1] - m[i + 1] * w).toFixed(1)} ${pts[i + 1][0].toFixed(1)},${pts[i + 1][1].toFixed(1)}`;
    }
    return path;
  }

  const fig = root.querySelector('.pnl-v'), lab = root.querySelector('.pnl-k');
  const est = root.querySelector('.pnl-est') || lab.insertAdjacentElement('afterend', h('span', 'pnl-est'));
  const tabs = [...root.querySelectorAll('.pnl-tabs button')];
  const plot = root.querySelector('.pnl-plot'), svg = plot.querySelector('svg'), tip = plot.querySelector('.pnl-tip');
  const list = root.querySelector('.pnl-notes');
  let cur = '1D', geom = null, lit = [];

  function light(i, on) {
    for (const e of lit[i] || []) e.classList.toggle('on', on);
  }

  function drawChart(p) {
    const W = Math.max(plot.clientWidth, 280), H = W < 560 ? 220 : 290;
    const m = { l: 58, r: 14, t: 8, b: 26 };
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.setAttribute('height', H);
    const held = heldFrom(p), tail = p.tail || [], now = estNow(p);
    svg.setAttribute('aria-label', `Profit and loss, ${p.label.toLowerCase()}: ${usd(p.change)}`
      + (held == null ? '' : `, as of Polymarket's last update at ${clock(held, p.t1)}`)
      + (now == null ? '' : `; about ${usd(now)} now, estimated from live prices`));
    svg.replaceChildren();
    const vs = p.line.concat(tail).map(q => q[1]);
    let lo = Math.min(0, ...vs), hi = Math.max(0, ...vs);
    if (hi - lo < 1) hi = lo + 1;
    const y0 = lo - (hi - lo) * 0.08, y1 = hi + (hi - lo) * (W < 560 ? 0.1 : 0.24);  // headroom for the callouts
    const x = t => m.l + (t - p.t0) / Math.max(p.t1 - p.t0, 1) * (W - m.l - m.r);
    const y = v => m.t + (y1 - v) / (y1 - y0) * (H - m.t - m.b);

    const step = niceStep((y1 - y0) / 5);
    for (let v = Math.ceil(y0 / step) * step; v <= y1; v += step) {
      const zero = Math.abs(v) < step / 1e6;
      el('line', { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), class: zero ? 'zero' : 'grid' }, svg);
      el('text', { x: m.l - 8, y: y(v) + 4, 'text-anchor': 'end', class: 'tick' }, svg,
        zero ? '$0' : (v > 0 ? '+$' : '−$') + Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: 2 }));
    }
    for (const [t, label] of timeTicks(p.t0, p.t1, W - m.l - m.r)) {
      const tx = x(t);
      el('text', { x: tx, y: H - 8, 'text-anchor': tx < m.l + 18 ? 'start' : tx > W - m.r - 18 ? 'end' : 'middle', class: 'tick' }, svg, label);
    }

    const pts = p.line.map(([t, v]) => [x(t), y(v)]);
    const d = smooth(pts), last = pts[pts.length - 1];
    // After Polymarket's last recorded value a dashed tail: the estimate from live prices, or the value held flat.
    const tpts = tail.map(([t, v]) => [x(t), y(v)]), hx = tpts.length ? tpts[0][0] : null;
    const trace = tpts.length ? pts.concat(tpts.slice(1)) : pts;  // all of the drawn line, to keep labels clear of it
    el('path', { d: `${d}L${last[0].toFixed(1)},${y(0).toFixed(1)}L${pts[0][0].toFixed(1)},${y(0).toFixed(1)}Z`, class: 'area' }, svg);
    const bands = p.notes.map(n => el('rect', { x: x(n.t0), y: m.t, width: Math.max(x(n.t1) - x(n.t0), 2), height: H - m.t - m.b, class: 'band' }, svg));
    el('path', { d, class: 'line' }, svg);
    if (tpts.length) el('path', { d: smooth(tpts), class: 'line held' }, svg);
    el('circle', { cx: last[0], cy: last[1], r: 4, class: 'end' }, svg);
    if (now != null) el('circle', { cx: tpts[tpts.length - 1][0], cy: tpts[tpts.length - 1][1], r: 4, class: 'end est' }, svg);

    // Height of the drawn line over a stretch of x, so a callout can sit clear of it.
    const lineSpan = (xa, xb) => {
      let mn = Infinity, mx = -Infinity;
      const see = v => { mn = Math.min(mn, v); mx = Math.max(mx, v); };
      for (let i = 0; i < trace.length; i++) {
        const [px, py] = trace[i];
        if (px >= xa && px <= xb) see(py);
        if (i && trace[i - 1][0] < xb && px > xa) {  // segment crossing an edge of the stretch
          const [qx, qy] = trace[i - 1];
          for (const e of [xa, xb]) if (e > qx && e < px) see(qy + (py - qy) * (e - qx) / (px - qx));
        }
      }
      return [mn, mx];
    };

    const lineAt = px => {
      for (let i = 1; i < trace.length; i++) if (trace[i][0] >= px) {
        const [qx, qy] = trace[i - 1], [rx, ry] = trace[i];
        return qy + (ry - qy) * (px - qx) / Math.max(rx - qx, 1e-6);
      }
      return trace[trace.length - 1][1];
    };
    // Badges sit on the line where their swing passes halfway; one that would cover an earlier badge slides along the line.
    const R = 9, spots = [];
    for (const n of p.notes) {
      let ax = x(n.at), ay = y(n.v);
      for (let k = 0; k < 12 && spots.some(s => Math.hypot(s[0] - ax, s[1] - ay) < 2 * R + 3); k++) {
        ax = Math.min(ax + 4, W - m.r); ay = lineAt(ax);
      }
      spots.push([ax, ay]);
    }
    const taken = spots.map(([ax, ay]) => ({ x0: ax - R, y0: ay - R, x1: ax + R, y1: ay + R }));
    const hits = b => taken.some(o => b.x0 < o.x1 + 5 && b.x1 > o.x0 - 5 && b.y0 < o.y1 + 4 && b.y1 > o.y0 - 4);
    const leaders = el('g', {}, svg), badges = el('g', {}, svg), callouts = el('g', {}, svg);
    if (hx != null) {
      // Says what the dashed tail is: over it when it fits, else ending at the chart's right edge.
      // A narrow chart gets the short wording.
      const g = el('g', { class: 'stale' }, svg), txt = el('text', {}, g), since = clock(held, p.t1), ht = 14;
      const words = p.est ? [`Estimated from live prices since ${since}`, `Estimate since ${since}`]
        : [`No update from Polymarket since ${since}`, `No update since ${since}`];
      let spot = null;
      for (const s of words) {
        txt.textContent = s;
        const w = txt.getComputedTextLength(), room = W - m.r - hx;
        const bx = Math.max(room >= w + 24 ? hx + (room - w) / 2 : W - 4 - w, m.l + 2);  // may use the right margin
        const [mn, mx] = lineSpan(bx - 4, bx + w + 4);
        spot = [mn - 8 - ht, mx + 8].map(by => ({ x0: bx, y0: by, x1: bx + w, y1: by + ht })).find(b =>
          b.y0 >= m.t && b.y1 <= H - m.b - 2 && !hits(b) && !(b.y1 > y(0) - 4 && b.y0 < y(0) + 4));
        if (spot) break;
      }
      if (spot) { txt.setAttribute('x', spot.x0); txt.setAttribute('y', spot.y0 + 11); taken.push(spot); } else g.remove();
    }
    lit = p.notes.map((n, i) => {
      const [ax, ay] = spots[i];
      const g = el('g', { class: 'badge', tabindex: 0, role: 'img', 'aria-label': `${n.est ? `${i + 1}, estimated since the last update` : `Swing ${i + 1}`}: ${usd(n.d)}, ${range(p, n.t0, n.t1)}` }, badges);
      el('circle', { cx: ax, cy: ay, r: R }, g);
      el('text', { x: ax, y: ay + 4 }, g, i + 1);
      g.addEventListener('pointerenter', () => light(i, true));
      g.addEventListener('pointerleave', () => light(i, false));
      g.addEventListener('focus', () => light(i, true));
      g.addEventListener('blur', () => light(i, false));
      return [g, bands[i]];
    });
    if (W >= 560) p.notes.forEach((n, i) => {
      // Callout: the swing's size and its biggest driver, at the free spot nearest the badge.
      const [ax, ay] = spots[i];
      const g = el('g', { class: 'callout' }, callouts);
      const amt = el('text', { class: 'amt ' + tone(n.d) }, g, (n.est ? '≈ ' : '') + usd(n.d, 0));
      const lead = n.drivers.find(r => r.d * n.d > 0);  // the estimate's drivers run both ways: name one with its sign
      const who = lead ? el('text', { class: 'who' }, g, lead.short) : null;
      const w = Math.max(amt.getComputedTextLength(), who ? who.getComputedTextLength() : 0), ht = who ? 30 : 15;
      let best = null;
      for (const bx of [ax - 14 - w, ax + 14, ax - w / 2, ax - 14 - w * 0.75, ax + 14 - w * 0.25]) {
        const [mn, mx] = lineSpan(bx - 4, bx + w + 4);
        for (const by of [ay - ht / 2, ay - 16 - ht, ay + 16, mn - 7 - ht, mx + 7, y(0) - 5 - ht, y(0) + 5, ay - 22 - 2 * ht, ay + 22 + ht]) {
          if (by + ht > mn - 7 && by < mx + 7) continue;  // would sit on the line
          if (by + ht > y(0) - 4 && by < y(0) + 4) continue;  // ... or on the zero line
          const b = { x0: bx, y0: by, x1: bx + w, y1: by + ht };
          if (b.x0 < m.l + 2 || b.x1 > W - m.r - 2 || b.y0 < m.t || b.y1 > H - m.b - 2 || hits(b)) continue;
          const cx = Math.min(Math.max(ax, b.x0), b.x1), cy = Math.min(Math.max(ay, b.y0), b.y1);
          const dist = Math.hypot(cx - ax, cy - ay);
          if (dist <= 110 && (!best || dist < best.dist)) best = { ...b, cx, cy, dist };
        }
      }
      if (!best) { g.remove(); return; }
      taken.push(best);
      amt.setAttribute('x', best.x0); amt.setAttribute('y', best.y0 + 11);
      if (who) { who.setAttribute('x', best.x0); who.setAttribute('y', best.y0 + 26); }
      if (best.dist > R + 6) {
        const k = (R + 2) / best.dist, e = 1 - 3 / best.dist;
        el('line', { x1: ax + (best.cx - ax) * k, y1: ay + (best.cy - ay) * k, x2: ax + (best.cx - ax) * e, y2: ay + (best.cy - ay) * e, class: 'leader' }, leaders);
      }
    });

    const hover = el('g', { class: 'hover' }, svg);
    const cross = el('line', { y1: m.t, y2: H - m.b, class: 'cross' }, hover), dot = el('circle', { r: 4, class: 'dot' }, hover);
    geom = { p, x, y, m, W, cross, dot };
  }

  function drawNotes(p) {
    list.replaceChildren();
    if (!p.notes.length) { h('li', 'pnl-none', list, 'No swing stands out in this period.'); return; }
    p.notes.forEach((n, i) => {
      const li = h('li', '', list);
      h('span', 'pnl-n', li, i + 1);
      const what = h('div', 'pnl-what', li);
      h('b', tone(n.d), what, (n.est ? '≈ ' : '') + usd(n.d));
      h('span', 'pnl-when', what, range(p, n.t0, n.t1));
      if (n.est) h('span', 'pnl-tag', what, 'estimated from live prices, since Polymarket\'s last update');
      const why = h('div', 'pnl-why', li);
      for (const r of n.drivers) {
        const row = h('div', 'pnl-drv', why), name = h('div', '', row), num = h('div', 'pnl-num', row);
        const a = h(r.url ? 'a' : 'span', '', name, r.title);
        if (r.url) a.href = r.url;
        name.append(' ');  // keeps the side chip on the title's last line
        h('span', 'side', name, r.side);
        h('b', tone(r.d), num, usd(r.d));
        h('span', 'pnl-px', num, r.move);
      }
      if (n.rest != null && n.drivers.length) h('div', 'pnl-rest', why, `Rest of the book ${usd(n.rest)}`);
      if (!n.drivers.length) h('div', 'pnl-rest', why, n.rest == null ? 'Positions behind it could not be rebuilt today.' : 'Spread across the book; no single position stands out.');
      li.addEventListener('pointerenter', () => light(i, true));
      li.addEventListener('pointerleave', () => light(i, false));
      lit[i].push(li);
    });
  }

  function render() {
    const p = byKey[cur];
    fig.textContent = usd(p.change);
    fig.className = 'pnl-v ' + tone(p.change);
    const held = heldFrom(p), now = estNow(p);
    lab.textContent = p.label + (held == null ? '' : `, as of ${clock(held, p.t1)}`);
    est.textContent = now == null ? '' : `≈ ${usd(now)} now`;
    est.className = 'pnl-est ' + (now == null ? '' : tone(now));
    est.title = now == null ? '' : `Estimated: Polymarket's last recorded P/L (${clock(held, p.t1)}), moved by what each position has `
      + 'done since at the latest prices. It has matched what Polymarket later recorded to about $8, $30-odd at worst.';
    tabs.forEach(b => { const on = b.dataset.k === cur; b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; });
    plot.classList.remove('on'); tip.hidden = true;
    drawChart(p);
    drawNotes(p);
  }

  // Crosshair: snaps to the half hour (the hour past two days) and reads the line there.
  function point(e) {
    const { p, x, y, m, W, cross, dot } = geom, r = svg.getBoundingClientRect();
    const px = (e.clientX - r.left) / r.width * W, snap = p.t1 - p.t0 <= 2.2 * 86400 ? 1800 : 3600;
    let t = p.t0 + (px - m.l) / (W - m.l - m.r) * (p.t1 - p.t0);
    t = Math.min(Math.max(Math.round(t / snap) * snap, p.t0), p.t1);
    const inTail = p.tail && t > p.tail[0][0], seq = inTail ? p.tail : p.line;
    let v = seq[0][1];
    for (let i = 1; i < seq.length && seq[i - 1][0] < t; i++) {  // straight between the line's points
      const [ta, va] = seq[i - 1], [tb, vb] = seq[i];
      v = tb <= t ? vb : va + (vb - va) * (t - ta) / (tb - ta);
    }
    const between = !inTail && (p.fills || []).some(([a, b]) => a < t && t < b);
    const cx = x(t), cy = y(v), c = parts(t);
    cross.setAttribute('x1', cx); cross.setAttribute('x2', cx);
    dot.setAttribute('cx', cx); dot.setAttribute('cy', cy);
    tip.replaceChildren();
    h('span', 't', tip, `${c.wd} ${c.d} ${c.mon} ${c.hm}`);
    h('b', tone(v), tip, (inTail && p.est ? '≈ ' : '') + usd(v));
    if (inTail) h('span', 'held', tip, p.est ? 'estimated' : `no update since ${clock(p.recorded, p.t1)}`);
    else if (between) h('span', 'held', tip, 'from prices, between updates');
    tip.style.left = Math.min(Math.max(cx, 70), W - 70) / W * r.width + 'px';
    tip.style.top = cy / svg.viewBox.baseVal.height * r.height + 'px';
    tip.hidden = false;
    plot.classList.add('on');
  }
  svg.addEventListener('pointermove', point);
  svg.addEventListener('pointerdown', point);
  svg.addEventListener('pointerleave', () => { plot.classList.remove('on'); tip.hidden = true; });

  tabs.forEach((b, i) => {
    b.addEventListener('click', () => { cur = b.dataset.k; render(); });
    b.addEventListener('keydown', e => {
      const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
      if (!step) return;
      const next = tabs[(i + step + tabs.length) % tabs.length];
      next.focus(); next.click();
    });
  });
  // ---- Refresh: build() from pnl.py, redone in the browser against the Data API (it allows any origin) ----
  const cfg = JSON.parse(document.getElementById('pnl-cfg').textContent);
  const DATA = 'https://data-api.polymarket.com/v2', HOUR = 3600, DAY = 86400;
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  async function get(url, tries = 4) {  // the Data API sheds load with 503s; wait a little longer each time
    for (let n = 0; ; n++) {
      try {
        const r = await fetch(url);
        if (!r.ok) throw new Error(`Polymarket answered ${r.status}`);
        return await r.json();
      } catch (e) {
        if (n >= tries - 1) throw e;
        await sleep(1500 * (n + 1));
      }
    }
  }
  async function pages(url) {
    const rows = [];
    let cursor = null;
    do {
      const d = await get(url + (cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''), 6);
      rows.push(...d.data);
      cursor = d.pagination && d.pagination.next_cursor;
    } while (cursor);
    return rows;
  }
  const cents = p => {  // as Python formats it: an exact tie (98.25) rounds to the even digit (98.2), not up
    const x = p * 100, tie = x * 4 % 4 === 1;
    return (tie ? x - 0.01 : x).toFixed(1).replace(/0+$/, '').replace(/\.$/, '') + '¢';
  };

  // Short callout names: labels.json first, else the rules from rule_name().
  const reDeadline = new RegExp(cfg.deadline, 'i'), reCut = new RegExp(cfg.preposition, 'g');
  const tighter = cfg.tighter.map(([p, s]) => [new RegExp(p, 'gi'), s]), dangling = new Set(cfg.dangling);
  const question = title => {
    let s = title.replace(/\s+/g, ' ').trim().replace(/\?+$/, '').trim();
    while (reDeadline.test(s)) s = s.replace(reDeadline, '');
    return s;
  };
  function ruleName(title) {
    let s = question(title).replace(/^Will\s+/i, '').replace(/^(.+?)\s+out\s+as\s+.+$/i, '$1 out');
    for (const [re, shorter] of tighter) s = s.replace(re, shorter);
    s = s.replace(/\s+/g, ' ').trim();
    const won = s.match(/^(.+?) (wins?) (.+)$/);
    if (s.length > cfg.nameMax && won) {
      const head = `${won[1]} ${won[2]} `, words = won[3].split(/\s+/).filter(Boolean), tails = [];
      words.forEach((w, i) => { if (!dangling.has(w.toLowerCase())) tails.push(words.slice(i).join(' ')); });
      if (/^\d{4}$/.test(words[0])) tails.splice(1, 0, `${words[0]} ${words[words.length - 1]}`);
      s = head + (tails.find(t => (head + t).length <= cfg.nameMax) ?? words[words.length - 1]);
    }
    while (s.length > cfg.nameMax) {
      const cuts = [...s.matchAll(reCut)].filter(c => s.slice(0, c.index).includes(' '));
      if (!cuts.length) break;
      s = s.slice(0, cuts[cuts.length - 1].index);
    }
    while (s.length > cfg.nameMax && s.includes(' ')) s = s.slice(0, s.lastIndexOf(' '));
    const words = s.split(/\s+/).filter(Boolean);
    while (words.length > 1 && dangling.has(words[words.length - 1].toLowerCase().replace(/^[,;:]+|[,;:]+$/g, ''))) words.pop();
    s = words.join(' ').replace(/[,;:-]+$/, '');
    return s.slice(0, 1).toUpperCase() + s.slice(1);
  }

  function swings(vals, share) {
    if (vals.length < 2) return [];
    const thr = (Math.max(...vals) - Math.min(...vals)) * share;
    if (thr <= 0) return [];
    let lo = 0, hi = 0, pivots = null, up = null, ext = null;
    vals.forEach((v, i) => {
      if (pivots === null) {
        if (v < vals[lo]) lo = i;
        if (v > vals[hi]) hi = i;
        if (vals[hi] - vals[lo] >= thr) { pivots = [Math.min(lo, hi)]; ext = Math.max(lo, hi); up = lo < hi; }
      } else if (up) {
        if (v > vals[ext]) ext = i;
        else if (vals[ext] - v >= thr) { pivots.push(ext); up = false; ext = i; }
      } else {
        if (v < vals[ext]) ext = i;
        else if (v - vals[ext] >= thr) { pivots.push(ext); up = true; ext = i; }
      }
    });
    if (pivots === null) return [];
    pivots.push(ext);
    return pivots.slice(1).map((b, i) => [pivots[i], b]);
  }
  function moves(times, legs, span, share) {  // each leg split where the drawn line holds flat for a while
    const gap = Math.max(HOUR, span * share), out = [];
    for (const [a, b] of legs) {
      let s = a;
      for (let i = a + 1; i < b; i++) if (times[i + 1] - HOUR - times[i] >= gap) { out.push([s, i]); s = i; }
      out.push([s, b]);
    }
    return out;
  }

  // Every position the wallet has held: share count and cash over time, and a price for any moment.
  async function makeBook(now, progress) {
    const act = await pages(`${DATA}/activity?user=${cfg.wallet}&limit=500`);
    const events = new Map(), meta = new Map();
    for (const a of act.slice().sort((x, y) => x.timestamp - y.timestamp)) {
      const tok = a.token_id;
      if (!tok) continue;
      let ev;
      if (a.type === 'TRADE') {  // price x size, not usdc_size: trade P/L is before fees
        const s = a.side === 'BUY' ? 1 : -1;
        ev = [a.timestamp, s * a.size, -s * a.price * a.size, 'trade'];
      } else if (a.type === 'REDEEM') ev = [a.timestamp, -a.size, a.usdc_size, 'redeem'];
      else continue;
      if (!events.has(tok)) events.set(tok, []);
      events.get(tok).push(ev);
      if (!meta.has(tok)) meta.set(tok, a);
    }
    const held = (tok, t0, t1) => {
      let h = 0;
      for (const [ts, dh] of events.get(tok)) {
        if (ts > t1) break;
        if (ts >= t0 && (h > 1e-6 || dh > 0)) return true;
        h += dh;
      }
      return h > 1e-6;
    };
    const prices = new Map(), toks = [...events.keys()];
    async function history(tok) {  // half-hourly over the last month, 12-hourly before that
      const qs = [], pts = new Map();
      if (events.get(tok)[0][0] < now - 29 * DAY) qs.push('interval=max');
      if (held(tok, now - 31 * DAY, now)) qs.push('interval=1m&bucket_seconds=1800');
      for (const q of qs) {
        try {
          for (const x of await pages(`${DATA}/prices-history?token_id=${tok}&${q}`)) pts.set(x.timestamp, x.price);
        } catch (e) {
          console.warn(`pnl: no price history for ${meta.get(tok).title} (${q}): ${e.message}`);
        }
      }
      prices.set(tok, [...pts].sort((a, b) => a[0] - b[0]));
    }
    let next = 0, done = 0;
    progress(0, toks.length);
    await Promise.all(Array.from({ length: cfg.workers }, async () => {
      while (next < toks.length) { await history(toks[next++]); progress(++done, toks.length); }
    }));
    const price = (tok, t) => {  // the bucket that starts at or before t
      const p = prices.get(tok);
      if (!p || !p.length) return null;
      let lo = 0, hi = p.length;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (p[mid][0] <= t) lo = mid + 1; else hi = mid; }
      return p[Math.max(lo - 1, 0)][1];
    };
    const state = (tok, t) => {
      let h = 0, c = 0;
      for (const [ts, dh, dc] of events.get(tok)) { if (ts > t) break; h += dh; c += dc; }
      const p = price(tok, t);
      return [h, p, c + (Math.abs(h) > 1e-6 && p != null ? h * p : 0)];
    };
    // all positions' P/L, the pairs' Polymarket legs (cfg.exclude) left out; paired: theirs alone
    const ex = new Set(cfg.exclude || []);
    const sum = (t, pairs) => { let s = 0; for (const tok of events.keys()) if (ex.has(tok) === pairs) s += state(tok, t)[2]; return s; };
    const total = t => sum(t, false), paired = t => sum(t, true);
    return { total, paired, ex, drivers(t0, t1) {  // positions ranked by how much their P/L changed between t0 and t1
      const out = [];
      for (const [tok, evs] of events) {
        if (ex.has(tok)) continue;
        let [h0, p0, v0] = state(tok, t0), [h1, p1, v1] = state(tok, t1);
        if (Math.abs(v1 - v0) < 0.005) continue;
        const a = meta.get(tok);
        p0 = h0 > 1e-6 ? p0 : null; p1 = h1 > 1e-6 ? p1 : null;
        const fill = (kind, side) => {  // average price of the window's buys (side 1), sells or redemptions (side -1)
          let n = 0, c = 0;
          for (const [ts, dh, dc, k] of evs) if (k === kind && t0 < ts && ts <= t1 && dh * side > 0) { n += Math.abs(dh); c += Math.abs(dc); }
          return n > 1e-9 ? c / n : null;
        };
        // how it ended: what a redemption paid (100¢ won, 0¢ lost), else the price it sold at once all is gone
        const paid = fill('redeem', -1), end = paid != null ? paid : p1 == null ? fill('trade', -1) : null;
        let move;
        if (p0 == null) {
          const buy = fill('trade', 1);
          move = end != null ? `bought${buy != null ? ' ' + cents(buy) : ''} → ${cents(end)}` : p1 != null ? `new, now ${cents(p1)}` : 'bought and sold';
        } else move = `${cents(p0)} → ${end != null ? cents(end) : p1 != null ? cents(p1) : 'sold'}`;
        out.push({ d: v1 - v0, title: a.title, side: a.outcome, move, short: cfg.labels[question(a.title).toLowerCase()] || ruleName(a.title),
                   url: a.event_slug ? `https://polymarket.com/event/${a.event_slug}` : '' });
      }
      return out.sort((x, y) => Math.abs(y.d) - Math.abs(x.d));
    } };
  }

  function tailNote(book, tail) {  // the estimated stretch as one more note, with what moved most since, either way
    const [ta, va] = tail[0], [tb, vb] = tail[tail.length - 1], d = vb - va;
    const shown = book.drivers(ta, tb).slice(0, cfg.tailDrivers);
    const mid = tail.slice(1).reduce((b, q) => Math.abs(q[0] - (ta + tb) / 2) < Math.abs(b[0] - (ta + tb) / 2) ? q : b);
    return { t0: ta, t1: tb, d, drivers: shown, rest: d - shown.reduce((s, r) => s + r.d, 0), est: true, at: mid[0], v: mid[1] };
  }

  async function build(progress) {
    const now = Math.floor(Date.now() / 1000);
    const [res, book] = await Promise.all([
      get(`${DATA}/user-pnl?user=${cfg.wallet}&interval=all&fidelity=1h`),
      makeBook(now, progress).catch(e => { console.warn(`pnl: swings left unexplained (${e.message})`); return null; }),
    ]);
    const points = res.data.points.filter(x => x.trade_pnl != null);
    // without_pairs(): each recorded value less the pairs' legs' P/L at the hour it was recorded
    const pairsOut = !!(book && (cfg.exclude || []).length);
    if (pairsOut) {
      let off = 0, blk = {};
      for (const x of points) { if (x.source_block !== blk) { blk = x.source_block; off = book.paired(x.timestamp); } x.trade_pnl -= off; }
    }
    const tag = document.querySelector('#pnl .pnl-pairs');
    if (tag && !pairsOut) { tag.removeAttribute('href'); tag.textContent = 'Pairs included'; tag.title = "The rebuild of the pairs' legs failed, so their P/L is still in the line"; }
    const firstT = points[0].timestamp, lastT = points[points.length - 1].timestamp, lastV = points[points.length - 1].trade_pnl;
    const snaps = [];  // the hours on which the API recorded a new value
    let block = {};
    for (const x of points) if (x.source_block !== block) { snaps.push([x.timestamp, x.trade_pnl]); block = x.source_block; }
    const [recT, recV] = snaps[snaps.length - 1];
    let tail = null;  // as in build(): once the last recorded value is stale, an estimate to now (or the value held)
    if (now - recT >= cfg.stale) {
      const times = [];
      for (let t = recT; t < now; t += HOUR) times.push(t);
      times.push(now);
      if (book) { const atRec = book.total(recT); tail = times.map(t => [t, recV + book.total(t) - atRec]); }
      else tail = [[recT, recV], [now, recV]];
    }
    const gaps = new Map();  // filled_gaps(): gap start -> [gap end, the line's value at t]
    if (book) {
      const memo = new Map(), total = t => { if (!memo.has(t)) memo.set(t, book.total(t)); return memo.get(t); };
      for (let i = 0; i + 1 < snaps.length; i++) {
        const [ta, va] = snaps[i], [tb, vb] = snaps[i + 1];
        if (ta < now - cfg.fine) continue;
        const b0 = total(ta), miss = vb - va - (total(tb) - b0), seen = [];
        for (let t = ta; t <= tb; t += cfg.fillSteps[0]) seen.push(total(t));
        if (Math.abs(miss) > Math.max(cfg.fillMiss[0], cfg.fillMiss[1] * (Math.max(...seen) - Math.min(...seen)))) continue;
        gaps.set(ta, [tb, t => va + total(t) - b0 + miss * (t - ta) / (tb - ta)]);
      }
    }
    const jan1 = Date.UTC(parts(now).y, 0, 1) / 1000 - HOUR;  // midnight in Copenhagen, which is on CET in January
    const out = cfg.periods.map(([key, label, span]) => {
      let start = key === 'YTD' ? jan1 : span == null ? firstT : lastT - span + HOUR;
      if (start <= firstT) start = firstT;  // the wallet is younger than the window: measured from zero
      else start = points.find(x => x.timestamp >= start).timestamp;
      const fill = cfg.fillSteps.find(s => (lastT - start) / s <= cfg.fillPoints) ?? cfg.fillSteps[cfg.fillSteps.length - 1];
      // [shown from, value, recorded at, filled to the next point]: the opening value, each recorded value, filled gaps
      const inside = [snaps.filter(s => s[0] <= start).pop(), ...snaps.filter(([t]) => t > start)], series = [];
      for (const [ta, va] of inside) {
        const g = gaps.get(ta);
        if (ta >= start) series.push([ta, va, ta, !!g]);
        else if (g && start < g[0]) series.push([start, g[1](start), start, true]);
        else series.push([start, va, ta, false]);
        if (g) for (let t = ta - ta % fill + fill; t < g[0]; t += fill) if (t > start) series.push([t, g[1](t), t, true]);
      }
      const base = start === firstT ? 0 : series[0][1];
      const vals = series.map(s => s[1]), floor = cfg.moveMin * (Math.max(...vals) - Math.min(...vals));
      let notes = moves(series.map(s => s[0]), swings(vals, cfg.swing), lastT - start, cfg.quiet).flatMap(([a, b]) => {
        const d = series[b][1] - series[a][1];
        if (Math.abs(d) < floor) return [];
        let step = a + 1;  // pinned on the step that carries the swing past its halfway mark
        while (step < b && Math.abs(series[step][1] - series[a][1]) < Math.abs(d) / 2) step++;
        const t0 = series[step - 1][3] ? series[step - 1][0] : Math.max(series[step - 1][0], series[step][0] - HOUR);
        const note = { t0: series[a][0], t1: series[b][0], d, drivers: [], rest: null,
                       at: (t0 + series[step][0]) / 2, v: (series[step][1] + series[step - 1][1]) / 2 - base };
        if (book) {
          const ranked = book.drivers(series[a][2], series[b][2]), rebuilt = ranked.reduce((s, r) => s + r.d, 0);
          note.drivers = ranked.filter(r => r.d * d > 0 && Math.abs(r.d) >= cfg.driverMin * Math.abs(d)).slice(0, cfg.maxDrivers);
          if (Math.abs(rebuilt - d) <= 0.35 * Math.abs(d)) note.rest = d - note.drivers.reduce((s, r) => s + r.d, 0);
        }
        return [note];
      });
      notes = notes.sort((x, y) => Math.abs(y.d) - Math.abs(x.d)).slice(0, cfg.maxNotes).sort((x, y) => x.t0 - y.t0);
      let tailP = null;
      if (tail) {
        const inside = tail.filter(([t]) => t >= start), ref = recT >= start ? base : inside[0][1];
        tailP = inside.map(([t, v]) => [t, v - ref]);
        if (book && tailP[tailP.length - 1][0] > tailP[0][0]) notes.push(tailNote(book, tailP));
      }
      const line = [];  // outside filled gaps plateau-and-ramp: each value held until the hour before the next, a stale last one not
      series.forEach(([t, v, , filled], i) => {
        const nxt = i + 1 < series.length ? series[i + 1][0] : lastT + HOUR;
        line.push([t, v - base]);
        if (!filled && nxt - HOUR > t && !(tail && i === series.length - 1)) line.push([nxt - HOUR, v - base]);
      });
      const fills = [...gaps].sort((x, y) => x[0] - y[0]).filter(([, [tb]]) => tb > start).map(([ta, [tb]]) => [Math.max(ta, start), tb]);
      return { key, label, t0: start, t1: tail ? tail[tail.length - 1][0] : lastT, recorded: recT, change: lastV - base,
               line, notes, tail: tailP, est: !!(tail && book), fills };
    });
    return { periods: out, explained: !!book };
  }

  // The page's Refresh (the hunt's button in the top menu) redraws this card too, alongside the prices. A line in the
  // card's head says how far it has got, then when it was redrawn.
  const status = root.querySelector('.pnl-status') || root.querySelector('.pnl-ctl').insertAdjacentElement('afterbegin', h('span', 'pnl-status'));
  let busy = false;
  async function refresh() {
    if (busy) return;
    busy = true;
    status.className = 'pnl-status'; status.textContent = 'Updating…'; status.title = '';
    try {
      const { periods: fresh, explained } = await build((n, of) => { status.textContent = `Updating… ${n}/${of}`; });
      load(fresh);
      render();
      const t = new Date().toLocaleTimeString('en-GB', { timeZone: 'Europe/Copenhagen', hour: '2-digit', minute: '2-digit' });
      status.textContent = `Live at ${t}`;
      status.title = `Redrawn from Polymarket at ${t}` + (explained ? '.' : ', but the positions behind the swings could not be rebuilt.');
    } catch (e) {
      status.className = 'pnl-status err'; status.textContent = "Couldn't update";
      status.title = `Couldn't redraw the chart: ${e.message}. Refresh to try again.`;
    } finally {
      busy = false;
    }
  }
  document.addEventListener('click', e => { if (e.target instanceof Element && e.target.closest('#hunt-refresh')) refresh(); });

  let width = 0;
  new ResizeObserver(() => { if (plot.clientWidth !== width) { width = plot.clientWidth; render(); } }).observe(plot);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(render);  // callouts are measured in the page's fonts
})();
"""


def section(get, pages, wallet, now, exclude=()):
    """The Profit/Loss card: period tabs, the annotated chart and the list of swings under it. `exclude`: the pairs'
    Polymarket legs, left out."""
    return render(build(get, pages, wallet, now, exclude), wallet, exclude)


def refresh_config(wallet, exclude=()):
    """What the menu's Refresh needs to redo build() in the browser: the same constants, rules and names."""
    return dict(wallet=wallet, exclude=sorted(exclude), periods=PERIODS, swing=SWING, quiet=QUIET, moveMin=MOVE_MIN, maxNotes=MAX_NOTES, maxDrivers=MAX_DRIVERS,
                driverMin=DRIVER_MIN, stale=STALE, tailDrivers=TAIL_DRIVERS, workers=WORKERS, fine=FINE, fillSteps=FILL_STEPS,
                fillPoints=FILL_POINTS, fillMiss=FILL_MISS, nameMax=NAME_MAX, dangling=sorted(DANGLING), deadline=DEADLINE.pattern,
                tighter=TIGHTER, preposition=PREPOSITION.pattern, labels=load_labels())


def as_json(x):
    return json.dumps(x, separators=(",", ":")).replace("<", chr(92) + "u003c")


def render(periods, wallet, exclude=()):
    whole = periods[-1]
    data = []
    for p in periods:
        if p is not whole and (p['t0'], p['change']) == (whole['t0'], whole['change']):
            data.append(dict(key=p['key'], label=p['label'], same=whole['key']))  # the wallet is younger than this window
            continue
        data.append(dict(key=p['key'], label=p['label'], t0=p['t0'], t1=p['t1'], recorded=p['recorded'], change=round(p['change'], 2),
                         line=[[t, round(v, 2)] for t, v in p['line']], est=p['est'], fills=p['fills'],
                         tail=None if p['tail'] is None else [[t, round(v, 2)] for t, v in p['tail']],
                         notes=[dict(t0=n['t0'], t1=n['t1'], at=n['at'], v=round(n['v'], 2), d=round(n['d'], 2),
                                     rest=None if n['rest'] is None else round(n['rest'], 2), est=bool(n.get('est')),
                                     drivers=[{k: round(v, 2) if k == 'd' else v for k, v in r.items() if k != 'by_rule'}
                                              for r in n['drivers']]) for n in p['notes']]))
    when = lambda t, f='%a %d %b %H:%M': f'{datetime.datetime.fromtimestamp(t):{f}}'
    for p in periods:
        print(f"  pnl {p['key']:3} {p['change']:+,.2f}" + ''.join(
            f"; {n['d']:+,.0f} {when(n['t0'], '%d %b %H:%M')}–{when(n['t1'], '%d %b %H:%M')}"
            + (f" ({n['drivers'][0]['title'][:38]} {n['drivers'][0]['side']} {n['drivers'][0]['d']:+,.0f})" if n['drivers'] else '')
            for n in (p['notes'] if 'same' not in data[periods.index(p)] else [])))
    if whole['tail']:
        (_, v0), (t1, v1) = whole['tail'][0], whole['tail'][-1]
        print(f"  pnl: Polymarket's P/L last recorded {when(whole['recorded'])}, {(t1 - whole['recorded']) / HOUR:.0f} h before "
              + (f"{when(t1, '%H:%M')}; estimated since {v1 - v0:+,.2f}, now {v1:,.2f}" if whole['est'] else 'the chart ends; held flat'))
    for title, short in sorted({(n['drivers'][0]['title'], n['drivers'][0]['short']) for p in periods for n in p['notes']
                                if n['drivers'] and n['drivers'][0]['by_rule']}):
        print(f'  pnl: callout "{short}" was made by rule; add a name for "{question(title)}" to labels.json to change it')
    tabs = ''.join(f'<button type="button" role="tab" data-k="{p["key"]}" aria-selected="{"true" if p["key"] == "1D" else "false"}">'
                   f'{p["key"]}</button>' for p in periods)
    refresh = '<span class="pnl-status" aria-live="polite"></span>'  # filled when the menu's Refresh redraws the card
    # the pairs' legs are out of the line; the pairs page has their P/L (with the Kalshi legs)
    pairs = (f'<a class="pnl-pairs" href="/pairs/#pairs-pnl" title="Polymarket\'s P/L less the {len(exclude)} Polymarket '
             'positions hedged on Kalshi; the pairs page has the pairs\' own P/L, both venues">Pairs left out →</a>'
             if exclude and whole.get('pairs_out') else
             '<span class="pnl-pairs" title="The rebuild of the pairs\' legs failed, so their P/L is still in the line">'
             'Pairs included</span>' if exclude else '')
    return (f'<section class="pnl" id="pnl" aria-label="Profit and loss">'
            f'<div class="pnl-head"><div><h2>Profit/Loss {pairs}</h2><span class="pnl-v"></span><span class="pnl-k"></span><span class="pnl-est"></span></div>'
            f'<div class="pnl-ctl">{refresh}<div class="pnl-tabs" role="tablist" aria-label="Period">{tabs}</div></div></div>'
            '<div class="pnl-plot"><svg role="img"></svg><div class="pnl-tip" hidden></div></div>'
            '<ol class="pnl-notes"></ol>'
            f'<script type="application/json" id="pnl-data">{as_json(data)}</script>'
            f'<script type="application/json" id="pnl-cfg">{as_json(refresh_config(wallet, exclude))}</script>'
            f'<style>{CSS}</style><script>{JS}</script></section>')


if __name__ == '__main__':  # print the swings, to check them against the site
    import os, urllib.request
    os.environ['TZ'] = 'Europe/Copenhagen'; time.tzset()

    def get(url, timeout=30):
        return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=timeout))

    def pages(url):
        rows, cursor = [], None
        while True:
            d = get(url + (f'&cursor={urllib.parse.quote(cursor)}' if cursor else ''))
            rows += d['data']
            cursor = d['pagination'].get('next_cursor')
            if not cursor:
                return rows

    when = lambda t: f'{datetime.datetime.fromtimestamp(t):%a %d %b %H:%M}'
    for p in build(get, pages, '0x9d4a9ff98bdce01ff8081362f676749db0c85887', int(time.time())):
        print(f"{p['key']:4} {when(p['t0'])} to {when(p['t1'])}  {p['change']:+,.2f}  ({len(p['line'])} line points, "
              f"last recorded {when(p['recorded'])})")
        for n in p['notes']:
            print(f"   {when(n['t0'])} to {when(n['t1'])}  {n['d']:+9.2f}  rebuilt {n['rebuilt'] or 0:+9.2f}")
            for r in n['drivers']:
                print(f"        {r['d']:+9.2f}  {r['title'][:60]} {r['side']}  {r['move']}")
