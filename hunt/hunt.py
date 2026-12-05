#!/usr/bin/env python3
"""Mispricing hunt: a book of Polymarket picks with my fair values, repriced every morning.

The book (picks, fair values, reasons, notes) is carried from run to run in hunt/work/state.json.
`build` publishes it with the site as site/hunt/state.json, and the next run's `pull` reads it back
from the live site, so the cloud routine needs no git push. The repo copy hunt/seed.json is the fallback.

    python3 hunt/hunt.py pull                 # load the book (live site, else seed), apply hunt/updates.json; new day: last ask becomes "previous"
    python3 hunt/hunt.py scan                 # reprice every pick, sweep, print the worklist, write the review batches
    python3 hunt/hunt.py list                 # the book, with ids and returns
    python3 hunt/hunt.py show <id>            # one pick plus its market rules
    python3 hunt/hunt.py peek <event id|slug|url>  # a candidate event: its open markets, prices and rules
    python3 hunt/hunt.py set <id> [--fair F] [--why W] [--name N] [--tag T]
    python3 hunt/hunt.py drop <id> --reason R
    python3 hunt/hunt.py add <event id|slug|url> "<words from the question>|<market id>" --side NO --fair F --why W [--name N] [--tag T]
    python3 hunt/hunt.py note "<one line on what changed>"
    python3 hunt/hunt.py ingest               # full review: read the subagents' fair values, print MISSING/FLAG/BOOK DIFF, write the deep checks
    python3 hunt/hunt.py verify               # deep checks: read their fair values, print ADD/NO EDGE/BOOK SET/BOOK KEEP/UNCHECKED
    python3 hunt/hunt.py smart                # smart-money share from top holders and leaderboard PnL
    python3 hunt/hunt.py kpeek <K:ticker> [--pid <id>]  # a Kalshi market: rules, live prices, its Polymarket twin (or related market), its review
    python3 hunt/hunt.py kset <K:ticker> --fair F --twin same|wider|narrower|either|exclusive|different --why W   # confirm a Kalshi review
    python3 hunt/hunt.py kset <K:ticker> --reject W                                             # ... or set it aside
    python3 hunt/hunt.py kcheck [--gap 0.03] [--max 40]   # the pairs whose rules to check today (after ingest)
    python3 hunt/hunt.py kset <K:ticker> --twin same|wider|narrower|either|exclusive|different --why W   # ... confirm the twin's rules only
    python3 hunt/hunt.py kset <K:ticker> --pid <id> --rel same|wider|narrower|either|exclusive|different --why W   # ... a related market's rules
    python3 hunt/hunt.py kset <K:ticker> --pid <id> --reject W                      # ... or set that pair aside
    python3 hunt/hunt.py pair <ticker> <Polymarket market id> --rel same|wider|narrower|either|exclusive --why W  # a Kalshi position hedges a held one (one leg)
    python3 hunt/hunt.py pair <ticker> [<Polymarket market id>] --drop                          # ... or forget that leg, or the pair
    python3 hunt/hunt.py build                # write the brief's hunt section (hunt/work/section.html) and site/hunt/*.json

Return = fair / ask - 1, held to resolution, plus Polymarket's 3.25% APR holding reward where the market pays it.
The book is ranked by that return as a yearly rate, return * 365 / days (days at least 14), so a small edge that
resolves in weeks beats a big one that takes years.

The wallet's open positions are part of the book too. `scan` marks picks the wallet holds and adds any held market
that is missing, with no fair value yet (it prints FAIR NEEDED; set one with `set`). For a held position the page
shows "hold vs sell": fair / sell price - 1 plus the reward, i.e. what holding to resolution should earn over selling
now. The sell price is the average over the bids from the best one down to SELL_DEPTH below it, for as many of the
held shares as they take (sell_fill); shares beyond them can't be sold near the price and are left out. Held positions are never auto-dropped; they leave the book when sold, unless they are also hunt picks.

Full review: every candidate market (about 3,300 in 1,400 events) is researched every day, not only new ones. `scan`
splits them into hunt/work/batches/bNNN.json, with the series history of recurring events: small focus batches first
(events where research can change the book today: in the book, new, moved, or decided within two weeks; review_focus),
then large light ones, each nearest end first. The routine gives each batch to a research subagent, which writes its
probability of YES per market (and, where the market is decided well before its end date, the expected day) to
hunt/work/reviews/bNNN.json; `ingest` reads those into the book's `reviews` (kept for the next day, with the mid, so the
next review can look only at news and moves since), lists the markets where either side clears the main list's bars
at today's prices (FLAG) and the picks a review disagrees with (BOOK DIFF), and writes their events to
hunt/work/checks/cNNN.json for deep checks: research subagents that look again, carefully, and write
hunt/work/checked/cNNN.json. `verify` reads those and prints the FLAG markets that still clear the bars (ADD) and the
picks to reprice (BOOK SET). The routine looks at each ADD's live prices before it `add`s it.

Each pick keeps its history (p['hist'], see log_fair): when it entered the book, at what ask and fair value, and every
change of fair value since. When a pick resolves, `build` fetches its trail (the wallet's trades and redemptions, and
the price of our side) and the Resolved section tells the bet's story from entry to payout, one card per bet.

Kalshi (hunt/kalshi.py, since 22 Nov 2026): `scan` also sweeps Kalshi's open markets. Its candidates (id "K:<ticker>") go
into the same review batches, each next to the Polymarket market that asks about the same thing (its twin) where
there is one; the reviewer prices them like the rest and says how the twin's rules compare. `ingest` prints KFLAG lines
(a Kalshi side clears the main list's bars after Kalshi's fee) and PAIR lines (Kalshi plus Polymarket legs that pay at
least $1 whatever happens, for less than $1). The routine checks those with `kpeek` and confirms or rejects them with
`kset`; `build` shows the Kalshi part (tab "Kalshi") at Kalshi's prices then. Kalshi picks are not in the book: the
wallet is on Polymarket, so they carry no positions, smart money or history.

Related markets (since 5 Dec 2026): besides its twin, a Kalshi market can pair with other Polymarket markets on the same
subject (kalshi.related(): event titles that share most of their topic, end dates within a week, at most three), such
as one bucket of a Polymarket count ladder against a Kalshi threshold. The reviewer says how each compares ("related"
in its result); two more relations pair there: "either" (one of the two YES always comes true: YES + YES) and
"exclusive" (the two YES can't both come true: NO + NO). A related market's pair counts only once the routine has
checked its rules (`kset --pid`); /pairs/ and the pair bot key each pair by pair_key().

Pairs you hold (since 3 Dec 2026): `scan` and `build` read the account's open Kalshi positions with a read-only API key
(kalshi.credentials(): KALSHI_KEY_ID and KALSHI_PRIVATE_KEY, or ~/.config/kalshi/private-key.pem) and match each one to
the held Polymarket positions it hedges (st['pairs'], see sync_kalshi): one or more legs, its twin and related markets
whose reviewed rules make the two held sides pay at least $1 together are paired automatically (PAIR NEW); any other
Kalshi position prints KALSHI UNPAIRED, for the routine to check and record with `pair`. A paired Polymarket position
is judged as the pair (pair_econ, pair_advice), the Kalshi contracts shared pro rata among its legs: its Rec and
hold-vs-sell figures compare what both sides sell for now with the $1 a pair is sure to pay, whatever the leg's own
fair value says.
Only the standard library is used.
"""
import argparse, bisect, copy, datetime, glob, gzip, html, json, os, re, shutil, sys, threading, time, urllib.error, urllib.parse, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # also when hunt.py is loaded through importlib
import kalshi  # hunt/kalshi.py, next to this file

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WORK = os.path.join(HERE, 'work')
STATE = os.path.join(WORK, 'state.json')
WALLETS = os.path.join(WORK, 'wallets.json')
CANDIDATES = os.path.join(WORK, 'candidates.txt')
BATCHES = os.path.join(WORK, 'batches')  # full review: scan writes one file per research subagent here ...
REVIEWS = os.path.join(WORK, 'reviews')  # ... each subagent writes its fair values here, and ingest reads them
CHECKS = os.path.join(WORK, 'checks')    # deep check: ingest writes the FLAG and BOOK DIFF events here ...
CHECKED = os.path.join(WORK, 'checked')  # ... a deep-check subagent writes its fair values here, and verify reads them
SEED = os.path.join(HERE, 'seed.json')
SEED_WALLETS = os.path.join(HERE, 'seed-wallets.json')
UPDATES = os.path.join(HERE, 'updates.json')  # fair values revised outside the routine (deep dives), applied once by pull; an entry with "add" queues a new pick
SITE = os.path.join(ROOT, 'site', 'hunt')
PAIRS_SITE = os.path.join(ROOT, 'site', 'pairs')  # /pairs/: every cross-venue pair found, with live prices on Refresh
POSITIONS_SITE = os.path.join(ROOT, 'site', 'positions')  # /positions/: the positions as Polymarket lists them, with the book's fair values
SECTION = os.path.join(WORK, 'section.html')  # the brief's Mispricing hunt section; refresh.py puts it on the page ...
NAV = os.path.join(WORK, 'nav.json')  # ... and the hunt's tabs and Refresh button in the page's top menu
LIVE = 'https://nothing-ever-happens-book.vercel.app/hunt/'
DEEP_LIVE = 'https://nothing-ever-happens-book.vercel.app/deep/index.json'  # the hourly deep dives (deep.py); pull takes their fair values
GAMMA, CLOB, DATA = 'https://gamma-api.polymarket.com', 'https://clob.polymarket.com', 'https://data-api.polymarket.com'
UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36'}

TZ = ZoneInfo('Europe/Copenhagen')
NOW = datetime.datetime.now(TZ)
TODAY = NOW.date()
WALLET = '0x9d4a9ff98bdce01ff8081362f676749db0c85887'  # mdorup
HOLD_APR = 0.0325       # Polymarket holding reward, variable at their discretion
MAIN_ANN = 0.30         # main list: at least this much a year
MIN_ANN = 0.10          # appendix; below this a year a pick is dropped at build
MIN_EDGE = 0.03         # also dropped below this to resolution: inside a fair value's own error
SELL_DEPTH = 0.05       # selling a position walks the bids down to this far below the best one (refresh.py has the same)
ANN_MIN_DAYS = 14       # annualize over at least this many days: the money doesn't go into the next bet the next day
BATCH_EVENTS = 20       # full review: events per research subagent in a light batch ...
BATCH_MARKETS = 40      # ... and at most this many markets (a long ladder gets a batch of its own)
FOCUS_EVENTS = 6        # ... and in a focus batch: events where today's research can change the book (review_focus)
FOCUS_MARKETS = 16
GLUE_MARKETS = 15       # up to this many Kalshi markets share their twins' batch (kalshi_order)
FOCUS_SOON = 14         # focus: decided (its review's settles date, else its end) within this many days
FOCUS_MOVE = 0.05       # focus: the mid moved this much since the last review, or in a day
CHECK_EVENTS = 3        # deep check: events per research subagent ...
CHECK_MAX = 60          # ... and at most this many events a day: BOOK DIFF events, then FLAG events by yearly rate
CHECK_KEEP_DAYS = 7     # a deep check stands this long, unless the mid moves REVIEW_MOVE from where it was checked
REVIEW_KEEP_DAYS = 30   # forget a market's review once it is this old (the market stopped being a candidate)
REVIEW_GAP = 0.05       # a review must differ from the mid (FLAG) or from a pick's fair value (BOOK DIFF) by this much
REVIEW_MOVE = 0.05      # ask moved this much since the last run -> news check
SOON_DAYS = 14          # ends this soon -> news check
PAIR_MIN = 0.01         # a cross-venue pair must make at least this much to resolution ...
PAIR_ANN = 0.10         # ... and this much a year
KALSHI_SHOW = 40        # the Kalshi part lists at most this many Kalshi picks
CHEAPER_MIN = 0.01      # a book pick is "cheaper on Kalshi" from this much a share less, fees included
PAIRS_KEEP_DAYS = 30    # the pairs page keeps a pair this long after a scan last matched it
KALSHI_PROXY = '/kalshi-api/markets'  # the site forwards this to Kalshi's /markets (deploy.VERCEL_JSON) for the pairs page
PAIR_MIN_LOT = 5        # the pairs page passes over book levels of fewer than five shares or contracts
PAIR_DEPTH = 12         # ... and keeps this many ask levels a side of each leg's book, for its depth rows
PAIR_CHECK_GAP = 0.03   # kcheck lists unchecked pairs costing at most this much over what would clear PAIR_MIN and PAIR_ANN
PAIR_CHECK_MAX = 40     # ... and at most this many of them, closest first
BOT_STATE = 'https://raw.githubusercontent.com/cpius/morningbrief/bot-log/state.json'  # the paper pair bot's pairs
SMART_PNL = 50_000      # all-time PnL that counts as smart money
SMART_MIN_USD = 300     # hide the smart-money share below this much smart money
WALLET_TTL_DAYS = 30
MAX_WALLET_LOOKUPS = 1500
ADAPTER = '0xa5ef39c3d3e10d0b270233af41cac69796b12966'  # neg-risk adapter, holds NO everywhere
MAKERS = {'xtxpleasecallme', 'armageddonrewardsbilly'}  # liquidity-reward makers sitting on many books

# Tag ids for the sweep: the politics/geo set of 2026-10-29, plus Finance, Culture and Weather (2026-11-07) for
# nothing-ever-happens events outside politics (company exits, celebrity news, disasters). Sports and crypto are skipped
# by tag slug; the NOISE regexes drop the price, earnings, FX, rainfall and review-score markets these categories carry.
TAGS = [2, 100265, 101970, 144, 1597, 154, 100410, 101206, 96, 303, 78, 180, 95, 100328, 126, 1628, 101794, 789, 514,
        102434, 100614, 245, 734, 1378, 100244, 518, 101522, 166, 867, 246, 192, 61, 849, 114, 956, 100185, 167, 159,
        101758, 100188, 872, 101270, 351, 520, 1382, 1370, 1383, 101272, 525, 191, 1373, 100861, 742, 101283, 101284,
        101748, 181, 102436, 282, 439, 1401,
        120, 596, 84]  # finance, pop-culture (Culture), weather
NOISE_WORDS = (r'tweet|post |posts|say |says|mention|views|followers|up or down|price of|above|below|'
               r'temperature|highest|lowest|close at|market cap|ETF|stock|IPO|FDV|launch a token|airdrop|box office|'
               r'rotten|billboard|spotify|album|song|movie|grammy|oscar|emmy|award|youtube|tiktok|streamer|twitch|'
               r'kick|MrBeast|word|ranking|top AI model|best AI|arena|benchmark|search|google trends|approval rating|'
               r'net approval|polling average|odds|seats|vote share|margin|turnout|% of|percent|by how much|'
               r'exact|between|range|\d+k|\$\d|'
               r'earnings|sales.{0,12}growth|level will|hit __|close price|precipitation|metacritic|auction')
# Count words are noise in a market's question but not in its event's title: "How many Starship launches reach space
# in 2026?" or "How many Trump vetoes ...?" is a ladder whose low rung ("less than 5") is a nothing-ever-happens bet.
NOISE = re.compile(r'# of|number of|how many|' + NOISE_WORDS, re.I)  # the market's question
TITLE_NOISE = re.compile(NOISE_WORDS, re.I)                           # the event's title


# ---------------------------------------------------------------- plumbing

def get(url, tries=5, timeout=20):
    for i in range(tries):
        try:
            # Gamma serves /events and /events/keyset pages above limit=50 gzip-only (406 gzip_required otherwise).
            req = urllib.request.Request(url, headers={**UA, 'Accept-Encoding': 'gzip'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                if r.headers.get('Content-Encoding') == 'gzip':
                    body = gzip.decompress(body)
                return json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code in (400, 404) or i == tries - 1:
                raise
            time.sleep(2 * (i + 1) if e.code == 429 else 1 + i)
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1 + i)


def pages(url):
    """Every row of a Data API v2 list, following its next_cursor (v2 has no offset)."""
    rows, cursor = [], None
    while True:
        d = get(url + (f'&cursor={urllib.parse.quote(cursor)}' if cursor else ''))
        rows += d['data']
        cursor = d['pagination'].get('next_cursor')
        if not cursor:
            return rows


def read(path):
    with open(path) as fh:
        return json.load(fh)


def write(path, obj, indent=1):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w') as fh:
        json.dump(obj, fh, indent=indent, ensure_ascii=False)
    os.replace(path + '.tmp', path)


def load():
    if not os.path.exists(STATE):
        sys.exit('no hunt/work/state.json: run `python3 hunt/hunt.py pull` first')
    return read(STATE)


def find(st, pid):
    for p in st['picks']:
        if p['id'] == pid:
            return p
    sys.exit(f'no pick with id {pid} (see `hunt.py list`)')


def per_year(tot, days):
    """A return to resolution as a simple yearly rate, as if bets like it kept paying the same for 12 months."""
    return tot * 365 / max(days, ANN_MIN_DAYS)


def at_now():
    return NOW.strftime('%Y-%m-%dT%H:%M')


def ts(at):
    """A Copenhagen time from the book ('2026-11-19' or '2026-11-19T20:43') as a Unix timestamp."""
    return int(datetime.datetime.fromisoformat(str(at)[:16]).replace(tzinfo=TZ).timestamp())


def cph(s):
    """A Gamma UTC time ('2026-11-20 00:14:56.84+00', or ISO with T and Z) as Copenhagen time, YYYY-MM-DDTHH:MM."""
    try:
        t = datetime.datetime.strptime(str(s)[:19].replace('T', ' '), '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return None
    return t.replace(tzinfo=datetime.timezone.utc).astimezone(TZ).strftime('%Y-%m-%dT%H:%M')


def add_event(p, how):
    """The first entry of a pick's history (p['hist']): it entered the book, as a hunt pick or from the wallet."""
    return dict(at=at_now(), ev='add', ask=p.get('ask'), bid=p.get('bid'), fair=p.get('fair'), why=p.get('why') or '', how=how)


def log_fair(p, src, at=None):
    """Note a pick's fair value and reason in its history when either changed since the last entry, so the Resolved
    cards can tell the bet's story from entry to resolution. Entries, oldest first, `at` in Copenhagen time:
      {at, ev: 'add', ask, bid, fair, why, how: 'hunt' | 'position'}   entered the book (new_pick, sync_positions)
      {at, ev: 'fair', fair, why, src: 'set' | 'update' | 'deep dive'}  revised
      {at, ev: 'drop', why}   left the book for a while; only in the history rebuilt from the books before 21 Nov 2026"""
    if p.get('fair') is None:
        return
    h = p.setdefault('hist', [])
    last = next((x for x in reversed(h) if x.get('fair') is not None), None)
    if last and last['fair'] == p['fair'] and last.get('why') == (p.get('why') or ''):
        return
    h.append(dict(at=at or at_now(), ev='fair', fair=p['fair'], why=p.get('why') or '', src=src))


def econ(p):
    """Return math for one pick at today's ask, or None without an ask or a fair value."""
    if not p.get('ask') or p.get('fair') is None:
        return None
    days = max((datetime.date.fromisoformat(p['end']) - TODAY).days, 1)
    yrs = days / 365
    ret = p['fair'] / p['ask'] - 1
    bonus = HOLD_APR * yrs * ((p['ask'] + p['fair']) / 2) / p['ask'] if p.get('hold') else 0.0
    tot = ret + bonus
    return dict(yrs=yrs, ret=ret, bonus=bonus, tot=tot, ann=per_year(tot, days))


def weak(e):
    """Why a pick no longer clears the bar to stay in the book, or None."""
    if e['ann'] < MIN_ANN:
        return f"{e['ann'] * 100:+.0f}% a year"
    if e['tot'] < MIN_EDGE:
        return f"{e['tot'] * 100:+.1f}% to resolution"
    return None


def sell_fill(bids, size):
    """Selling `size` shares now: (shares sold, cash). It takes the bids from the best one down to SELL_DEPTH below
    it; shares beyond those have no buyer near the price and stay unsold, rather than being priced at stray low bids.
    refresh.py's sell_fill() and REFRESH_JS's fill() apply the same rule."""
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


def hold_econ(p):
    """For a held position: holding to resolution vs selling now (per share and in $). `sell` is the average price the
    held shares fetch at the bids (sell_fill) and `sold` how many of them those bids take; edge and value count only
    those. A pick priced before the bids were kept (no 'bids') sells at its best bid."""
    h = p.get('held')
    if not h or p.get('fair') is None or not p.get('bid'):
        return None
    if p.get('bids'):
        sold, cash = sell_fill(p['bids'], h['size'])
        if sold < 1e-6:
            return None
        bid = cash / sold
    else:
        sold, bid = h['size'], p['bid']
    days = max((datetime.date.fromisoformat(p['end']) - TODAY).days, 1)
    yrs = days / 365
    fair = p['fair']
    reward = HOLD_APR * yrs * (bid + fair) / 2 if p.get('hold') else 0.0  # per share, on the mid value
    tot = (fair + reward) / bid - 1
    return dict(yrs=yrs, tot=tot, bonus=reward / bid, ann=per_year(tot, days), edge=sold * (fair + reward - bid),
                value=sold * bid, sell=bid, sold=sold)


def advice(p):
    """The Rec column: (label, tone, sub-line), or None.

    A held position, by where its sell price (hold_econ) is against fair (plus the reward), i.e. hold vs sell:
      more than MIN_EDGE over fair (hold vs sell under -3%)  "Edge reversed, sell"
      at fair up to MIN_EDGE over (hold vs sell -3% to 0)    "Edge gone, reduce"
      below fair, buying more at the ask makes the main list "Expand"
      below fair, any amount                                 "Keep"
    Expand and Keep are led by "Bigger edge" or "Smaller edge" when hold vs sell moved since the last run ("Smaller
    edge, keep"). A thin edge below fair is still a Keep: the bars a pick needs to enter the book don't apply to selling.
    Any other pick: "Edge gone" once its ask is at or above fair, else whether its edge (return to resolution) grew or
    shrank since the last run. The page's Refresh button redoes this in JavaScript (REFRESH_JS).
    A position hedged on Kalshi gets the pair's call instead (pair_advice), whatever its own fair value says."""
    if p.get('held') and p.get('pair'):
        return pair_advice(p['pair'])
    if p.get('held'):
        if p.get('fair') is None:
            return None
        h, e = hold_econ(p), econ(p)
        if h and h['tot'] < -MIN_EDGE:
            return 'Edge reversed, sell', 'down', f"{h['tot'] * 100:+.1f}% left"
        if h and h['tot'] <= 0:
            return 'Edge gone, reduce', 'warn', f"{h['tot'] * 100:+.1f}% left"
        if e and e['ann'] >= MAIN_ANN and e['tot'] >= MIN_EDGE:
            label, tone, sub = 'Expand', 'up', f"{pct(e['ann'])}/yr at ask"
        else:
            label, tone, sub = 'Keep', 'ink', f"{h['tot'] * 100:+.1f}% left" if h else 'no bids'
        then = h and p.get('prev_bid') and hold_econ(dict(p, bid=p['prev_bid'], bids=p.get('prev_bids'),
                                                          fair=p['fair'] if p.get('prev_fair') is None else p['prev_fair']))
        if then and abs(h['tot'] - then['tot']) >= 0.001:
            label = f"{'Bigger' if h['tot'] > then['tot'] else 'Smaller'} edge, {label.lower()}"
        return label, tone, sub
    if p.get('added') == str(TODAY) or not p.get('prev_ask') or not p.get('ask') or p.get('fair') is None:
        return None
    then = econ(dict(p, ask=p['prev_ask'], fair=p['fair'] if p.get('prev_fair') is None else p['prev_fair']))
    return edge_move(then['tot'], econ(p)['tot'])


def edge_move(then, now):
    """A pick's return to resolution then and now, as the Rec column's call: Edge gone once the ask is at or above
    fair (plus the reward), else Bigger/Smaller/Same edge."""
    a, b = pct(then), pct(now)
    if a == b:
        a, b = f'{then * 100:+.1f}%', f'{now * 100:+.1f}%'
    same = abs(now - then) < 0.001
    if now <= 0:
        return 'Edge gone', 'warn', '' if same else f'{a} → {b}'
    if same:
        return 'Same edge', 'flat', ''
    return ('Bigger edge', 'up', f'{a} → {b}') if now > then else ('Smaller edge', 'down', f'{a} → {b}')


def book(token):
    k = get(f'{CLOB}/book?token_id={token}', tries=3)
    asks = sorted((float(x['price']), float(x['size'])) for x in k.get('asks') or [])
    bids = sorted(((float(x['price']), float(x['size'])) for x in k.get('bids') or []), reverse=True)
    a = asks[0][0] if asks else None
    b = bids[0][0] if bids else None
    # the bids a sale would take (sell_fill), kept with the pick so hold_econ() can price selling the held shares
    near = [[px, round(sz, 2)] for px, sz in bids if px >= b - SELL_DEPTH - 1e-9] if bids else []
    return dict(ask=a, bid=b, bids=near, depth=round(sum(px * sz for px, sz in asks if px <= a + 0.02)) if a else 0)


def event_by_ref(ref):
    """Gamma event from an id, a slug or a polymarket.com URL."""
    ref = ref.strip().rstrip('/')
    if ref.isdigit():
        return get(f'{GAMMA}/events/{ref}')
    slug = ref.split('/event/')[-1].split('?')[0].split('/')[0]
    r = get(f'{GAMMA}/events?slug={slug}')
    if not r:
        sys.exit(f'no event for {ref}')
    return r[0]


# ---------------------------------------------------------------- pull

def apply_dives(st, dives):
    """Fair values from the hourly deep dives (deep.py's index: the latest dive per event). Like an update from
    hunt/updates.json, each applies once, to a pick whose last review is older than the dive. A dive gives the fair
    value of the side the wallet holds; a pick on the other side of the same market gets 1 minus it."""
    n = 0
    for d in dives:
        at = d['at'][:16]  # Copenhagen time, as in updates.json: 2026-11-19T20:41
        t = datetime.datetime.fromisoformat(at)
        for m in d.get('markets') or []:
            if m.get('fair') is None:
                continue
            for p in st['picks']:
                same = p.get('token') == m['asset']
                if not same and not (m.get('market') and p['id'] == m['market']):
                    continue
                if (p.get('reviewed') or '') >= at:
                    continue
                fair = round(m['fair'] if same else 1 - m['fair'], 4)
                was = p.get('fair')
                p.update(fair=fair, why=f"Deep dive {t.day} {t:%b %H:%M}: {d.get('verdict') or d.get('title') or ''}", reviewed=at)
                log_fair(p, 'deep dive', at)
                n += 1
                print(f"applied deep dive from {at}: {p['name']} {p['side']} fair {was if was is not None else 'none'} -> {fair}")
    return n


def cmd_pull(a):
    if os.path.exists(STATE) and not a.fresh and read(STATE).get('day') == str(TODAY):
        print('hunt/work/state.json is already from today; keeping it (pull --fresh to refetch)')
        return
    found = []
    try:
        found.append(('live site', get(f'{LIVE}state.json?t={int(time.time())}', tries=3)))
    except Exception as e:
        print(f'live state unavailable ({e})')
    found.append(('repo seed', read(SEED)))
    src, st = max(found, key=lambda f: f[1].get('built', ''))
    try:
        wallets = get(f'{LIVE}wallets.json?t={int(time.time())}', tries=3)
    except Exception:
        wallets = None
    if not wallets or len(wallets) < 100:
        wallets = read(SEED_WALLETS)
    # First run today: the last build's prices and fair values become the "previous" column ("was ..."). Before the
    # updates and deep dives below, so a fair value revised overnight shows what the brief said yesterday.
    if st.get('day') != str(TODAY):
        for p in st['picks']:
            p['prev_ask'], p['prev_bid'], p['prev_bids'], p['prev_fair'] = p.get('ask'), p.get('bid'), p.get('bids'), p.get('fair')
        st.update(prev_day=st.get('day'), day=str(TODAY), notes=[], dropped=[], resolved=[])
    if os.path.exists(UPDATES):  # each applies once: when it is newer than the pick's last review
        for u in read(UPDATES):
            for p in st['picks']:
                if 'fair' in u and p['id'] == u['id'] and (p.get('reviewed') or '') < u['at']:
                    p.update(fair=u['fair'], why=u['why'], reviewed=u['at'])
                    log_fair(p, 'update', u['at'])
                    print(f"applied update from {u['at']}: {p['name']} fair {u['fair']}")
            # An entry with "add" ({event, side, name?, tag?, end?}) puts a market that isn't a pick yet into the book,
            # once: st['adds'] remembers it, so a pick dropped later is not added back.
            if u.get('add') and u['id'] not in st.setdefault('adds', []) and all(p['id'] != u['id'] for p in st['picks']):
                try:
                    x = u['add']
                    e = event_by_ref(str(x['event']))
                    m = next(m for m in e.get('markets') or [] if m['id'] == u['id'] and not m.get('closed'))
                    p = new_pick(e, m, x.get('side', 'NO'), u['fair'], u['why'], x.get('name'), x.get('tag'), x.get('end'))
                    p['reviewed'] = u['at']
                    st['picks'].append(p)
                    st['adds'].append(u['id'])
                    print(f"added from updates ({u['at']}): {p['name']} {p['side']} ask {p['ask']}, fair {u['fair']}")
                except Exception as err:  # never let a queued add break the morning run
                    print(f"warning: could not add {u['id']} from updates.json: {err!r}")
            # An entry with "pair" ({kalshi: ticker, rel}) records, once, that a Kalshi position hedges the held
            # Polymarket market u['id'] (a leg, as `pair` does); st['pair_adds'] ("<ticker>|<id>") keeps a dropped
            # leg from coming back.
            x = u.get('pair')
            leg = x and f"{x['kalshi']}|{u['id']}"
            if x and leg not in st.setdefault('pair_adds', []):
                h = st.setdefault('pairs', {}).setdefault(x['kalshi'], dict(legs=[]))
                if all(l['pid'] != u['id'] for l in held_legs(h)):
                    h['legs'].append(dict(pid=u['id'], rel=x['rel'], why=u.get('why') or '', at=u['at'], auto=False))
                    print(f"pair from updates ({u['at']}): Kalshi {x['kalshi']} hedges Polymarket {u['id']} ({x['rel']})")
                st['pair_adds'].append(leg)
    try:  # the hourly deep dives' fair values, from the live site; never a reason for pull to fail
        apply_dives(st, (get(f'{DEEP_LIVE}?t={int(time.time())}', tries=3).get('dives') or {}).values())
    except Exception as err:
        if getattr(err, 'code', None) != 404:  # 404: no deep dives published yet
            print(f'warning: deep dives not applied: {err!r}')
    write(STATE, st)
    write(WALLETS, wallets, indent=None)
    print(f"pulled the book from the {src}: {len(st['picks'])} picks, built {st.get('built', '?')}, "
          f"{len(wallets)} scored wallets")


# ---------------------------------------------------------------- scan

def reprice(p):
    try:
        m = get(f"{GAMMA}/markets/{p['id']}")
    except Exception as e:
        return p['id'], dict(err=f'gamma: {e}')
    r = dict(hold=bool(m.get('holdingRewardsEnabled')), fee=(m.get('feeSchedule') or {}).get('rate'))
    if m.get('icon') or m.get('image'):  # the Picks list's market image
        r['icon'] = m.get('icon') or m.get('image')
    if m.get('closed'):
        prices = json.loads(m.get('outcomePrices') or '[]')
        i = 0 if p['side'] == 'YES' else 1
        r.update(closed=True, won=bool(prices) and float(prices[i]) > 0.5, resolved_at=cph(m.get('closedTime')))
        return p['id'], r
    try:
        r.update(book(p['token']))
    except Exception as e:
        r.update(ask=None, bid=None, bids=[], depth=0, err=f'book: {e}')
    return p['id'], r


def slim_event(e):
    rules = next((m.get('description') for m in e.get('markets') or [] if not m.get('closed') and m.get('description')),
                 e.get('description')) or ''
    return dict(id=e['id'], title=e.get('title', ''), slug=e.get('slug', ''), rules=rules.strip()[:2500],
                tags=[t.get('slug') for t in e.get('tags') or []],
                markets=[dict(id=m.get('id'), q=m.get('question', ''), g=m.get('groupItemTitle') or '',
                              bid=m.get('bestBid'), ask=m.get('bestAsk'), end=(m.get('endDate') or '')[:10],
                              liq=float(m.get('liquidityNum') or m.get('liquidity') or 0),
                              hold=bool(m.get('holdingRewardsEnabled')),
                              fee=(m.get('feeSchedule') or {}).get('rate') if m.get('feesEnabled') else None,
                              d1=m.get('oneDayPriceChange'), v1=float(m.get('volume24hr') or 0),
                              live=bool(m.get('active')) and not m.get('closed') and m.get('acceptingOrders', True))
                         for m in e.get('markets') or []])


def sweep_tag(tag):
    out, cursor = [], ''
    while True:  # keyset paging: /events rejects offsets above 2000, this has no cap
        try:
            r = get(f'{GAMMA}/events/keyset?tag_id={tag}&active=true&closed=false&limit=100'
                    + (f'&after_cursor={urllib.parse.quote(cursor)}' if cursor else ''), tries=3, timeout=30)
        except Exception:
            break
        out += [slim_event(e) for e in r.get('events') or []]
        cursor = r.get('next_cursor')
        if not cursor or not r.get('events'):
            break
    return out


def candidate_markets(e):
    """Markets in an event worth a look: live, two-sided, not noise, ends in 4 days to ~2.5 years."""
    if 'sports' in e['tags'] or 'crypto' in e['tags'] or TITLE_NOISE.search(e['title']):
        return []
    out = []
    for m in e['markets']:
        if not m['live'] or m['bid'] is None or m['ask'] is None or not m['end']:
            continue
        bid, ask = float(m['bid']), float(m['ask'])
        mid = (bid + ask) / 2
        days = (datetime.date.fromisoformat(m['end']) - TODAY).days
        if ask - bid > 0.15 or not 0.05 <= mid <= 0.95 or not 4 <= days <= 900 or NOISE.search(m['q']):
            continue
        out.append(dict(m, mid=mid, days=days))
    return out


HISTORY_EVENTS = 4    # series history: the last this many resolved events ...
HISTORY_MARKETS = 25  # ... with at most this many outcomes each (a date ladder takes a dozen)
_MONTHS = 'january|february|march|april|may|june|july|august|september|october|november|december'


def _same_q(q):
    """A question with its numbers, months and punctuation taken out, to match it across the events of a series."""
    return ' '.join(re.sub(rf'\d+|{_MONTHS}|[^\w ]', ' ', q.lower()).split())


def series_history(e, cache):
    """How the last few resolved events in this event's series went, for the reviewer.

    A recurring event (a flight test, a monthly central-bank decision, a "before 2027" question renewed every year) is
    best judged by how its predecessors resolved: the booster catch on Starship flights 11-14 resolved NO each time
    while the market priced flight 15's at 75%. Each outcome is the past market's short title (or question) and
    YES, NO or its final price; outcomes whose question matches one of this event's come first, then the YES ones.
    """
    full = get(f"{GAMMA}/events/{e['id']}", tries=3)
    here = {_same_q(m['q']) for m in e['markets']}
    out = []
    for s in full.get('series') or []:
        if s['id'] not in cache:
            past = get(f"{GAMMA}/events?series_id={s['id']}&closed=true&order=id&ascending=false"
                       f"&limit={HISTORY_EVENTS * 2}", tries=3)
            past.sort(key=lambda v: v.get('closedTime') or v.get('endDate') or '', reverse=True)
            cache[s['id']] = past[:HISTORY_EVENTS]
        for v in cache[s['id']]:
            last = {}  # label -> market; a market re-listed under the same label (Flight 12's were) keeps the last one
            for m in sorted(v.get('markets') or [], key=lambda m: m.get('closedTime') or ''):
                last[m.get('groupItemTitle') or m.get('question') or ''] = m
            rows = []
            for label, m in last.items():
                try:
                    yes = float(json.loads(m.get('outcomePrices') or '[]')[0])
                except (ValueError, IndexError, TypeError):
                    continue
                res = 'YES' if yes >= 0.99 else 'NO' if yes <= 0.01 else f'{yes:.2f}'
                rows.append((_same_q(m.get('question') or '') not in here, res != 'YES', f'{label}: {res}'))
            if rows:
                out.append(dict(event=v.get('title', ''), closed=(v.get('closedTime') or v.get('endDate') or '')[:10],
                                outcomes=[r[2] for r in sorted(rows)[:HISTORY_MARKETS]]))
    return out


def sync_positions(st):
    """Mark the picks the wallet holds; add held markets missing from the book (fair value still to be set)."""
    try:
        pos = pages(f'{DATA}/v2/positions?user={WALLET}&limit=500&filter_amount=0.1')
    except Exception as e:
        print(f'positions unavailable ({e}); held marks left as they were')
        return
    pos = [x for x in pos if not x.get('redeemable') and 0 < float(x.get('current_price') or 0) < 1]
    by_token = {p['token']: p for p in st['picks']}
    seeded = {p['token']: p for p in read(SEED)['picks'] if p.get('fair') is not None}  # values researched when seeding
    for x in pos:
        held = dict(size=round(x['current_size'], 2), avg=x['avg_price'], cost=round(x['entry_cost_usdc'], 2),
                    value=round(float(x.get('current_value') or 0), 2), now=float(x.get('current_price') or 0),
                    title=x.get('title') or '', icon=x.get('icon') or '', outcome=x.get('outcome') or '')
        if x['token_id'] in by_token:
            by_token[x['token_id']]['held'] = held
            continue
        try:
            m = get(f"{GAMMA}/markets?condition_ids={x['condition_id']}")[0]
        except Exception as e:
            print(f"positions: no Gamma market for {x['title']} ({e})")
            continue
        p = dict(id=m['id'], cid=x['condition_id'], token=x['token_id'], side='YES' if x['outcome_index'] == 0 else 'NO',
                 outcome=x['outcome'], event=str(x.get('event_id') or ''), q=m['question'], name=x['title'].rstrip('?'),
                 url=f"https://polymarket.com/event/{x['event_slug']}", end=(m.get('endDate') or x.get('end_date') or '')[:10],
                 fair=None, why='', tag='', added=str(TODAY), origin='position', prev_ask=None, prev_fair=None, held=held)
        if x['token_id'] in seeded:
            p.update({k: seeded[x['token_id']][k] for k in ('fair', 'why', 'name', 'tag', 'reviewed')})
        p.update(reprice(p)[1])
        p['priced'] = NOW.strftime('%Y-%m-%d %H:%M')
        p['hist'] = [add_event(p, 'position')]
        st['picks'].append(p)
        print(f"HELD NEW {p['id']} {p['name']}: {p['outcome']} {held['size']:,.0f} sh @ {held['avg']:.3f}, added to the book"
              f"{' with the seed fair value ' + str(p['fair']) if p['fair'] is not None else ''}")
    live = {x['token_id'] for x in pos}
    for p in list(st['picks']):
        if p.get('held') and p['token'] not in live and not p.get('closed'):
            p['held'] = None
            if p.get('origin') == 'position':
                st['picks'].remove(p)
            print(f"SOLD {p['id']} {p['name']}: no longer held"
                  f"{', removed from the book' if p.get('origin') == 'position' else ', stays in the hunt'}")


def review_focus(m, r, p):
    """Why today's research on a candidate market can change the book, as {kind: (urgency, text)}; empty when a light
    check for news will do. In the book or held (a BOOK DIFF moves money), no review yet, decided within FOCUS_SOON days
    (a few cents is the whole edge there), or its mid moved FOCUS_MOVE since the last review, or in the last day on a
    market that traded (something happened). A lower urgency wins when an event's markets give the same kind."""
    why, mid = {}, (float(m['bid']) + float(m['ask'])) / 2
    if p:
        why['book'] = (0, 'held') if p.get('held') else (1, 'in the book')
    if not r:
        why['new'] = (0, 'no review yet')
    elif r.get('mid') is not None and abs(mid - r['mid']) >= FOCUS_MOVE:
        why['moved'] = (-abs(mid - r['mid']), f"moved {(mid - r['mid']) * 100:+.0f}¢ since the {r['day']} review")
    d1 = float(m.get('d1') or 0)
    if abs(d1) >= FOCUS_MOVE and m.get('v1', 0) >= 100 and -abs(d1) < why.get('moved', (0,))[0]:
        why['moved'] = (-abs(d1), f'moved {d1 * 100:+.0f}¢ in a day')
    end = (r or {}).get('settles') or m['end']
    days = (datetime.date.fromisoformat(end) - TODAY).days
    if days < 0:
        why['soon'] = (days, f'was expected to settle {end}')
    elif days <= FOCUS_SOON:
        why['soon'] = (days, f"{'settles' if end != m['end'] else 'ends'} in {days}d")
    return why


def write_batches(st, events, cands, order, seen, glue=()):
    """Split today's candidates into files for the full review's research subagents: focus batches first, then light.

    An event is in focus when any of its markets is (review_focus): research there can change the book today, so its
    batch is small (FOCUS_EVENTS, FOCUS_MARKETS) and its row says why ("focus"). The rest go in larger light batches
    (BATCH_EVENTS, BATCH_MARKETS), where a search for news since the last review will do. Each tier runs nearest end
    first. Each market carries its last review and, if it is in the book, the book's side and fair value, so the
    subagent can look only for news since then. A rerun the same day rewrites the batches but keeps today's results
    (ingest matches them by market id); results from an earlier day are cleared. Kalshi events (ids "K:...", venue
    "kalshi") come right after the Polymarket event of their twin; those in `glue` never start a batch and share their
    twin's tier, so a twin's two venues are reviewed by the same subagent. A Kalshi market's related Polymarket markets
    (kalshi.related()) are listed in its row ("related"), with their rules when they sit in another batch, for the
    reviewer to relate.
    """
    idx_path = os.path.join(BATCHES, 'index.json')
    if os.path.exists(idx_path) and read(idx_path).get('day') != str(TODAY):
        shutil.rmtree(REVIEWS, ignore_errors=True)
    shutil.rmtree(BATCHES, ignore_errors=True)
    os.makedirs(BATCHES)
    os.makedirs(REVIEWS, exist_ok=True)
    book = {p['id']: p for p in st['picks']}
    reviews = st.get('reviews') or {}
    focus = {}
    for i in order:
        why = {}
        for m in cands[i]:
            for k, v in review_focus(m, reviews.get(m['id']), book.get(m['id'])).items():
                why[k] = min(why.get(k, v), v)
        focus[i] = [why[k][1] for k in ('book', 'new', 'moved', 'soon') if k in why]
    units = []  # an event and the Kalshi events glued to it
    for i in order:
        if units and i in glue:
            units[-1].append(i)
        else:
            units.append([i])
    tiers = (('focus', [i for u in units if any(focus[j] for j in u) for i in u], FOCUS_EVENTS, FOCUS_MARKETS),
             ('light', [i for u in units if not any(focus[j] for j in u) for i in u], BATCH_EVENTS, BATCH_MARKETS))
    groups = []
    for tier, ids, most_events, most_markets in tiers:
        cur, n = [], 0
        for i in ids:
            k = len(cands[i])
            if cur and i not in glue and (len(cur) >= most_events or n + k > most_markets):
                groups.append((tier, cur))
                cur, n = [], 0
            cur.append(i)
            n += k
        if cur:
            groups.append((tier, cur))
    out = []
    where = {m['id']: i for i in order for m in cands[i]}  # market id -> its event, to find a twin in another batch
    for g, (tier, ids) in enumerate(groups, 1):
        rows, here = [], {m['id'] for i in ids for m in cands[i]}
        for i in ids:
            e = events[i]
            ms = []
            for m in cands[i]:
                r, p = reviews.get(m['id']), book.get(m['id'])
                row = dict(id=m['id'], question=m['q'], option=m['g'] or None, yes_bid=float(m['bid']),
                           yes_ask=float(m['ask']), end=m['end'], days=m['days'],
                           liquidity=round(m['liq']) if m.get('liq') is not None else None, apr=m['hold'],
                           last_review=dict(fair_yes=r['fair'], why=r['why'], day=r['day'],
                                            **({'settles': r['settles']} if r.get('settles') else {}),
                                            **({'twin': r['twin']} if r.get('twin') else {}),
                                            **({'checked': r['checked']} if r.get('checked') else {})) if r else None,
                           book=dict(side=p['side'], fair=p.get('fair'), why=p.get('why')) if p else None)
                if m.get('venue') == 'kalshi':  # its own rules; and the Polymarket market it may match, in this file
                    row.update(no_ask=m['no_ask'], open_interest=m['oi'], fee_multiplier=m['mult'], rules=m['rules'])
                    if m.get('twin'):
                        row['twin'] = m['twin']
                        if m['twin'] not in here and m['twin'] in where:  # the twin landed in another batch: bring its text
                            te = events[where[m['twin']]]
                            tm = next(x for x in cands[where[m['twin']]] if x['id'] == m['twin'])
                            row.update(twin_question=tm['q'], twin_option=tm['g'] or None,
                                       twin_rules=(te.get('rules') or '')[:1500], twin_yes_bid=float(tm['bid']),
                                       twin_yes_ask=float(tm['ask']))
                    rel = []
                    for pid in m.get('related') or []:  # related Polymarket markets: always described here, with
                        if pid not in where:            # their rules when they are in another batch
                            continue
                        te = events[where[pid]]
                        tm = next(x for x in cands[where[pid]] if x['id'] == pid)
                        rel.append(dict(id=pid, question=tm['q'], option=tm['g'] or None, yes_bid=float(tm['bid']),
                                        yes_ask=float(tm['ask']), end=tm['end'],
                                        **({} if pid in here else {'rules': (te.get('rules') or '')[:1500]})))
                    if rel:
                        row['related'] = rel
                ms.append(row)
            rows.append(dict(event=i, title=e['title'], url=e.get('url') or f"https://polymarket.com/event/{e['slug']}",
                             new=i not in seen, **({'focus': focus[i]} if focus[i] else {}),
                             rules=e.get('rules', ''), markets=ms,
                             **({'venue': 'kalshi'} if e.get('venue') == 'kalshi' else {}),
                             **({'history': e['history']} if e.get('history') else {})))
        name = f'b{g:03d}'
        write(os.path.join(BATCHES, name + '.json'), rows)
        out.append(dict(id=name, tier=tier, file=os.path.relpath(os.path.join(BATCHES, name + '.json'), ROOT),
                        result=os.path.relpath(os.path.join(REVIEWS, name + '.json'), ROOT),
                        events=len(rows), markets=sum(len(r['markets']) for r in rows),
                        first_end=min(m['end'] for r in rows for m in r['markets'])))
    write(idx_path, dict(day=str(TODAY), batches=out))
    return out


def poly_cost(price, rate):
    """A Polymarket share bought at `price` with the market's taker fee (feeRate x p x (1 - p) a share; none if None)."""
    return price + (rate or 0) * price * (1 - price)


def kalshi_scan(st, events, cands):
    """Sweep Kalshi (hunt/kalshi.py) and turn its candidates into review events, each next to its twins' Polymarket event.

    Returns (kevents, kcands, after): Kalshi events by id "K:<event ticker>" (the shape of slim_event, plus url and
    venue), their candidate markets (the shape of candidate_markets, plus the Kalshi fields), and for each event the
    Polymarket event its twins belong to, or None. Writes st['kalshi']: what the sweep found, and a slim copy of every
    Kalshi candidate (prices, end, fee, twin, related markets) and of every Polymarket twin or related market (under
    'twins'), for ingest and build. A Kalshi market goes to the review with enough contracts open (kalshi.MIN_OI), or
    with a twin or a related market, which can make a pair. If Kalshi can't be reached, st['kalshi'] stays as it was
    and the review goes on without Kalshi."""
    t0 = time.time()
    try:
        kev, mult, total = kalshi.sweep()
    except Exception as e:
        print(f'KALSHI unavailable ({e!r}); the review goes on without Kalshi today')
        return {}, {}, {}
    found = kalshi.candidates(kev, mult, TODAY, TITLE_NOISE, NOISE)
    poly = [dict(id=m['id'], title=events[i]['title'], q=m['q'], g=m['g'], end=m['end'], event=i, bid=float(m['bid']),
                 ask=float(m['ask']), fee=m.get('fee')) for i, ms in cands.items() for m in ms]
    twins = kalshi.match([m for _, ms in found.values() for m in ms], poly)
    rel = kalshi.related([m for _, ms in found.values() for m in ms], poly, twins)
    pev = {p['id']: p['event'] for p in poly}
    pmk = {m['id']: m for ms in cands.values() for m in ms}
    kevents, kcands, after = {}, {}, {}
    for et, (e, ms) in found.items():
        keep = []
        for m in ms:
            tw, near = twins.get(m['id']), rel.get(m['id']) or []
            if m['oi'] >= kalshi.MIN_OI or tw or near:
                keep.append(dict(m, venue='kalshi', g=m['option'], bid=m['yes_bid'], ask=m['yes_ask'], liq=None,
                                 hold=False, live=True, twin=tw[0] if tw else None, score=tw[1] if tw else None,
                                 related=[pid for pid, _ in near]))
        if not keep:
            continue
        kid = 'K:' + et
        title = e.get('title') or ''
        if kalshi.words(e.get('sub_title')) and e['sub_title'].lower() not in title.lower():  # not a date ("Before 2027")
            title += f" ({e['sub_title']})"
        kevents[kid] = dict(id=kid, title=title, slug='', url=keep[0]['url'], venue='kalshi', tags=[],
                            rules=keep[0]['fine'], markets=[])
        kcands[kid] = keep
        near = Counter(pev[m['twin']] for m in keep if m['twin'])
        after[kid] = near.most_common(1)[0][0] if near else None
    markets = {m['id']: dict(ticker=m['ticker'], event=m['event'], name=m['q'], option=m['option'], url=m['url'],
                             end=m['end'], mult=m['mult'], yes_bid=m['yes_bid'], yes_ask=m['yes_ask'], no_bid=m['no_bid'],
                             no_ask=m['no_ask'], oi=m['oi'], twin=m['twin'], score=m['score'], related=m['related'])
               for ms in kcands.values() for m in ms}
    tws = {}  # every Polymarket market a Kalshi candidate may pair with: its twin and its related markets
    for k in markets.values():
        for pid in ([k['twin']] if k['twin'] else []) + k['related']:
            p, e = pmk[pid], events[pev[pid]]
            tws[pid] = dict(q=p['q'], url=f"https://polymarket.com/event/{e['slug']}", end=p['end'],
                            bid=float(p['bid']), ask=float(p['ask']), hold=p['hold'], fee=p.get('fee'), event=e['id'])
    nrel = sum(len(k['related']) for k in markets.values())
    st['kalshi'] = dict(day=str(TODAY), at=at_now(), markets=markets, twins=tws,
                        swept=dict(events=total, scope=len(kev), candidates=len(markets),
                                   events_kept=len(kevents), twins=sum(1 for k in markets.values() if k['twin']),
                                   related=nrel, secs=round(time.time() - t0)))
    print(f"KALSHI {len(markets)} candidate markets in {len(kevents)} events, {sum(1 for k in markets.values() if k['twin'])} "
          f"with a Polymarket twin, {nrel} related Polymarket markets for {sum(1 for k in markets.values() if k['related'])}, "
          f"from {total:,} open Kalshi events ({time.time() - t0:.0f}s); they join the batches")
    return kevents, kcands, after


def kalshi_order(order, cands, kcands, after):
    """The review order with the Kalshi events in it: each right after the Polymarket event of its twins (glued to it,
    up to GLUE_MARKETS Kalshi markets, so they share its batch), the rest by days to their first end."""
    first = lambda i, c: min(m['days'] for m in c[i])
    by_after, loose = {}, []
    for kid in sorted(kcands, key=lambda k: (first(k, kcands), k)):
        if after.get(kid) in cands:
            by_after.setdefault(after[kid], []).append(kid)
        else:
            loose.append(kid)
    full, glue, j = [], set(), 0
    for i in order:
        while j < len(loose) and first(loose[j], kcands) < first(i, cands):
            full.append(loose[j])
            j += 1
        full.append(i)
        n = 0
        for kid in by_after.get(i, []):
            full.append(kid)
            n += len(kcands[kid])
            if n <= GLUE_MARKETS:
                glue.add(kid)
    return full + loose[j:], glue


def cmd_scan(a):
    st = load()
    picks = st['picks']
    with ThreadPoolExecutor(6) as ex:
        fresh = dict(ex.map(reprice, picks))
    for p in picks:
        r = fresh[p['id']]
        if 'err' in r and len(r) == 1:
            p['err'] = r['err']
            continue
        p.pop('err', None)
        p.update(r)
        p['priced'] = NOW.strftime('%Y-%m-%d %H:%M')
    sync_positions(st)
    picks = st['picks']
    try:  # the account's Kalshi positions and the pairs they make; never a reason for the scan to fail
        sync_kalshi(st)
    except Exception as e:
        print(f'KALSHI ACCOUNT warning: pairs not synced ({e!r})')
    write(STATE, st)

    print(f'sweeping {len(TAGS)} tags ...', flush=True)
    events = {}
    with ThreadPoolExecutor(4) as ex:
        for evs in ex.map(sweep_tag, TAGS):
            for e in evs:
                events[e['id']] = e
    seen = set(st.get('seen', []))
    hold_events = [e for e in events.values() if any(m['hold'] for m in e['markets'])]
    def mkts(ms):
        return '; '.join(f"{(m['g'] or 'Yes')[:24]} {m['mid']:.2f}" for m in ms[:6])
    def line(e, ms):
        ms = sorted(ms, key=lambda m: -m['mid'])
        apr = ' APR' if any(m['hold'] for m in e['markets']) else ''
        return (f"{e['id']} [{min(m['days'] for m in ms)}d L${sum(m['liq'] for m in ms) / 1000:.0f}k{apr}] {e['title'][:80]}"
                f" :: {mkts(ms)}")
    # Every candidate, seen before or not, goes to the full review: nearest end first, so a run cut short has done the
    # short-dated ones, where a small edge is a big yearly rate.
    cands = {i: ms for i, e in events.items() for ms in [candidate_markets(e)] if ms}
    order = sorted(cands, key=lambda i: (min(m['days'] for m in cands[i]), i))
    recurring, series = [i for i in order if 'recurring' in events[i]['tags']], {}
    def history(i):
        try:
            events[i]['history'] = series_history(events[i], series)
        except Exception as ex:
            print(f'history {i}: {ex}')
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(history, recurring))
    print(f"series history for {sum(1 for i in recurring if events[i].get('history'))} of {len(recurring)} recurring events")
    new = [i for i in order if i not in seen]
    os.makedirs(WORK, exist_ok=True)
    with open(CANDIDATES, 'w') as fh:
        fh.write(f'# All {len(order)} candidate events ({len(new)} new since the last sweep, marked NEW), nearest end first. '
                 'Format: event id [days to first end, liquidity, APR = pays the holding reward] title :: market YES-mid; ...\n')
        fh.write('\n'.join(('NEW ' if i not in seen else '') + line(events[i], cands[i]) for i in order) + '\n')
    kevents, kcands, after = kalshi_scan(st, events, cands)
    full, glue = kalshi_order(order, cands, kcands, after)
    batches = write_batches(st, {**events, **kevents}, {**cands, **kcands}, full, seen, glue)
    st['seen'] = sorted(seen | set(events) | set(kevents))
    st['hold_events'] = len(hold_events)
    st['swept'] = dict(events=len(events), markets=sum(len(e['markets']) for e in events.values()))
    write(STATE, st)

    print(f"hunt scan {NOW:%Y-%m-%d %H:%M}: {len(picks)} picks repriced; swept {len(events)} events; "
          f"{len(hold_events)} events pay the APR reward")
    for p in picks:
        if p.get('closed'):
            print(f"RESOLVED {p['id']} {p['name']}: our {p['side']} {'won' if p['won'] else 'lost'} (moves to Resolved at build)")
    for p in picks:
        if p.get('held') and p.get('fair') is None and not p.get('closed'):
            h = p['held']
            print(f"FAIR NEEDED {p['id']} {p['name']} | held {p.get('outcome') or p['side']} {h['size']:,.0f} sh @ {h['avg']:.3f}, "
                  f"bid {px(p.get('bid'))} ask {px(p.get('ask'))}, ends {p['end']}")
    for p in picks:
        if p.get('closed') or p.get('fair') is None:
            continue
        why = []
        if p.get('err'):
            why.append(p['err'][:60])
        elif not p.get('ask'):
            why.append('no ask on the book')
        if p.get('ask') and p.get('prev_ask') and abs(p['ask'] - p['prev_ask']) >= REVIEW_MOVE:
            why.append(f"ask moved {(p['ask'] - p['prev_ask']) * 100:+.0f}¢")
        days = (datetime.date.fromisoformat(p['end']) - TODAY).days
        if days <= SOON_DAYS:
            why.append(f'ends in {days}d')
        e = econ(p)
        if e and weak(e) and not p.get('held'):
            why.append(f"edge gone ({weak(e)}), dropped at build unless the fair value changes")
        if p.get('held') and p.get('bid') and p['bid'] > p['fair']:
            why.append(f"held, bid {p['bid']:.3g} is above the fair value")
        if why:
            prev = f"{p['prev_ask']:.3g}→" if p.get('prev_ask') else ''
            ask = f"{p['ask']:.3g}" if p.get('ask') else '–'
            ret = f"{e['tot'] * 100:+.0f}% ({e['ann'] * 100:+,.0f}% a year)" if e else '–'
            print(f"REVIEW {p['id']} [{'; '.join(why)}] {p['name']} | {p['side']} ask {prev}{ask} fair {p['fair']:.2f} return {ret}"
                  f"{' | HELD' if p.get('held') else ''}")
    print(f'CANDIDATES {len(order)} events ({len(new)} new) -> {os.path.relpath(CANDIDATES, ROOT)}')
    fb = [b for b in batches if b['tier'] == 'focus']
    print(f"BATCHES {len(batches)} for the full review ({sum(b['events'] for b in batches)} events, "
          f"{sum(b['markets'] for b in batches)} markets): {len(fb)} focus batches first ({sum(b['events'] for b in fb)} "
          f"events, {sum(b['markets'] for b in fb)} markets), then {len(batches) - len(fb)} light "
          f"-> {os.path.relpath(BATCHES, ROOT)}/index.json")


# ---------------------------------------------------------------- edit the book

def cmd_list(a):
    st = load()
    rows = sorted(st['picks'], key=lambda p: -(econ(p) or {'ann': -9})['ann'])
    for p in rows:
        e = econ(p)
        fair = f"{p['fair']:.3f}" if p.get('fair') is not None else '  –  '
        print(f"{p['id']:>8} {p['side']:3} ask {p.get('ask') or '–':<6} fair {fair} "
              f"{(e['ann'] * 100 if e else 0):+7,.0f}%/yr {(e['tot'] * 100 if e else 0):+5.0f}% {p['end']} "
              f"{'APR ' if p.get('hold') else '    '}{'HELD ' if p.get('held') else '     '}"
              f"{p.get('tag') or '':14.14} {p['name']}")


def cmd_show(a):
    st = load()
    p = find(st, a.id)
    print(json.dumps({k: v for k, v in p.items() if k != 'smart'}, indent=1, ensure_ascii=False))
    print('return:', econ(p))
    m = get(f"{GAMMA}/markets/{p['id']}")
    print('\nquestion:', m.get('question'))
    print('rules:', (m.get('description') or '').strip()[:3000])


def cmd_peek(a):
    e = event_by_ref(a.event)
    print(f"{e['id']} {e['title']}  https://polymarket.com/event/{e['slug']}")
    ms = [m for m in e.get('markets') or [] if not m.get('closed')]
    for m in ms:
        bid, ask = m.get('bestBid'), m.get('bestAsk')
        no = f'NO ask ~{1 - float(bid):.3g}' if bid is not None else 'no YES bid'
        print(f"  {m['question']} | YES bid {bid} ask {ask} | {no} | ends {(m.get('endDate') or '')[:10]}"
              f"{' | APR' if m.get('holdingRewardsEnabled') else ''}")
    if ms:
        print('\nrules:', (ms[0].get('description') or '').strip()[:2500])


def cmd_set(a):
    st = load()
    p = find(st, a.id)
    if a.fair is not None:
        p['fair'] = a.fair
    for k in ('why', 'name', 'tag'):
        if getattr(a, k) is not None:
            p[k] = getattr(a, k)
    p['reviewed'] = str(TODAY)
    log_fair(p, 'set')
    write(STATE, st)
    e = econ(p)
    print(f"set {p['id']} {p['name']}: fair {p['fair']:.3f}, return {e['tot'] * 100:+.0f}% ({e['ann'] * 100:+,.0f}% a year)"
          if e else f"set {p['id']}")


def cmd_drop(a):
    st = load()
    p = find(st, a.id)
    if p.get('held'):
        sys.exit(f"{p['name']} is a held position: it stays in the book while held (change its fair value with `set`)")
    st['picks'].remove(p)
    st['dropped'].append(dict(p, reason=a.reason))
    write(STATE, st)
    print(f"dropped {p['id']} {p['name']}")


def new_pick(e, m, side, fair, why, name=None, tag=None, end=None):
    """A new pick for market m of Gamma event e, priced from the book now (used by `add` and by queued adds in pull)."""
    token = json.loads(m['clobTokenIds'])[0 if side == 'YES' else 1]
    p = dict(id=m['id'], cid=m['conditionId'], token=token, side=side, event=e['id'], q=m['question'],
             name=name or m['question'].rstrip('?'), url=f"https://polymarket.com/event/{e['slug']}",
             end=end or (m.get('endDate') or '')[:10], fair=fair, why=why, tag=tag or '',
             added=str(TODAY), reviewed=str(TODAY), prev_ask=None, prev_fair=None,
             hold=bool(m.get('holdingRewardsEnabled')), fee=(m.get('feeSchedule') or {}).get('rate'),
             icon=m.get('icon') or m.get('image') or '')
    p.update(book(token))
    p['priced'] = NOW.strftime('%Y-%m-%d %H:%M')
    p['hist'] = [add_event(p, 'hunt')]
    return p


def cmd_add(a):
    st = load()
    e = event_by_ref(a.event)
    words = a.question.lower().split()
    ms = ([m for m in e.get('markets') or [] if not m.get('closed') and m['id'] == a.question.strip()] or  # a market id
          [m for m in e.get('markets') or [] if not m.get('closed') and all(w in m['question'].lower() for w in words)])
    if len(ms) != 1:
        print(f"{len(ms)} open markets in event {e['id']} ({e.get('title')}) match {a.question!r}:")
        for m in e.get('markets') or []:
            if not m.get('closed'):
                print(f"  {m['question']}")
        sys.exit(1)
    m = ms[0]
    if any(p['id'] == m['id'] for p in st['picks']):
        sys.exit(f"already in the book as {m['id']}; use `set`")
    p = new_pick(e, m, a.side, a.fair, a.why, a.name, a.tag, a.end)
    st['picks'].append(p)
    write(STATE, st)
    x = econ(p)
    print(f"added {p['id']} {p['name']}: {a.side} ask {p['ask']} (${p['depth']} within 2¢), fair {a.fair}, "
          f"return {x['tot'] * 100:+.0f}%{' incl. APR reward' if p['hold'] else ''} ({x['ann'] * 100:+,.0f}% a year), "
          f"ends {p['end']}" if x else f"added {p['id']} {p['name']} (no ask on the book)")
    if x and weak(x):
        print(f"warning: {weak(x)} is under the bar ({MIN_ANN * 100:.0f}% a year and +{MIN_EDGE * 100:.0f}% to resolution), "
              "so build will drop it again")
    elif x and x['ann'] < MAIN_ANN:
        print(f"note: under {MAIN_ANN * 100:.0f}% a year: it opens the main list today as a new pick, "
              "then moves to the appendix")


def cmd_note(a):
    st = load()
    st['notes'].append(a.text)
    write(STATE, st)
    print(f"{len(st['notes'])} notes")


# ---------------------------------------------------------------- full review

def settle_date(s, end):
    """A review's expected settlement date as YYYY-MM-DD, kept only if it falls from today up to the day before the end."""
    try:
        d = str(datetime.date.fromisoformat(str(s)[:10])) if s else None
    except ValueError:
        return None
    return d if d and str(TODAY) <= d < end else None


def flag_sides(fair_yes, m, settles=None):
    """The sides of a review row (`m`: yes_bid, yes_ask, end, apr) that clear the main list's bars at a fair value of
    YES, as (econ, side, ask, fair of that side): at least REVIEW_GAP off the mid (closer is the reviewer's noise), then
    MAIN_ANN a year and MIN_EDGE to resolution, annualized to `settles` when the market is decided before its end."""
    if abs(fair_yes - (m['yes_bid'] + m['yes_ask']) / 2) < REVIEW_GAP:
        return []
    out = []
    for side, fair, ask in (('YES', fair_yes, m['yes_ask']), ('NO', 1 - fair_yes, 1 - m['yes_bid'])):
        if not 0 < ask < 1:
            continue
        x = econ(dict(ask=ask, fair=fair, end=settles or m['end'], hold=m['apr']))
        if x['ann'] >= MAIN_ANN and x['tot'] >= MIN_EDGE:
            out.append((x, side, ask, fair))
    return out


def write_checks(st, wanted, flags, diffs):
    """Write today's deep checks: the events behind the BOOK DIFF lines, then behind the FLAG lines by their best yearly
    rate, at most CHECK_MAX events, CHECK_EVENTS to a file (hunt/work/checks/cNNN.json, listed in index.json). A
    research subagent then looks again, carefully, at what the full review's quick pass claimed. Each event carries all
    its candidate markets with today's review, the ones to check marked "check": "book" or "flag".

    A FLAG market checked within CHECK_KEEP_DAYS whose mid hasn't moved REVIEW_MOVE since isn't checked again: it is
    listed in the index as `standing`, with the scan's prices, and verify judges it on that check. A rerun the same day
    rewrites the files but keeps today's results. Returns (checks, standing, events over the cap)."""
    idx_path = os.path.join(CHECKS, 'index.json')
    if os.path.exists(idx_path) and read(idx_path).get('day') != str(TODAY):
        shutil.rmtree(CHECKED, ignore_errors=True)
    shutil.rmtree(CHECKS, ignore_errors=True)
    os.makedirs(CHECKS)
    os.makedirs(CHECKED, exist_ok=True)
    held = st.get('checks') or {}
    reviews = st.get('reviews') or {}
    kind, todo, standing = {}, [], []
    for p, _, _ in diffs:
        _, e, _ = wanted[str(p['id'])]
        kind[str(p['id'])] = 'book'
        todo += [e['event']] if e['event'] not in todo else []
    for _, _, _, _, e, m, _ in flags:
        mid = str(m['id'])
        if mid in kind:  # both sides of a market can flag
            continue
        c = held.get(mid)
        if c and c['day'] < str(TODAY) and abs((m['yes_bid'] + m['yes_ask']) / 2 - c['mid']) < REVIEW_MOVE:
            kind[mid] = 'standing'
            standing.append(dict(market=mid, event=e['event'], day=c['day'], question=m['question'],
                                 yes_bid=m['yes_bid'], yes_ask=m['yes_ask'], end=m['end'], apr=m['apr']))
            continue
        kind[mid] = 'flag'
        todo += [e['event']] if e['event'] not in todo else []
    over = len(todo) - CHECK_MAX
    todo = todo[:CHECK_MAX]
    events = {}
    for _, e, _ in wanted.values():
        events.setdefault(e['event'], e)
    out = []
    for g in range(0, len(todo), CHECK_EVENTS):
        rows = []
        for i in todo[g:g + CHECK_EVENTS]:
            e, ms = events[i], []
            for m in e['markets']:
                r = reviews.get(str(m['id'])) or {}
                row = {k: v for k, v in m.items() if k != 'last_review'}
                if r.get('day') == str(TODAY):
                    row['review'] = dict(fair_yes=r['fair'], why=r['why'], **({'settles': r['settles']} if r.get('settles') else {}))
                if kind.get(str(m['id'])) in ('book', 'flag'):
                    row['check'] = kind[str(m['id'])]
                ms.append(row)
            rows.append(dict({k: v for k, v in e.items() if k not in ('markets', 'new', 'focus')}, markets=ms))
        name = f'c{g // CHECK_EVENTS + 1:03d}'
        write(os.path.join(CHECKS, name + '.json'), rows)
        marked = [m['check'] for r in rows for m in r['markets'] if m.get('check')]
        out.append(dict(id=name, file=os.path.relpath(os.path.join(CHECKS, name + '.json'), ROOT),
                        result=os.path.relpath(os.path.join(CHECKED, name + '.json'), ROOT), events=len(rows),
                        markets=len(marked), book=marked.count('book'), flag=marked.count('flag')))
    write(idx_path, dict(day=str(TODAY), checks=out, standing=standing, over=max(over, 0)))
    return out, standing, max(over, 0)


def cmd_verify(a):
    """Read the deep checks (hunt/work/checked/*.json) into the book and print what to act on.

    Each result file is a JSON list of {"market": <id>, "fair": <probability of YES>, "why": "<dated reasons>",
    "sources": ["<url>", ...]}, plus "settles" as in ingest. A checked fair value replaces the day's review (so
    tomorrow's review starts from it) and is kept in st['checks'] for CHECK_KEEP_DAYS. Prints ADD for FLAG markets
    whose checked fair value still clears the main list's bars at the scan's prices, NO EDGE for those that don't,
    BOOK SET or BOOK KEEP for BOOK DIFF picks, and UNCHECKED for marked markets without a result (rerun that check).
    FLAG markets that stand on an earlier check (ingest's index, `standing`) are judged on it at today's prices."""
    st = load()
    idx_path = os.path.join(CHECKS, 'index.json')
    if not os.path.exists(idx_path) or read(idx_path).get('day') != str(TODAY):
        sys.exit('no deep checks from today: run `python3 hunt/hunt.py ingest` first')
    idx = read(idx_path)
    wanted = {}  # market id -> (check id, event row, market row)
    for c in idx['checks']:
        for e in read(os.path.join(ROOT, c['file'])):
            for m in e['markets']:
                if m.get('check'):
                    wanted[str(m['id'])] = (c['id'], e, m)
    checks, reviews = st.setdefault('checks', {}), st.setdefault('reviews', {})
    got, bad = 0, []
    for f in sorted(glob.glob(os.path.join(CHECKED, '*.json'))):
        try:
            rows = read(f)
        except Exception as ex:
            bad.append(f'{os.path.basename(f)}: not JSON ({ex})')
            continue
        for r in rows if isinstance(rows, list) else [rows]:
            try:
                mid, fair, why = str(r['market']), float(r['fair']), str(r['why']).strip()
            except Exception:
                bad.append(f'{os.path.basename(f)}: {str(r)[:120]}')
                continue
            if mid not in wanted or not 0 <= fair <= 1 or not why:
                bad.append(f'{os.path.basename(f)}: {str(r)[:120]}')
                continue
            _, e, m = wanted[mid]
            fair = round(min(max(fair, 0.001), 0.999), 4)
            src = [str(u)[:300] for u in r.get('sources') or [] if isinstance(u, str)][:6]
            settles = settle_date(r.get('settles') or (m.get('review') or {}).get('settles'), m['end'])  # else the review's
            checks[mid] = dict(day=str(TODAY), fair=fair, why=why, mid=round((m['yes_bid'] + m['yes_ask']) / 2, 4),
                               event=e['event'], kind=m['check'], sources=src, **({'settles': settles} if settles else {}))
            if (reviews.get(mid) or {}).get('day') == str(TODAY):
                rv = reviews[mid]
                rv.update(fair=fair, why=why, checked=str(TODAY))
                rv.pop('settles', None)
                if settles:
                    rv['settles'] = settles
            got += 1
    cutoff = str(TODAY - datetime.timedelta(days=CHECK_KEEP_DAYS))
    for mid in [k for k, c in checks.items() if c['day'] < cutoff]:
        del checks[mid]

    book = {str(p['id']): p for p in st['picks']}
    adds, noedge, sets, keeps, missing = [], [], [], [], []
    for mid, (cid, e, m) in wanted.items():
        c = checks.get(mid)
        if not c or c['day'] != str(TODAY):
            missing.append((cid, m))
        elif m['check'] == 'book':
            p = book.get(mid)
            if p and p.get('fair') is not None:
                ours = c['fair'] if p['side'] == 'YES' else 1 - c['fair']
                (sets if abs(ours - p['fair']) >= REVIEW_GAP else keeps).append((p, ours, c))
        else:
            sides = flag_sides(c['fair'], m, c.get('settles'))
            if sides:
                adds += [(x, side, ask, fair, e['event'], m, c, 'today') for x, side, ask, fair in sides]
            else:
                noedge.append((m, c, (m.get('review') or {}).get('fair_yes')))
    for s in idx.get('standing') or []:
        c = checks.get(s['market'])
        if not c:
            continue
        m = dict(s, id=s['market'])
        sides = flag_sides(c['fair'], m, c.get('settles'))
        if sides:
            adds += [(x, side, ask, fair, s['event'], m, c, f"checked {c['day']}") for x, side, ask, fair in sides]
    adds.sort(key=lambda a: -a[0]['ann'])
    rv = st.setdefault('review', {})
    if rv.get('day') == str(TODAY):
        rv.update(checked=sum(1 for mid in wanted if (checks.get(mid) or {}).get('day') == str(TODAY)), adds=len(adds))
    write(STATE, st)

    print(f"verify: {got} results read; checked today: {len(wanted) - len(missing)} of {len(wanted)} markets "
          f"({sum(1 for v in wanted.values() if v[2]['check'] == 'book')} BOOK DIFF); {len(idx.get('standing') or [])} "
          f"standing; {len(adds)} ADD, {len(noedge)} NO EDGE, {len(sets)} BOOK SET, {len(keeps)} BOOK KEEP, "
          f"{len(bad)} rejected")
    for cid in sorted({cid for cid, _ in missing}):
        ms = [m for c, m in missing if c == cid]
        print(f"UNCHECKED {cid}: {len(ms)} markets without a check today (rerun this check): "
              + '; '.join(f"{m['id']} {m['question'][:60]}" for m in ms[:5]))
    for line in bad[:20]:
        print(f'REJECTED {line}')
    for x, side, ask, fair, ev, m, c, when in adds:
        s = c.get('settles')
        print(f"ADD {x['ann'] * 100:+,.0f}%/yr {x['tot'] * 100:+.0f}% {side} ask ~{ask:.3g} fair {fair:.3f} ends {m['end']}"
              f"{f' settles ~{s}' if s else ''}{' APR' if m['apr'] else ''} ({when}) | add {ev} {m['id']} --side {side} "
              f"--fair {fair:.3f}{f' --end {s}' if s else ''} | {m['question']} | {c['why']}"
              f"{' | ' + ' '.join(c['sources'][:3]) if c.get('sources') else ''}")
    for m, c, was in noedge:
        print(f"NO EDGE {m['id']} {m['question'][:80]}: checked {c['fair']:.3f}"
              f"{f', review {was:.3f}' if was is not None else ''}, mid {(m['yes_bid'] + m['yes_ask']) / 2:.3f} | {c['why']}")
    for p, ours, c in sets:
        print(f"BOOK SET {p['id']} {p['name']}: book {p['side']} fair {p['fair']:.3f}, checked {ours:.3f} | set {p['id']} "
              f"--fair {ours:.3f} | {c['why']}")
    for p, ours, c in keeps:
        print(f"BOOK KEEP {p['id']} {p['name']}: book {p['side']} fair {p['fair']:.3f}, checked {ours:.3f} | {c['why']}")


def cmd_ingest(a):
    """Read the research subagents' fair values (hunt/work/reviews/*.json) into the book and print what to act on.

    Each result file is a JSON list of {"market": <market id>, "fair": <probability of YES>, "why": "<dated reason>"},
    plus "settles": "YYYY-MM-DD" where the market will most likely be decided well before its end date (it hangs on a
    scheduled launch, vote or ruling, and the end date is only a backstop); returns are then annualized to that date.
    A Kalshi market's result also says how its rules relate to its twin's ("twin": one of TWIN_RELS) and to each
    related market's ("related": {"<Polymarket id>": one of TWIN_RELS}).
    Prints MISSING for batches with markets not reviewed today (rerun those), FLAG for markets outside the book where
    either side clears the main list's bars at today's prices, and BOOK DIFF where a review disagrees with a pick.
    """
    st = load()
    idx_path = os.path.join(BATCHES, 'index.json')
    if not os.path.exists(idx_path) or read(idx_path).get('day') != str(TODAY):
        sys.exit('no batches from today: run `python3 hunt/hunt.py scan` first')
    wanted = {}  # market id -> (batch id, event row, market row)
    for b in read(idx_path)['batches']:
        for e in read(os.path.join(ROOT, b['file'])):
            for m in e['markets']:
                wanted[str(m['id'])] = (b['id'], e, m)
    reviews = st.setdefault('reviews', {})
    got, bad = 0, []
    for f in sorted(glob.glob(os.path.join(REVIEWS, '*.json'))):
        try:
            rows = read(f)
        except Exception as ex:
            bad.append(f'{os.path.basename(f)}: not JSON ({ex})')
            continue
        for r in rows if isinstance(rows, list) else [rows]:
            try:
                mid, fair, why = str(r['market']), float(r['fair']), str(r['why']).strip()
            except Exception:
                bad.append(f'{os.path.basename(f)}: {str(r)[:120]}')
                continue
            if mid not in wanted or not 0 <= fair <= 1 or not why:
                bad.append(f'{os.path.basename(f)}: {str(r)[:120]}')
                continue
            q = wanted[mid][2]  # the scan's prices: the next scan measures moves since this review from its mid
            reviews[mid] = dict(fair=round(min(max(fair, 0.001), 0.999), 4), why=why, day=str(TODAY),
                                event=wanted[mid][1]['event'], mid=round((q['yes_bid'] + q['yes_ask']) / 2, 4))
            settles = settle_date(r.get('settles'), wanted[mid][2]['end'])
            if settles:
                reviews[mid]['settles'] = settles
            if mid.startswith('K:') and wanted[mid][2].get('twin') and r.get('twin') in TWIN_RELS:
                reviews[mid]['twin'] = r['twin']  # how its rules compare with its Polymarket twin's
            near = {str(x['id']) for x in wanted[mid][2].get('related') or []}
            if mid.startswith('K:') and near and isinstance(r.get('related'), dict):  # ... and its related markets'
                rel = {str(pid): dict(rel=x) for pid, x in r['related'].items() if str(pid) in near and x in TWIN_RELS}
                if rel:
                    reviews[mid]['related'] = rel
            got += 1
    cutoff = str(TODAY - datetime.timedelta(days=REVIEW_KEEP_DAYS))
    for mid in [k for k, r in reviews.items() if r['day'] < cutoff]:
        del reviews[mid]

    today = {mid: reviews[mid] for mid in wanted if reviews.get(mid, {}).get('day') == str(TODAY)}
    missing = Counter(b for mid, (b, _, _) in wanted.items() if mid not in today)
    size = Counter(b for b, _, _ in wanted.values())
    book = {p['id']: p for p in st['picks']}
    flags, diffs = [], []
    for mid, r in today.items():
        if mid.startswith('K:'):  # Kalshi markets: kalshi_lists() below, at Kalshi's prices with its fee
            continue
        _, e, m = wanted[mid]
        p = book.get(mid)
        if p:
            if p.get('fair') is not None:
                ours = r['fair'] if p['side'] == 'YES' else 1 - r['fair']
                if abs(ours - p['fair']) >= REVIEW_GAP:
                    diffs.append((p, ours, r))
            continue
        flags += [(x, side, ask, fair, e, m, r) for x, side, ask, fair in flag_sides(r['fair'], m, r.get('settles'))]
    flags.sort(key=lambda f: -f[0]['ann'])
    checks, standing, over = write_checks(st, wanted, flags, diffs)
    where = {str(m['id']): c['id'] for c in checks for e in read(os.path.join(ROOT, c['file'])) for m in e['markets']
             if m.get('check')}
    stood = {x['market']: x['day'] for x in standing}
    kq = {mid: dict(yes_bid=m['yes_bid'], yes_ask=m['yes_ask'], no_ask=m.get('no_ask'))
          for mid, (_, _, m) in wanted.items() if mid.startswith('K:')}
    pq = {mid: dict(bid=m['yes_bid'], ask=m['yes_ask']) for mid, (_, _, m) in wanted.items() if not mid.startswith('K:')}
    kl = kalshi_lists(st, kq, pq, since=str(TODAY))
    st['review'] = dict(day=str(TODAY), markets=len(today), of=len(wanted),
                        events=len({wanted[mid][1]['event'] for mid in today}),
                        of_events=len({e['event'] for _, e, _ in wanted.values()}), flags=len(flags), diffs=len(diffs),
                        kalshi=sum(1 for mid in today if mid.startswith('K:')), kalshi_of=len(kq),
                        kflags=len(kl['picks']), pairs=len(kl['pairs']),
                        checks=len(where), standing=len(standing))
    write(STATE, st)

    rv = st['review']
    print(f"ingest: {got} results read; reviewed today: {rv['markets']} of {rv['of']} markets in {rv['events']} of "
          f"{rv['of_events']} events; {len(flags)} FLAG, {len(diffs)} BOOK DIFF, {len(bad)} rejected")
    for b in sorted(missing):
        print(f'MISSING {b}: {missing[b]} of {size[b]} markets without a review today (rerun this batch)')
    for line in bad[:20]:
        print(f'REJECTED {line}')
    for x, side, ask, fair, e, m, r in flags:
        s, mid = r.get('settles'), str(m['id'])
        chk = (f'check {where[mid]}' if mid in where else f'checked {stood[mid]}, stands' if mid in stood
               else 'not checked (over the cap)')
        print(f"FLAG {x['ann'] * 100:+,.0f}%/yr {x['tot'] * 100:+.0f}% {side} ask ~{ask:.3g} fair {fair:.3f} ends {m['end']}"
              f"{f' settles ~{s}' if s else ''}{' APR' if m['apr'] else ''} | {chk} | add {e['event']} {m['id']}"
              f"{f' --end {s}' if s else ''} | {m['question']} | {r['why']}")
    for p, ours, r in diffs:
        print(f"BOOK DIFF {p['id']} {p['name']}: book {p['side']} fair {p['fair']:.3f}, review {ours:.3f} | "
              f"check {where.get(str(p['id']), '-')} | {r['why']}")
    print(f"CHECKS {len(checks)} deep checks ({sum(c['events'] for c in checks)} events: {sum(c['book'] for c in checks)} "
          f"BOOK DIFF and {sum(c['flag'] for c in checks)} FLAG markets) -> {os.path.relpath(CHECKS, ROOT)}/index.json; "
          f"{len(standing)} FLAG markets stand on a check from the last {CHECK_KEEP_DAYS} days; {over} FLAG events over "
          f"the cap of {CHECK_MAX}")
    print(f"kalshi: {rv['kalshi']} of {rv['kalshi_of']} Kalshi markets reviewed today; {len(kl['picks'])} KFLAG, "
          f"{len(kl['pairs'])} PAIR, {len(kl['cheaper'])} CHEAPER")
    for x in kl['picks']:
        print(f"KFLAG {x['ann'] * 100:+,.0f}%/yr {x['tot'] * 100:+.0f}% {x['side']} cost ~{x['cost']:.3f} (ask {x['ask']:.3g} "
              f"+ fee) fair {x['fair']:.3f} ends {x['end']} | kpeek {x['id']} | {x['name']} | {x['why']}")
    for x in kl['pairs']:
        print(f"PAIR {x['ann'] * 100:+,.0f}%/yr {x['tot'] * 100:+.1f}% cost {x['cost']:.3f}: Kalshi {x['kside']} "
              f"{x['kcost']:.3f} + Polymarket {x['pside']} {x['pcost']:.3f} ({x['rel']}) ends {x['end']} | kpeek {x['id']}"
              f"{f' --pid {x['pid']}' if x['kind'] == 'related' else ''} | "
              f"{x['name']} ~ {x['pq']}")
    for x in kl['cheaper']:
        print(f"CHEAPER {x['pick']} {x['pname']}: {x['side']} Polymarket ask {x['pask']:.3g}, Kalshi {x['kcost']:.3f} with "
              f"its fee ({x['save'] * 100:.1f}¢ less) | kpeek {x['id']}")


# ---------------------------------------------------------------- Kalshi

TWIN_RELS = ('same', 'wider', 'narrower', 'either', 'exclusive', 'different')  # a Kalshi market's rules against a
# Polymarket market's (its twin's or a related one's): how the Kalshi YES compares with the Polymarket YES
REL_TEXT = {'same': 'same rules', 'wider': 'Kalshi YES covers more', 'narrower': 'Polymarket YES covers more',
            'either': 'one YES always comes true', 'exclusive': "the two YES can't both come true"}
PAIR_WAYS = {  # the (Kalshi side, Polymarket side) pairs that pay at least $1 together, by relation
    'same': (('YES', 'NO'), ('NO', 'YES')),  # one of the two pays, whichever way it goes
    'wider': (('YES', 'NO'),),               # Kalshi YES contains Polymarket YES: $2 when only the Kalshi YES comes true
    'narrower': (('NO', 'YES'),),            # Polymarket YES contains Kalshi YES: $2 when only the Polymarket YES does
    'either': (('YES', 'YES'),),             # Kalshi NO means Polymarket YES: $2 when both YES come true
    'exclusive': (('NO', 'NO'),),            # Kalshi YES means Polymarket NO: $2 when neither YES comes true
}


def rel_how(rel):
    """A pair's payout in words, by its relation."""
    return {'same': 'Same question on both: one leg pays $1, whichever way it goes.',
            'wider': "Pays $1, or $2 if only Kalshi's wider YES comes true.",
            'narrower': "Pays $1, or $2 if only Polymarket's wider YES comes true.",
            'either': 'One of the two YES always comes true: pays $1, or $2 if both do.',
            'exclusive': "The two YES can't both come true: pays $1, or $2 if neither does."}.get(rel, '')


def pair_key(ticker, pid, twin):
    """A pair's id on /pairs/ and in the pair bot: the Kalshi ticker for a market and its twin, "<ticker>|<Polymarket
    id>" for a market and a related one, so one Kalshi market can pair with several Polymarket markets."""
    return ticker if pid == twin else f'{ticker}|{pid}'


def legs_of(r, k):
    """The Polymarket markets a reviewed Kalshi market pairs with: [(Polymarket id, relation, checked, rejected, why,
    kind)], its twin first, then its related markets. r: its review; k: its scan record (twin, related)."""
    out = []
    if k.get('twin') and r.get('twin'):
        out.append((k['twin'], r['twin'], rules_checked(r), r.get('rejected'), r.get('twin_why') or r.get('why'), 'twin'))
    for pid, x in ((r.get('related') or {}).items()):
        if pid in (k.get('related') or ()):
            out.append((pid, x.get('rel'), bool(x.get('checked')), r.get('rejected') or x.get('rejected'),
                        x.get('why') or '', 'related'))
    return out


def rules_checked(r):
    """Whether the routine itself confirmed how a Kalshi review's market compares with its twin: a full check (kset with
    --fair) or one of the rules only (kset --twin without --fair, for kcheck's pairs). Either lasts until the next
    night's review replaces it."""
    return bool(r and (r.get('checked') or r.get('twin_checked')))


def kalshi_costs(k, q):
    """((YES cost, YES ask), (NO cost, NO ask)) of Kalshi market k at quotes q; a cost is the ask plus Kalshi's taker
    fee, None where nobody sells."""
    ya, na = q.get('yes_ask'), q.get('no_ask')
    if na is None and q.get('yes_bid'):
        na = 1 - q['yes_bid']
    c = lambda x: kalshi.cost(x, k.get('mult', 1)) if x is not None and 0 < x < 1 else None
    return (c(ya), ya), (c(na), na)


def kalshi_lists(st, kq, pq, since=None):
    """The Kalshi part's three lists at quotes kq (Kalshi, by "K:" id) and pq (Polymarket YES bid and ask, by market id).

      picks:   Kalshi markets where a side clears the main list's bars (MAIN_ANN a year, MIN_EDGE to resolution) after
               Kalshi's fee, at the review's fair value: one the routine confirmed (kset), or the reviewer's own where it
               is REVIEW_GAP or more off Kalshi's mid, like a FLAG line.
      pairs:   a Kalshi leg and a Polymarket leg of its twin or of a related market that together pay at least $1
               whatever happens, both with their taker fees, for at least PAIR_MIN under $1 and PAIR_ANN a year. The
               relation says which sides (PAIR_WAYS): same rules either way round; where one market's YES covers more
               cases ("wider"), its YES with the other's NO, which pays $2 when only the wider YES comes true; one YES
               always true ("either"), both YES; both never true ("exclusive"), both NO.
      cheaper: book picks whose twin with the same rules costs CHEAPER_MIN or more less on Kalshi, fees included.

    Reviews from before `since` (YYYY-MM-DD) are left out, and so are those the routine rejected (kset --reject)."""
    K = st.get('kalshi') or {}
    ks, tws, reviews = K.get('markets') or {}, K.get('twins') or {}, st.get('reviews') or {}
    fresh = lambda r: r and not r.get('rejected') and (not since or r['day'] >= since)
    picks, pairs, cheaper, by_twin = [], [], [], {}
    for kid, k in ks.items():
        r, q = reviews.get(kid), kq.get(kid)
        if not fresh(r) or not q:
            continue
        (yc, ya), (nc, na) = kalshi_costs(k, q)
        end = r.get('settles') or k['end']
        mid = (q['yes_bid'] + q['yes_ask']) / 2 if q.get('yes_bid') and q.get('yes_ask') else None
        rel, pid = r.get('twin'), k.get('twin')
        p, t = pq.get(pid), tws.get(pid)
        if rel == 'same' and t:
            by_twin[pid] = kid
        if r.get('checked') or (mid is not None and abs(r['fair'] - mid) >= REVIEW_GAP):
            for side, fair, c, ask in (('YES', r['fair'], yc, ya), ('NO', 1 - r['fair'], nc, na)):
                if c is None:
                    continue
                x = econ(dict(ask=c, fair=fair, end=end, hold=False))
                if x['ann'] < MAIN_ANN or x['tot'] < MIN_EDGE:
                    continue
                poly = None  # the same side on Polymarket, where the twin has the same rules
                if rel == 'same' and p and t:
                    pa = p.get('ask') if side == 'YES' else (1 - p['bid'] if p.get('bid') else None)
                    poly = poly_cost(pa, t.get('fee')) if pa else None
                picks.append(dict(id=kid, name=k['name'], url=k['url'], side=side, ask=ask, cost=c, fair=fair, end=end,
                                  tot=x['tot'], ann=x['ann'], checked=bool(r.get('checked')), why=r['why'], oi=k['oi'],
                                  poly=poly, purl=t['url'] if rel == 'same' and t else None))
        for lpid, lrel, checked, rejected, _, kind in legs_of(r, k):  # its twin, then its related markets
            lp, lt = pq.get(lpid), tws.get(lpid)
            if not lp or not lt or rejected:
                continue
            for kside, pside in PAIR_WAYS.get(lrel, ()):
                kc, kask = (yc, ya) if kside == 'YES' else (nc, na)
                pask = lp.get('ask') if pside == 'YES' else (1 - lp['bid'] if lp.get('bid') else None)
                if not kc or not pask or not 0 < pask < 1:
                    continue
                pc = poly_cost(pask, lt.get('fee'))
                c = kc + pc
                if c >= 1:
                    continue
                last = max(k['end'], lt['end'])  # the money is back when the later leg pays
                tot = 1 / c - 1
                ann = per_year(tot, max((datetime.date.fromisoformat(last) - TODAY).days, 1))
                if tot >= PAIR_MIN and ann >= PAIR_ANN:
                    pairs.append(dict(id=kid, key=pair_key(k['ticker'], lpid, k.get('twin')), kind=kind, name=k['name'],
                                      url=k['url'], pid=lpid, pq=lt['q'], purl=lt['url'], rel=lrel, kside=kside,
                                      kask=kask, kcost=kc, pside=pside, pask=pask, pcost=pc, cost=c, tot=tot, ann=ann,
                                      end=last, checked=checked))
    for b in st['picks']:
        kid = by_twin.get(b['id'])
        if not kid or b.get('closed') or not b.get('ask') or b.get('fair') is None:
            continue
        (yc, ya), (nc, na) = kalshi_costs(ks[kid], kq[kid])
        kc, ka = (yc, ya) if b['side'] == 'YES' else (nc, na)
        pc = poly_cost(b['ask'], b.get('fee'))
        if kc and kc <= pc - CHEAPER_MIN:
            x = econ(dict(ask=kc, fair=b['fair'], end=b['end'], hold=False))
            cheaper.append(dict(id=kid, kname=ks[kid]['name'], url=ks[kid]['url'], pick=b['id'], pname=b['name'],
                                purl=b['url'], side=b['side'], pask=b['ask'], pcost=pc, kask=ka, kcost=kc, save=pc - kc,
                                tot=x['tot'], ann=x['ann'], hold=bool(b.get('hold')), held=bool(b.get('held'))))
    picks.sort(key=lambda x: -x['ann'])
    pairs.sort(key=lambda x: -x['ann'])
    cheaper.sort(key=lambda x: -x['save'])
    return dict(picks=picks, pairs=pairs, cheaper=cheaper)


def kalshi_now(st):
    """kalshi_lists() at live prices for build: Kalshi's quotes for every candidate with a recent review, Gamma's for
    the Polymarket twins and related markets. Where a fetch fails, the scan's prices stand in. None if the last scan found no Kalshi data or
    none of it has a review from the last two days."""
    K = st.get('kalshi') or {}
    if not K.get('markets'):
        return None
    reviews = st.get('reviews') or {}
    since = str(TODAY - datetime.timedelta(days=2))
    want = [kid for kid in K['markets'] if (reviews.get(kid) or {}).get('day', '') >= since]
    if not want:  # Kalshi swept but not reviewed yet (its first morning): no part until there are fair values
        return None
    kq = {kid: K['markets'][kid] for kid in want}
    at = K.get('at')
    try:
        live = kalshi.quotes([K['markets'][kid]['ticker'] for kid in want])
        kq = {kid: live[K['markets'][kid]['ticker']] for kid in want
              if live.get(K['markets'][kid]['ticker'], {}).get('status') in ('active', 'open')}
        at = at_now()
    except Exception as e:
        print(f"kalshi: live prices unavailable ({e!r}); the Kalshi part uses the scan's from {K.get('at')}")
    pq = {pid: dict(bid=t['bid'], ask=t['ask']) for pid, t in (K.get('twins') or {}).items()}
    ids = sorted({pid for kid in want for pid in [K['markets'][kid].get('twin')] + (K['markets'][kid].get('related') or [])
                  if pid})
    try:
        for i in range(0, len(ids), 40):
            for m in get(f"{GAMMA}/markets?limit=50&" + '&'.join(f'id={x}' for x in ids[i:i + 40])) or []:
                if m.get('bestBid') is not None and m.get('bestAsk') is not None and not m.get('closed'):
                    pq[m['id']] = dict(bid=float(m['bestBid']), ask=float(m['bestAsk']))
    except Exception as e:
        print(f"kalshi: Polymarket twin prices unavailable ({e!r}); using the scan's")
    out = kalshi_lists(st, kq, pq, since=since)
    out.update(at=at, swept=K.get('swept') or {}, reviewed=len(kq))
    return out


def kid_of(ref):
    ref = ref.strip()
    return ref if ref.startswith('K:') else 'K:' + ref.upper()


def cmd_kpeek(a):
    """One Kalshi market: its rules and live prices (with the fee), its review, and its Polymarket twin's rules and
    prices (--pid: a related market's instead), plus a line for each related market."""
    st = load()
    kid = kid_of(a.ticker)
    m = kalshi.get(f"{kalshi.API}/markets/{urllib.parse.quote(kid[2:])}")['market']
    k = ((st.get('kalshi') or {}).get('markets') or {}).get(kid) or {}
    (yc, ya), (nc, na) = kalshi_costs(k or {'mult': 1}, dict(yes_bid=kalshi._f(m.get('yes_bid_dollars')),
                                                            yes_ask=kalshi._f(m.get('yes_ask_dollars')),
                                                            no_ask=kalshi._f(m.get('no_ask_dollars'))))
    print(f"{kid}  {m.get('title')}  [{m.get('yes_sub_title') or ''}]  status {m.get('status')}, closes {m.get('close_time')}")
    print(f"  YES bid {m.get('yes_bid_dollars')} ask {ya} -> costs {yc and round(yc, 4)} with the fee; "
          f"NO bid {m.get('no_bid_dollars')} ask {na} -> costs {nc and round(nc, 4)}; "
          f"open interest {m.get('open_interest_fp')}, volume {m.get('volume_fp')}; fee x{k.get('mult', 1)}")
    print(f"  {k.get('url') or kalshi.url(m.get('event_ticker', '').split('-')[0], m.get('event_ticker'))}")
    print(f"RULES: {m.get('rules_primary')}\n{m.get('rules_secondary') or ''}")
    r = (st.get('reviews') or {}).get(kid)
    if r:
        print(f"REVIEW {r['day']}: fair YES {r['fair']}"
              f"{' (checked)' if r.get('checked') else ' (rules checked)' if r.get('twin_checked') else ''}"
              f"{', twin ' + r['twin'] if r.get('twin') else ''}{', REJECTED: ' + r['rejected'] if r.get('rejected') else ''}"
              f" | {r['why']}")
    show = a.pid or k.get('twin')
    if show:
        p = get(f"{GAMMA}/markets/{show}")
        t = st['kalshi']['twins'].get(show) or {}
        what = (f"TWIN (match score {k.get('score')})" if show == k.get('twin') else
                f"RELATED ({((r or {}).get('related') or {}).get(show, {}).get('rel') or 'not reviewed'})")
        print(f"{what}: Polymarket {show} {p.get('question')} | YES bid {p.get('bestBid')} "
              f"ask {p.get('bestAsk')}, ends {(p.get('endDate') or '')[:10]}, fee rate {t.get('fee')} | {t.get('url')}")
        print(f"{what.split()[0]} RULES: {(p.get('description') or '').strip()[:2500]}")
    others = [pid for pid in k.get('related') or [] if pid != show]
    for pid in others:  # the rest, one line each: kpeek <ticker> --pid <id> prints one with its rules
        t = st['kalshi']['twins'].get(pid) or {}
        x = ((r or {}).get('related') or {}).get(pid) or {}
        print(f"RELATED {pid}: {t.get('q')} | reviewer: {x.get('rel') or 'not reviewed'}"
              f"{' (checked)' if x.get('checked') else ''} | kpeek {kid} --pid {pid}")


def cmd_kset(a):
    """Confirm a Kalshi market's review after checking it (fair value of YES, how its rules compare with its twin's), or
    set it aside for today with --reject. With --twin and --why but no --fair it confirms the rules relation only (a
    pair from kcheck): the pair counts as checked, the reviewer's fair value stays unconfirmed. With --pid it does that
    (or --reject) for the pair with one of the market's related Polymarket markets instead. The next day's review
    replaces all of these."""
    st = load()
    kid = kid_of(a.ticker)
    k = ((st.get('kalshi') or {}).get('markets') or {}).get(kid)
    if not k:
        sys.exit(f'{kid} is not among the Kalshi candidates of the last scan')
    reviews = st.setdefault('reviews', {})
    r = reviews.get(kid)
    if a.pid:  # a related market's pair: its rules relation, or --reject for that pair only
        if a.pid not in (k.get('related') or []):
            sys.exit(f"{a.pid} is not among {kid}'s related Polymarket markets ({', '.join(k.get('related') or []) or 'none'})")
        if not r:
            sys.exit(f'{kid} has no review today: run ingest first')
        x = r.setdefault('related', {}).setdefault(a.pid, {})
        if a.reject:
            x.update(rejected=a.reject, day=str(TODAY))
            x.pop('checked', None)
        else:
            if not (a.twin and a.why) or a.fair is not None:
                sys.exit('kset --pid needs --twin <relation> and --why (and no --fair), or --reject')
            x.update(rel=a.twin, checked=str(TODAY), why=a.why)
            x.pop('rejected', None)
        write(STATE, st)
        print(f"{kid} with Polymarket {a.pid}: " + (f'rejected: {a.reject}' if a.reject else
              f"rules checked, {a.twin}{' (no pair: it leaves the pairs list)' if a.twin not in REL_TEXT else ''}"))
        return
    if a.reject:
        if not r:
            sys.exit(f'{kid} has no review to reject')
        r.update(rejected=a.reject, day=str(TODAY))
        r.pop('checked', None)
        r.pop('twin_checked', None)
    elif a.fair is None and a.twin:
        if not r:
            sys.exit(f'{kid} has no review whose rules relation to confirm (give --fair and --why for a full check)')
        if not a.why:
            sys.exit('kset --twin without --fair needs --why (how the two rule texts compare)')
        if not k.get('twin'):
            sys.exit(f'{kid} has no Polymarket twin')
        r.update(twin=a.twin, twin_checked=str(TODAY), twin_why=a.why)  # a rejection, if any, stands
        write(STATE, st)
        print(f"{kid} rules checked, twin {a.twin}{' (no pair: it leaves the pairs list)' if a.twin not in REL_TEXT else ''}")
        return
    else:
        if a.fair is None or not a.why:
            sys.exit('kset needs --fair and --why (or --reject)')
        r = dict(r or {}, fair=a.fair, why=a.why, day=str(TODAY), checked=True, event=k['event'])
        r.pop('rejected', None)
        if a.twin:
            if not k.get('twin'):
                sys.exit(f'{kid} has no Polymarket twin')
            r['twin'] = a.twin
        reviews[kid] = r
    write(STATE, st)
    (yc, _), (nc, _) = kalshi_costs(k, k)
    for side, fair, c in (('YES', r['fair'], yc), ('NO', 1 - r['fair'], nc)):
        x = econ(dict(ask=c, fair=fair, end=r.get('settles') or k['end'], hold=False)) if c else None
        if x and not a.reject:
            print(f"  {side}: costs {c:.3f} at the scan's prices, fair {fair:.3f}: {x['tot'] * 100:+.1f}% "
                  f"({x['ann'] * 100:+,.0f}% a year)")
    print(f"{kid} {'rejected: ' + a.reject if a.reject else 'checked'}{', twin ' + r['twin'] if r.get('twin') else ''}")


# ---------------------------------------------------------------- pairs you hold

PAIR_TOL = 0.01  # a held pair is unbalanced when its legs differ by 1+ contract and more than this share of the larger


def pair_ok(kside, pside, rel):
    """Whether a Kalshi side and a Polymarket side pay at least $1 together, given how the Kalshi YES compares with the
    Polymarket YES (PAIR_WAYS)."""
    return (kside, pside) in PAIR_WAYS.get(rel, ())


def held_legs(x):
    """A held pair's Polymarket legs, x = st['pairs'][Kalshi ticker]: x['legs'], each dict(pid, rel, why, at, auto). One
    Kalshi position can hedge several Polymarket positions (its twin and related markets). A record from before legs
    (its own pid, rel, why, at, auto) becomes its one leg, in place."""
    if 'legs' not in x:
        x['legs'] = ([dict(pid=x.pop('pid'), rel=x.pop('rel', None), why=x.pop('why', ''), at=x.pop('at', None),
                           auto=x.pop('auto', False))] if x.get('pid') else [])
    return x['legs']


def note_paired(st):
    """Every market that has been part of a held pair, in st['paired']: 'poly' maps the Polymarket leg's token (the
    side held) to dict(pid, cid, ticker, name, side, url, since), 'kalshi' the Kalshi ticker to dict(name, url, end,
    since). Once paired, always: a pair that closes or loses a leg keeps its history there, so the brief's Positions
    and Profit/Loss leave those markets out for good and the pairs page has their P/L. Only `pair --drop` takes a leg
    out (unpair())."""
    reg = st.setdefault('paired', {})
    poly, kal = reg.setdefault('poly', {}), reg.setdefault('kalshi', {})
    byid = {p['id']: p for p in st.get('resolved', []) + st['picks']}
    for t, x in (st.get('pairs') or {}).items():
        legs = held_legs(x)
        if not legs:
            continue
        k = kal.setdefault(t, dict(since=min(l.get('at') or at_now() for l in legs)))
        k.update(name=x.get('kname') or k.get('name') or t, url=x.get('kurl') or k.get('url'), end=x.get('kend') or k.get('end'))
        for l in legs:
            p = byid.get(l['pid'])
            if not p or not p.get('token'):
                continue
            poly.setdefault(p['token'], dict(since=l.get('at') or at_now())).update(
                pid=l['pid'], cid=p.get('cid'), ticker=t, name=p['name'], side=p['side'], url=p.get('url'))


def unpair(st, t, pid=None):
    """`pair --drop`: the leg `pid` of Kalshi ticker t, or without one the whole pair, out of st['paired'] again."""
    reg = st.get('paired') or {}
    poly = reg.get('poly') or {}
    for tok in [k for k, v in poly.items() if v.get('ticker') == t and (pid is None or v.get('pid') == pid)]:
        del poly[tok]
    if pid is None or not any(v.get('ticker') == t for v in poly.values()):
        (reg.get('kalshi') or {}).pop(t, None)


def paired_tokens(st):
    """The Polymarket tokens that are or were a pair's leg (note_paired)."""
    return set(((st.get('paired') or {}).get('poly') or {}))


def kalshi_market(ticker):
    """The public facts a pair's rows need about its Kalshi market."""
    m = kalshi.get(f"{kalshi.API}/markets/{urllib.parse.quote(ticker)}")['market']
    ev = m.get('event_ticker') or ''
    return dict(kname=m.get('title') or ticker, koption=m.get('yes_sub_title') or '', kend=kalshi._day(m.get('close_time')),
                kstatus=m.get('status'), kresult=m.get('result') or '',
                kurl=kalshi.url(ev.split('-')[0], ev) if ev else kalshi.WEB)


def sync_kalshi(st, ladders=False):
    """The account's open Kalshi positions into st['kpos'] (kalshi.portfolio, read-only key), each matched to the held
    Polymarket positions it hedges in st['pairs'] (Kalshi ticker -> legs (held_legs) and the Kalshi market's facts).

    A held Polymarket market becomes a leg automatically when it is the Kalshi market's twin or one of its related
    markets in the scan, its review's rules relation makes the two held sides pay at least $1 together (pair_ok), and
    neither the pair nor that leg was dropped with `pair --drop` (st['pair_drops']). A Kalshi position with no leg
    prints KALSHI UNPAIRED for the routine to check and record with `pair`. Without a key, or when Kalshi doesn't
    answer, the last read stands with its time. ladders (build): also fetch each paired Kalshi leg's bids, for its sell
    price."""
    kp = st.setdefault('kpos', dict(at=None, positions={}))
    try:
        creds = kalshi.credentials()
        if not creds:
            print(f"KALSHI ACCOUNT no key (KALSHI_KEY_ID and KALSHI_PRIVATE_KEY); pairs as of {kp.get('at') or 'never'}")
        else:
            kp.update(at=at_now(), positions=kalshi.portfolio(creds))
            print(f"KALSHI ACCOUNT {len(kp['positions'])} open positions, read {kp['at']}")
    except Exception as e:
        print(f"KALSHI ACCOUNT unavailable ({e!r}); pairs as of {kp.get('at') or 'never'}")
    pairs = st.setdefault('pairs', {})
    drops = set(st.get('pair_drops') or [])
    held = {p['id']: p for p in st['picks'] if p.get('held')}
    K = st.get('kalshi') or {}
    for t, k in kp['positions'].items():
        km = (K.get('markets') or {}).get('K:' + t) or {}
        r = (st.get('reviews') or {}).get('K:' + t) or {}
        have = {l['pid'] for l in held_legs(pairs[t])} if t in pairs else set()
        for pid, rel, checked, rejected, why, kind in ([] if t in drops else legs_of(r, km)):
            p = held.get(pid)
            if not p or pid in have or rejected or f'{t}|{pid}' in drops or not pair_ok(k['side'], p['side'], rel):
                continue
            x = pairs.setdefault(t, dict(legs=[]))
            x['legs'].append(dict(pid=pid, rel=rel, why=why or '', at=at_now(), auto=True))
            have.add(pid)
            print(f"PAIR NEW {t}: Kalshi {k['side']} {k['count']:,.0f} + Polymarket {p['side']} {p['held']['size']:,.0f} "
                  f"({p['name']}, the {kind}), rules {rel}{' (checked)' if checked else ' (reviewer only: check them)'}")
        if t not in pairs:
            print(f"KALSHI UNPAIRED {t}: {k['side']} {k['count']:,.0f} contracts and no held Polymarket leg known to hedge "
                  f"them; check with `kpeek {t}`, then `pair {t} <Polymarket market id> --rel ... --why ...`")
    for t, x in list(pairs.items()):
        k, legs = kp['positions'].get(t), held_legs(x)
        mine = [l for l in legs if l['pid'] in held]
        if not k and not mine:
            del pairs[t]
            print(f'PAIR CLOSED {t}: neither leg is held any more')
            continue
        if not k or not mine:
            print(f"PAIR BROKEN {t}: only the {'Polymarket' if mine else 'Kalshi'} leg is still held")
            continue
        for l in legs:
            if l not in mine:  # sold here while the pair's other legs stand
                print(f"PAIR LEG CLOSED {t}: Polymarket {l['pid']} is no longer held; {len(mine)} leg(s) left")
        x['legs'] = mine
        for l in mine:
            p = held[l['pid']]
            if not pair_ok(k['side'], p['side'], l['rel']):
                print(f"PAIR WRONG WAY {t}: Kalshi {k['side']} + Polymarket {p['side']} ({l['pid']}) don't pay $1 "
                      f"together when the Kalshi YES is {l['rel']}")
        if sum(held[l['pid']]['held']['size'] for l in mine) > k['count'] + max(1, PAIR_TOL * k['count']):
            print(f"PAIR OVER {t}: the Polymarket legs hold more than Kalshi's {k['count']:,.0f} contracts")
        try:
            x.update(kalshi_market(t))
            if ladders:
                x.update(kbids=kalshi.sell_ladder(t, k['side']), kat=at_now())
        except Exception as e:
            print(f'pair {t}: Kalshi market data unavailable ({e!r}); keeping the last')
    note_paired(st)


def pair_econ(st, p):
    """A held Polymarket position as one leg of a pair, or None if it isn't one. A Kalshi position can hedge several
    Polymarket positions (held_legs); its contracts are shared among them pro rata, so this leg's matched count n is
    its size × min(1, Kalshi contracts ÷ all the legs' shares). The pair's cost here is this leg's share of both
    sides with their fees; it is sure to pay n dollars at the later end. What both sides sell for now: the Kalshi leg
    into its bids (all its matched contracts at once, less Kalshi's taker fee), this leg into its bids (both by
    sell_fill), so `tot` is what holding on still earns over selling. Unbalanced when Kalshi's count and the legs'
    total differ (PAIR_TOL). Polymarket's position cost has no fee in it, so its taker fee is added at the market's
    rate (a maker fill paid none)."""
    if not p.get('held'):
        return None
    pairs = st.get('pairs') or {}
    t = next((t for t, x in pairs.items() if any(l['pid'] == p['id'] for l in held_legs(x))), None)
    k = ((st.get('kpos') or {}).get('positions') or {}).get(t) if t else None
    d = p['held']
    if not k or not d.get('size'):
        return None
    x = pairs[t]
    leg = next(l for l in held_legs(x) if l['pid'] == p['id'])
    picks = {q['id']: q for q in st['picks'] if q.get('held') and q['held'].get('size')}
    legs = [l for l in held_legs(x) if l['pid'] in picks]
    ptotal = sum(picks[l['pid']]['held']['size'] for l in legs) or d['size']
    n = d['size'] * min(1, k['count'] / ptotal)
    N = min(k['count'], ptotal)  # every matched pair, on all the legs
    pfee = (p.get('fee') or 0) * d['avg'] * (1 - d['avg']) * d['size']  # Polymarket's cost leaves its taker fee out
    cost = (k['cost'] + k['fees']) * n / k['count'] + (d['cost'] + pfee) * n / d['size']
    end = max(x.get('kend') or p['end'], p['end'])
    days = max((datetime.date.fromisoformat(end) - TODAY).days, 1)
    mult = (((st.get('kalshi') or {}).get('markets') or {}).get('K:' + t) or {}).get('mult', 1)
    ks, kc = sell_fill([tuple(b) for b in x.get('kbids') or []], N)
    ps, pc = sell_fill(p.get('bids') or ([(p['bid'], n)] if p.get('bid') else []), n)
    ksell = kc / ks - kalshi.fee(kc / ks, mult) if ks else None
    psell = pc / ps if ps else None
    sell = ksell + psell if ksell is not None and psell is not None else None
    e = dict(ticker=t, rel=leg['rel'], kside=k['side'], pside=p['side'], kcount=k['count'], pcount=d['size'],
             ptotal=ptotal, nlegs=len(legs), n=n, kavg=k['cost'] / k['count'], kfees=k['fees'], cost=cost,
             locked=n - cost, locked_tot=n / cost - 1, end=end, days=days, ksell=ksell, psell=psell, sell=sell,
             sold=min(ks * n / N if N else 0, ps), kname=x.get('kname') or t, koption=x.get('koption') or '',
             kurl=x.get('kurl') or kalshi.WEB, why=leg.get('why') or '', at=(st.get('kpos') or {}).get('at'),
             kat=x.get('kat'), unbalanced=abs(k['count'] - ptotal) >= max(1, PAIR_TOL * max(k['count'], ptotal)))
    if sell:
        e.update(tot=1 / sell - 1, ann=per_year(1 / sell - 1, days), edge=e['sold'] * (1 - sell), value=e['sold'] * sell)
    return e


def pair_whole(es):
    """A held pair whole, from its Polymarket legs' pair_econ() (one Kalshi ticker): the Kalshi leg once, the legs'
    counts, costs and sell values summed, and the return on what both sides sell for now."""
    n, cost = sum(e['n'] for e in es), sum(e['cost'] for e in es)
    w = dict(es[0], n=n, cost=cost, locked=n - cost, locked_tot=n / cost - 1, end=max(e['end'] for e in es),
             sold=sum(e['sold'] for e in es), rels=[e['rel'] for e in es])
    for f in ('tot', 'ann', 'edge', 'value'):
        w.pop(f, None)
    w['sell'] = sum(e['sell'] * e['n'] for e in es) / n if n and all(e['sell'] for e in es) else None
    if w['sell']:
        days = max((datetime.date.fromisoformat(w['end']) - TODAY).days, 1)
        w.update(tot=1 / w['sell'] - 1, ann=per_year(1 / w['sell'] - 1, days), edge=w['sold'] * (1 - w['sell']),
                 value=w['sold'] * w['sell'])
    return w


def pair_advice(e):
    """The Rec column for a pair (REFRESH_JS's pairCall is the same): Pair unbalanced when Kalshi's count and the
    Polymarket legs' total differ; Pair converged, unwind when holding on earns nothing over selling both sides now, or
    under PAIR_ANN a year; else Pair, hold, with what is left to earn (or what the pair locked in, without bids to sell
    into)."""
    if e['unbalanced']:
        nl = e.get('nlegs') or 1
        return ('Pair unbalanced', 'down', f"{e['kcount']:,.0f} on Kalshi, {e.get('ptotal', e['pcount']):,.0f} "
                + (f"on Polymarket ({nl} markets)" if nl > 1 else 'here'))
    if not e['sell']:
        return 'Pair, hold', 'ink', f"{e['locked_tot'] * 100:+.1f}% locked"
    if e['tot'] <= 0 or e['ann'] < PAIR_ANN:
        return 'Pair converged, unwind', 'warn', f"{e['tot'] * 100:+.1f}% left"
    return 'Pair, hold', 'ink', f"{e['tot'] * 100:+.1f}% left"


PAIR_TWO = {'narrower': "Polymarket's wider YES comes true and Kalshi's doesn't",
            'wider': "Kalshi's wider YES comes true and Polymarket's doesn't",
            'either': 'both YES come true', 'exclusive': 'neither YES comes true'}  # when a pair pays $2


def pair_story(e):
    """The pair in words, for the line under its position."""
    wide = PAIR_TWO.get(e['rel'])
    end = datetime.date.fromisoformat(e['end'])
    nl = e.get('nlegs') or 1
    kpart = (f"{e['n']:,.0f} of {e['kcount']:,.0f} Kalshi {e['kside']}" if nl > 1 else f"{e['kcount']:,.0f} Kalshi {e['kside']}")
    others = (f" The other {e['kcount'] - e['n']:,.0f} hedge your {nl - 1} other Polymarket position"
              f"{'s' if nl > 2 else ''} on it ({e['ptotal']:,.0f} shares in all)." if nl > 1 else '')
    out = (f"Pair: hedged with {kpart} on “{e['kname']}” at an average {e['kavg']:.3f} "
           f"plus ${e['kfees']:,.2f} in fees in all ({REL_TEXT.get(e['rel'], e['rel'])}). The {e['n']:,.0f} matched pairs "
           f"here cost ${e['cost']:,.2f} and pay at least ${e['n']:,.0f} by {end.day} {end:%b %Y} "
           f"({e['locked_tot'] * 100:+.1f}% locked in)" + (f", $2 a pair if {wide}" if wide else '') + '.' + others)
    if e['sell']:
        out += (f" Both legs sell for {e['sell']:.3f} a pair now (Kalshi {e['kside']} {e['ksell']:.3f} after its fee, "
                f"here {e['psell']:.3f}).")
    return out + f" Kalshi positions as of {str(e['at'] or 'never').replace('T', ' ')}."


def cmd_pair(a):
    """Record that a Kalshi position hedges a held Polymarket position: one leg of the pair (a Kalshi position can
    hedge several Polymarket positions; a leg already recorded for that market is replaced). --drop drops the leg with
    the Polymarket id given, or without one the whole pair; a dropped leg or pair is not paired again automatically
    (st['pair_drops']) until it is recorded here again. `build` then shows and judges the legs as one pair. --rel: how
    the Kalshi YES compares with the Polymarket YES (PAIR_WAYS)."""
    st = load()
    t = a.ticker.upper().removeprefix('K:')
    pairs, drops = st.setdefault('pairs', {}), st.setdefault('pair_drops', [])
    if a.drop:
        x = pairs.get(t)
        if not x:
            sys.exit(f'{t} is not a recorded pair')
        if a.pid:
            if not any(l['pid'] == a.pid for l in held_legs(x)):
                sys.exit(f'{t} has no Polymarket leg {a.pid}')
            x['legs'] = [l for l in held_legs(x) if l['pid'] != a.pid]
            if not x['legs']:
                del pairs[t]
            drops.append(f'{t}|{a.pid}')
            unpair(st, t, a.pid)
            write(STATE, st)
            print(f"{t}: leg {a.pid} dropped, {len(x['legs'])} left")
            return
        del pairs[t]
        drops.append(t)
        unpair(st, t)
        write(STATE, st)
        print(f'{t}: pair record dropped')
        return
    if not (a.pid and a.rel and a.why):
        sys.exit(f"pair needs <Polymarket market id> --rel {'|'.join(PAIR_WAYS)} --why ...")
    p = next((p for p in st['picks'] if p['id'] == a.pid), None)
    k = ((st.get('kpos') or {}).get('positions') or {}).get(t)
    if p and k and not pair_ok(k['side'], p['side'], a.rel):
        sys.exit(f"Kalshi {k['side']} + Polymarket {p['side']} don't pay $1 together when the Kalshi YES is {a.rel}")
    x = pairs.setdefault(t, dict(legs=[]))
    x['legs'] = [l for l in held_legs(x) if l['pid'] != a.pid] + [dict(pid=a.pid, rel=a.rel, why=a.why, at=at_now(),
                                                                       auto=False)]
    st['pair_drops'] = [d for d in drops if d not in (t, f'{t}|{a.pid}')]
    note_paired(st)
    write(STATE, st)
    print(f"{t}: pairs with Polymarket {a.pid} ({a.rel}), {len(x['legs'])} leg{'s' if len(x['legs']) != 1 else ''}"
          + ('' if p and p.get('held') else '; that market is not held yet') + ('' if k else '; no Kalshi position read for it yet'))


# ---------------------------------------------------------------- the positions page (/positions/)

POS_KEYS = ('token_id', 'title', 'icon', 'outcome', 'outcome_index', 'avg_price', 'current_size', 'current_price',
            'current_value', 'event_slug', 'slug', 'redeemable')


def positions_page(st):
    """site/positions/index.html: the wallet's open positions laid out as Polymarket's own Positions list (market
    image, side at the average price and shares, Avg → Now, Traded, To win, Value with P/L), in Polymarket's dark
    colours, with the book's latest fair value for the side held under each Avg → Now. The page opens with the build's
    positions and fetches them again at once and on Refresh (Polymarket's Data API allows any origin); the fair values
    are the build's, for every pick in the book, so a position bought since the build still gets one if it is a pick.
    Returns the number of positions at the build."""
    try:
        pos = pages(f'{DATA}/v2/positions?user={WALLET}&limit=500&filter_amount=0.1')
    except Exception as e:
        print(f'positions page: positions unavailable ({e!r}); the page fetches them when opened')
        pos = []
    pos = [{k: x.get(k) for k in POS_KEYS} for x in pos if not x.get('redeemable')]
    pos.sort(key=lambda x: -float(x.get('current_value') or 0))
    fairs = {p['token']: dict(fair=p['fair'], at=(p.get('reviewed') or p.get('added') or '')[:10], why=p.get('why') or '')
             for p in st['picks'] if p.get('token') and p.get('fair') is not None and not p.get('closed')}
    data = dict(at=at_now(), wallet=WALLET, data=DATA, positions=pos, fairs=fairs)
    os.makedirs(POSITIONS_SITE, exist_ok=True)
    blob = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    with open(os.path.join(POSITIONS_SITE, 'index.html'), 'w') as fh:
        fh.write(POSITIONS_HTML.replace('__ICON__', favicon()).replace('__BUILT__', f'{NOW:%-d %b %H:%M}')
                 .replace('__DATA__', blob))
    have = sum(1 for x in pos if x['token_id'] in fairs)
    print(f"positions page (site/positions/index.html): {len(pos)} positions, {have} with a fair value from the book")
    return len(pos)


# ---------------------------------------------------------------- the pairs page (/pairs/)

def pair_list(st):
    """Every cross-venue pair found so far, attractive or not: st['twinpairs'], by pair key (pair_key(): the Kalshi
    ticker for a market and its twin, "<ticker>|<Polymarket id>" for a market and a related one), updated from the last
    scan's twins and related markets (kalshi.match(), kalshi.related()) and their reviews. A Polymarket market is a pair
    for the Kalshi market when its review found the rules the same, one YES wider than the other, one YES always true or
    the two never both true ('different' is no pair; one not reviewed yet waits). Pairs you hold (st['pairs'], each
    leg) are always in. An entry keeps its first day and the last scan that matched it (seen); it goes once the later
    of its two ends has passed, PAIRS_KEEP_DAYS after it was last seen, or when a review of it says the rules differ.
    The scan's prices stay with it, for when the live ones can't be had."""
    reg = st.setdefault('twinpairs', {})
    K = st.get('kalshi') or {}
    ks, tws, reviews = K.get('markets') or {}, K.get('twins') or {}, st.get('reviews') or {}
    day = K.get('day') or str(TODAY)
    for kid, k in ks.items():
        r = reviews.get(kid) or {}
        for pid, rel, checked, rejected, why, kind in legs_of(r, k):
            t = tws.get(pid)
            if not t:
                continue
            key = pair_key(k['ticker'], pid, k.get('twin'))
            old = reg.get(key)
            if old and old['pid'] != pid:  # matched to another Polymarket market this time
                old = None
            if rel not in REL_TEXT:
                if rel == 'different' and old:
                    del reg[key]
                continue
            reg[key] = dict(
                old or {}, key=key, kind=kind, ticker=k['ticker'], kname=k['name'], kurl=k['url'], kend=k['end'],
                mult=k.get('mult', 1.0), pid=pid, pname=t['q'], purl=t['url'], pend=t['end'], fee=t.get('fee'), rel=rel,
                checked=checked, rejected=rejected, why=why, rday=r.get('day'), first=(old or {}).get('first') or day,
                seen=day, kq={x: k.get(x) for x in ('yes_bid', 'yes_ask', 'no_bid', 'no_ask')},
                pq=dict(bid=t['bid'], ask=t['ask']))
    picks = {p['id']: p for p in st['picks']}
    held = set()
    for tk, h in (st.get('pairs') or {}).items():
        for leg in held_legs(h):
            held.add((tk, leg['pid']))
            p = picks.get(leg['pid'])
            if any(e['ticker'] == tk and e['pid'] == leg['pid'] for e in reg.values()) or not p or not h.get('kname'):
                continue
            key = (tk if tk not in reg and (ks.get('K:' + tk) or {}).get('twin') in (None, leg['pid'])
                   else f"{tk}|{leg['pid']}")
            reg[key] = dict(key=key, kind='twin' if key == tk else 'related', ticker=tk, kname=h['kname'],
                            kurl=h.get('kurl') or kalshi.WEB, kend=h.get('kend') or p['end'],
                            mult=(ks.get('K:' + tk) or {}).get('mult', 1.0), pid=leg['pid'], pname=p['name'],
                            purl=p['url'], pend=p['end'], fee=p.get('fee'), rel=leg['rel'], checked=True, rejected=None,
                            why=leg.get('why'), rday=(leg.get('at') or '')[:10], first=(leg.get('at') or day)[:10],
                            seen=day, kq={}, pq={})
    old = str(TODAY - datetime.timedelta(days=PAIRS_KEEP_DAYS))
    for key, e in list(reg.items()):
        e.setdefault('key', key)  # entries from before pair keys: all twins, keyed by ticker
        e.setdefault('kind', 'twin' if key == e['ticker'] else 'related')
        mine = (e['ticker'], e['pid']) in held
        if max(e['kend'] or '', e['pend'] or '') < str(TODAY) or (e['seen'] < old and not mine):
            del reg[key]
        else:
            e['held'] = mine
    return reg


def poly_books(tokens, min_size=0, depth=0):
    """Polymarket's best bid and ask with their sizes, for some tokens: {token: dict(bid, ask, bid_size, ask_size)}.
    Levels of fewer than min_size shares are passed over. With depth, each also carries the asks of YES (ya) and of NO
    (na: 1 − the YES bids), best first, at most depth levels each, as [price, size]."""
    out = {}
    for i in range(0, len(tokens), 100):
        body = json.dumps([{'token_id': t} for t in tokens[i:i + 100]]).encode()
        req = urllib.request.Request(f'{CLOB}/books', data=body, headers={**UA, 'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=30) as r:
            for b in json.loads(r.read()):
                bids = sorted(((float(x['price']), float(x['size'])) for x in b.get('bids') or []
                               if float(x['size']) >= min_size), reverse=True)
                asks = sorted((float(x['price']), float(x['size'])) for x in b.get('asks') or [] if float(x['size']) >= min_size)
                out[b['asset_id']] = dict(bid=bids[0][0] if bids else None, bid_size=bids[0][1] if bids else None,
                                          ask=asks[0][0] if asks else None, ask_size=asks[0][1] if asks else None)
                if depth:
                    out[b['asset_id']].update(ya=[[p, z] for p, z in asks[:depth]],
                                              na=[[round(1 - p, 4), z] for p, z in bids[:depth]])
    return out


def pair_cost(e):
    """The cheapest way round of pair e at its quotes (e['kq'], e['pq']) that its relation allows (PAIR_WAYS):
    (cost with both fees, Kalshi side, Polymarket side), or None where no way has an ask on both legs. A NO costs 1 −
    the YES bid where its own ask isn't quoted."""
    k, p, best = e.get('kq') or {}, e.get('pq') or {}, None
    kask = dict(YES=k.get('yes_ask'), NO=k.get('no_ask') or (1 - k['yes_bid'] if k.get('yes_bid') else None))
    pask = dict(YES=p.get('ask'), NO=1 - p['bid'] if p.get('bid') else None)
    for ks, ps in PAIR_WAYS.get(e['rel'], ()):
        ka, pa = kask[ks], pask[ps]
        if ka and pa and 0 < ka < 1 and 0 < pa < 1:
            c = kalshi.cost(ka, e.get('mult') or 1) + poly_cost(pa, e.get('fee'))
            if best is None or c < best[0]:
                best = (c, ks, ps)
    return best


def pair_bar(e):
    """The most pair e may cost, both fees in, and still make PAIR_MIN to resolution and PAIR_ANN a year (per_year, to
    the later of its two ends): what makes it a PAIR line."""
    days = max((datetime.date.fromisoformat(max(e['kend'], e['pend'])) - TODAY).days, 1)
    return 1 / (1 + max(PAIR_MIN, PAIR_ANN * max(days, ANN_MIN_DAYS) / 365))


def bot_open_pairs():
    """Pair keys (pair_key()) of the paper pair bot's open pairs (bot/pairbot.py; its state lives on the bot-log
    branch; a pair from before pair keys has only its ticker, a twin's key), or an empty set when it can't be read."""
    try:
        return {r.get('key') or r['ticker'] for r in get(BOT_STATE, tries=3).get('pairs') or [] if r.get('status') == 'open'}
    except Exception as e:
        print(f"kcheck: the pair bot's open pairs unavailable ({e!r})")
        return set()


def pairs_to_check(st, gap=PAIR_CHECK_GAP, bot=()):
    """The pairs worth the routine's own rules check today, most urgent first: every pair of today's pair_list() (from
    today's reviews and the scan's prices; st is left as it is) that the routine hasn't checked or rejected and that
    is held by Mads (st['pairs']) or the paper bot (`bot`, pair keys), or costs at most `gap` over its pair_bar(), so that
    a small move would make it a PAIR line. The bot trades only checked pairs and halts when an open one loses its
    check, and checks last a day (each night's review replaces them), so the list starts afresh every morning."""
    reg = pair_list(dict(st, twinpairs=copy.deepcopy(st.get('twinpairs') or {})))
    out = []
    for key, e in reg.items():
        if e['checked'] or e.get('rejected'):
            continue
        c, bar = pair_cost(e), pair_bar(e)
        over = c[0] - bar if c else None
        why = 'held' if e.get('held') else 'bot' if key in bot else None
        if why or (over is not None and over <= gap):
            out.append(dict(e, cost=c[0] if c else None, kside=c[1] if c else None, pside=c[2] if c else None, bar=bar,
                            over=over, keep=why))
    out.sort(key=lambda x: (not x['keep'], x['over'] if x['over'] is not None else 9, x['key']))
    return out


def cmd_kcheck(a):
    """Print the pairs for the routine to check (pairs_to_check), held ones first, then the closest to a PAIR line, at
    most --max in all, each with the kpeek that shows both rule texts (--pid for a related market's pair). Run it after
    ingest, so today's reviews are in."""
    st = load()
    todo = pairs_to_check(st, a.gap, bot_open_pairs())
    keep = [x for x in todo if x['keep']]
    show = keep + [x for x in todo if not x['keep']][:max(a.max - len(keep), 0)]
    print(f"kcheck: {len(todo)} pairs to check (not checked or rejected; held, or within {a.gap * 100:.0f}¢ of making "
          f"{PAIR_MIN * 100:.0f}% and {PAIR_ANN * 100:.0f}% a year at the scan's prices)"
          f"{f', the first {len(show)} listed' if len(show) < len(todo) else ''}")
    for x in show:
        if x['cost']:
            way = (f"Kalshi {x['kside']} + Polymarket {x['pside']} {x['cost']:.3f}, "
                   f"{x['over'] * 100:+.1f}¢ over {x['bar']:.3f}")
        else:
            way = 'no asks at the scan'
        tag = f" [{x['keep']}]" if x['keep'] else ''
        peek = f"kpeek {x['ticker']}" + (f" --pid {x['pid']}" if x['kind'] == 'related' else '')
        print(f"CHECK {way}; reviewer says {x['rel']} ({x['kind']}); ends Kalshi {x['kend']}, Polymarket {x['pend']}{tag} | "
              f"{peek} | {x['kname']} ~ {x['pname']}")


def favicon():
    """The brief's favicon (favicon.py, next to refresh.py), or none."""
    if ROOT not in sys.path:
        sys.path.append(ROOT)
    try:
        from favicon import FAVICON
        return FAVICON
    except ImportError:
        return ''


def pairs_page(st, pheld=()):
    """site/pairs/index.html: the pairs you hold, with their Profit/Loss over time (pair_book(), both venues) and a
    row each (pair_rows()); then every pair in pair_list() with both legs' prices, what the pair costs with both
    fees, its return and yearly rate, and how many pairs the best asks hold. Built at live prices; the page's Refresh
    fetches them again (Kalshi through the site's own /kalshi-api/markets, which vercel.json forwards to Kalshi: its
    API sends browsers no CORS headers) and redoes your pairs' P/L at them. pheld: the pairs' held Polymarket legs
    [(position, hold_econ)]. Returns the pairs found."""
    reg = pair_list(st)
    try:  # the pairs' own P/L; never a reason for the page to fail
        book = pair_book(st)
    except Exception as ex:
        print(f'pairs P/L: left out ({ex!r})')
        book = None
    mine_rows = pair_rows(st, pheld, book)
    if not reg and not mine_rows:
        return reg
    depth = {}  # each leg's ask ladders (ya, na) for the depth rows: the page's only, never the state's
    try:
        live = kalshi.quotes(sorted({e['ticker'] for e in reg.values()}), PAIR_MIN_LOT, PAIR_DEPTH)
        for e in reg.values():
            if e['ticker'] in live:
                q = dict(live[e['ticker']])
                depth[('k', e['ticker'])] = {s: q.pop(s) for s in ('ya', 'na') if s in q}
                e['kq'] = q
    except Exception as ex:
        print(f"pairs: Kalshi prices unavailable ({ex!r}); the page opens with the scan's")
    try:
        need = sorted({e['pid'] for e in reg.values()})
        gm = {}
        for i in range(0, len(need), 40):
            for m in get(f"{GAMMA}/markets?limit=50&" + '&'.join(f'id={x}' for x in need[i:i + 40])) or []:
                gm[m['id']] = m
        for e in reg.values():
            m = gm.get(e['pid'])
            if not m:
                continue
            outs, toks = json.loads(m.get('outcomes') or '[]'), json.loads(m.get('clobTokenIds') or '[]')
            if len(toks) == 2:
                e['tok'] = toks[outs.index('Yes')] if 'Yes' in outs else toks[0]  # the YES token
            e['pclosed'] = bool(m.get('closed'))
        bk = poly_books(sorted({e['tok'] for e in reg.values() if e.get('tok')}), PAIR_MIN_LOT, PAIR_DEPTH)
        for e in reg.values():
            if e.get('tok') in bk:
                q = dict(bk[e['tok']])
                depth[('p', e['tok'])] = {s: q.pop(s) for s in ('ya', 'na') if s in q}
                e['pq'] = q
    except Exception as ex:
        print(f"pairs: Polymarket prices unavailable ({ex!r}); the page opens with the scan's")
    rows = [dict(e, kq={**(e.get('kq') or {}), **depth.get(('k', e['ticker']), {})},
                 pq={**(e.get('pq') or {}), **depth.get(('p', e.get('tok')), {})})
            for e in sorted(reg.values(), key=lambda e: ((pair_cost(e) or (9,))[0], e['key']))]
    kal = (st.get('paired') or {}).get('kalshi') or {}  # the chart's names for the pairs: their Kalshi questions
    names = {t: re.sub(r'^Will |\?$', '', (kal.get(t) or {}).get('name') or t) for t in (book or {}).get('by', {})}
    data = dict(at=at_now(), day=str(TODAY), taker=kalshi.TAKER, min_tot=PAIR_MIN, min_ann=PAIR_ANN, rel_text=REL_TEXT,
                min_days=ANN_MIN_DAYS, proxy=KALSHI_PROXY, min_lot=PAIR_MIN_LOT, depth=PAIR_DEPTH, pairs=rows, book=book, book_names=names)
    os.makedirs(PAIRS_SITE, exist_ok=True)
    blob = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    with open(os.path.join(PAIRS_SITE, 'index.html'), 'w') as fh:
        fh.write(PAIRS_HTML.replace('__ICON__', favicon()).replace('__INTRO__', PAIRS_INTRO)
                 .replace('__MINE__', pairs_mine_html(st, mine_rows, book, pheld)).replace('__BUILT__', f'{NOW:%-d %b %H:%M}')
                 .replace('__DATA__', blob))
    under = [e for e in rows if (pair_cost(e) or (9,))[0] < 1]
    print(f"pairs page (site/pairs/index.html): {len(rows)} pairs, {len(under)} under $1 at build prices, "
          f"{sum(1 for e in rows if e.get('held'))} held, {sum(1 for e in rows if e['first'] == str(TODAY))} new today")
    for e in under[:5]:
        c, ks, ps = pair_cost(e)
        print(f"  pair {c:.3f} Kalshi {ks} + Polymarket {ps} ({e['rel']})  {e['kname']} ~ {e['pname']}")
    return reg


PAIR_FINE = 30 * 86400   # the pairs' P/L chart: a point an hour over the last month ...
PAIR_COARSE = 6 * 3600   # ... and every 6 hours before that


def mark_at(series, t):
    """The last price in [(time, price)] at or before t (the first one before it starts), or None."""
    if not series:
        return None
    return series[max(bisect.bisect_right(series, (t, 9)) - 1, 0)][1]


def unix(s):
    """An ISO time (Kalshi's close_time) as Unix seconds, or None."""
    try:
        return int(datetime.datetime.fromisoformat(str(s).replace('Z', '+00:00')).timestamp())
    except ValueError:
        return None


def pm_leg_book(tok, x):
    """One pair's Polymarket leg from the wallet's own fills: [(time, shares, cash)] changes, cash with Polymarket's
    fee in it (usdc_size) and a redemption as a sale at its payout; and the side's price history [(time, price)] from
    the Data API (half-hourly over the last month, 12-hourly before), led by the first fill's price."""
    rows = pages(f"{DATA}/v2/activity?user={WALLET}&condition={x['cid']}&limit=500")
    ev, first = [], None
    for a in sorted(rows, key=lambda a: a['timestamp']):
        if a.get('token_id') != tok:
            continue
        if a['type'] == 'TRADE':
            s = 1 if a['side'] == 'BUY' else -1
            ev.append((a['timestamp'], s * a['size'], -s * a['usdc_size']))
            first = first or (a['timestamp'], a['price'])
        elif a['type'] == 'REDEEM':
            ev.append((a['timestamp'], -a['size'], a['usdc_size']))
    if not ev:
        return ev, []
    pts = {}
    qs = (['interval=max'] if ev[0][0] < NOW.timestamp() - 29 * 86400 else []) + ['interval=1m&bucket_seconds=1800']
    for q in qs:
        try:
            for r in pages(f'{DATA}/v2/prices-history?token_id={tok}&{q}'):
                pts[r['timestamp']] = r['price']
        except Exception as e:
            print(f"pairs P/L: no price history for {x['name'][:40]} ({q}): {e!r}")
    if first and (not pts or min(pts) > first[0]):
        pts[first[0]] = first[1]
    return ev, sorted(pts.items())


def k_leg_book(t, creds):
    """One pair's Kalshi leg from the account's fills (read-only key): [(time, YES contracts, cash)] changes in YES
    terms (Kalshi nets a NO against a YES, so a NO bought is a YES sold at 1 − its price), cash less each fill's fee;
    and the YES price history [(time, price)]: the midpoint of each hour's closing bid and ask (the last trade without
    both), led by the first fill's price, and the payout once the market has settled."""
    fills, cursor = [], ''
    while True:
        d = kalshi.private_get(f'/portfolio/fills?ticker={urllib.parse.quote(t)}&limit=200'
                               + (f'&cursor={urllib.parse.quote(cursor)}' if cursor else ''), creds)
        fills += d.get('fills') or []
        cursor = d.get('cursor')
        if not cursor or not d.get('fills'):
            break
    fills.sort(key=lambda f: f['ts'])
    ev = []
    for f in fills:
        n, yp = float(f['count_fp']), float(f['yes_price_dollars'])
        q = n if (f['side'] == 'yes') == (f['action'] == 'buy') else -n  # YES bought or NO sold: long YES
        ev.append((f['ts'], q, -q * yp - float(f.get('fee_cost') or 0)))
    if not ev:
        return ev, []
    m = kalshi.get(f'{kalshi.API}/markets/{urllib.parse.quote(t)}')['market']
    series = kalshi.get(f"{kalshi.API}/events/{urllib.parse.quote(m['event_ticker'])}")['event']['series_ticker']
    pts = {ev[0][0]: float(fills[0]['yes_price_dollars'])}
    start, end = int(ev[0][0]) - 3600, int(NOW.timestamp())
    while start < end:  # Kalshi gives a few thousand candles a call at most
        stop = min(end, start + 4000 * 3600)
        try:
            cs = kalshi.get(f'{kalshi.API}/series/{series}/markets/{urllib.parse.quote(t)}/candlesticks'
                            f'?start_ts={start}&end_ts={stop}&period_interval=60').get('candlesticks') or []
        except Exception as e:
            print(f'pairs P/L: no Kalshi price history for {t} ({e!r})')
            cs = []
        for c in cs:
            b = kalshi._f((c.get('yes_bid') or {}).get('close_dollars'))
            a = kalshi._f((c.get('yes_ask') or {}).get('close_dollars'))
            last = kalshi._f((c.get('price') or {}).get('close_dollars'))
            p = (a + b) / 2 if a is not None and b is not None and 0 < b <= a < 1 else last
            if p is not None:
                pts[c['end_period_ts']] = p
        start = stop
    if m.get('result') in ('yes', 'no'):  # settled: the payout from the close on
        pts[unix(m.get('close_time')) or end] = 1.0 if m['result'] == 'yes' else 0.0
    return ev, sorted(pts.items())


def pair_book(st):
    """Every pair's P/L over time, both venues: each market that has been in a pair (st['paired'], open or closed), at
    each moment the cash its fills paid and brought in, both venues' fees included, plus what its contracts and shares
    are worth at the price then (Polymarket's price, Kalshi's midpoint). Returns dict(t: times, total: P/L, by: {Kalshi
    ticker: P/L}, legs: {ticker: the legs held now [dict(v: 'k' or 'p', id: ticker or token, side, n: contracts or
    shares, mark: the side's price at the build)]}, cash: {ticker: the cash its fills paid (-) and brought in}), or None
    without pairs or without the Kalshi key (the Kalshi legs' fills need it). P/L = cash + n × mark over the legs."""
    reg = st.get('paired') or {}
    poly, kal = reg.get('poly') or {}, reg.get('kalshi') or {}
    if not kal:
        return None
    creds = kalshi.credentials()
    if not creds:
        print('pairs P/L: no Kalshi key, so no P/L for the pairs')
        return None
    with ThreadPoolExecutor(6) as ex:
        pm = dict(zip(poly, ex.map(lambda tok: pm_leg_book(tok, poly[tok]), poly)))
        kb = dict(zip(kal, ex.map(lambda t: k_leg_book(t, creds), kal)))
    legs = {t: [('k', t, *kb[t])] + [('p', tok, *pm[tok]) for tok, x in poly.items() if x.get('ticker') == t]
            for t in kal}
    first = min((ev[0][0] for ls in legs.values() for _, _, ev, _ in ls if ev), default=None)
    if first is None:
        return None
    now = int(NOW.timestamp())
    t0 = int(first) - int(first) % 3600
    times = [t for t in range(t0, now, 3600) if t >= now - PAIR_FINE or t % PAIR_COARSE == 0] + [now]

    def at(ev, marks, t):
        q = c = 0.0
        for ts, dq, dc in ev:
            if ts > t:
                break
            q += dq; c += dc
        m = mark_at(marks, t)
        return c + (q * m if abs(q) > 1e-6 and m is not None else 0.0), q, c, m
    by, held, cash = {}, {}, {}
    for t, ls in legs.items():
        if not any(ev for _, _, ev, _ in ls):
            continue
        by[t] = [round(sum(at(ev, mk, x)[0] for _, _, ev, mk in ls), 2) for x in times]
        held[t], c = [], 0.0
        for v, i, ev, mk in ls:
            _, q, ci, m = at(ev, mk, now)
            if v == 'k':  # out of YES terms: NO contracts held are worth 1 − the YES price, and cost that much more
                side, n, m = ('YES', q, m) if q >= 0 else ('NO', -q, None if m is None else 1 - m)
                ci += min(q, 0)
            else:
                side, n = poly[i]['side'], q
            c += ci
            if n > 1e-6:
                held[t].append(dict(v=v, id=i, side=side, n=round(n, 2), mark=m))
        cash[t] = round(c, 4)
    total = [round(sum(v[i] for v in by.values()), 2) for i in range(len(times))]
    day = next((i for i, x in enumerate(times) if x >= now - 86400), 0)
    for t in by:
        print(f"pairs P/L: {t} {by[t][-1]:+,.2f} now, {by[t][-1] - by[t][day]:+,.2f} in 24 h")
    print(f"pairs P/L: {total[-1]:+,.2f} on {len(by)} pairs since {datetime.datetime.fromtimestamp(first):%d %b %H:%M}, "
          f"{total[-1] - total[day]:+,.2f} in 24 h")
    return dict(t=times, total=total, by=by, legs=held, cash=cash)


def pair_rows(st, pheld, book):
    """The pairs page's Your pairs rows: one per pair in the P/L book (open or closed), its legs from pair_econ() while
    held, else from st['paired']. The Value (cost under it) and P/L cells PAIRS_HTML's script fills from the book and redoes at
    live prices on Refresh."""
    reg = st.get('paired') or {}
    kal, poly = reg.get('kalshi') or {}, reg.get('poly') or {}
    wholes = {legs[0][1]['ticker']: (legs, e)
              for legs, e in by_pair([(p, p['pair']) for p, _ in pheld if p.get('pair')])}
    loose = {}  # a paired Polymarket position whose Kalshi leg has gone
    for p, _ in pheld:
        if not p.get('pair'):
            loose.setdefault((poly.get(p['token']) or {}).get('ticker'), []).append(p)
    keys = list(wholes)
    for t in list((book or {}).get('by') or {}) + list(loose):
        if t and t not in keys:
            keys.append(t)
    faint = '<span class="faint">–</span>'
    rows = []
    for i, t in enumerate(keys, 1):
        k = kal.get(t) or {}
        if t in wholes:
            legs, e = wholes[t]
            a = pair_advice(e)
            end = datetime.date.fromisoformat(e['end'])
            name = (f'<a href="{esc(e["kurl"])}">{esc(e["kname"])}</a> <span class="v">on Kalshi</span>' + ''.join(
                f'<br><a href="{esc(p["url"])}">{esc(p["name"])}</a> <span class="v">on Polymarket</span>'
                f'<div class="meta"><span class="tag">{esc(REL_TEXT.get(x["rel"], x["rel"]))}</span></div>' for p, x in legs))
            kleg = (f'<b>{e["kside"]} {e["kcount"]:,.0f}</b><div class="sub">@ {e["kavg"]:.3f}</div>'
                    f'<div class="sub">+ ${e["kfees"]:,.2f} fees</div>')
            pleg = '<br>'.join(f'<b>{p["side"]} {x["pcount"]:,.0f}</b><div class="sub">@ {p["held"]["avg"]:.3f}</div>'
                               for p, x in legs)
            locked = (f'<b class="{"up" if e["locked"] >= 0 else "down"}">{"+" if e["locked"] >= 0 else "−"}'
                      f'${abs(e["locked"]):,.2f}</b><div class="sub">{e["locked_tot"] * 100:+.1f}%</div>'
                      f'<div class="sub">pays ${e["n"]:,.0f} by {end.day} {end:%b}</div>')
            sell = f'<b>{px(e["sell"])}</b><div class="sub">a pair</div>'
            # What holding on still earns (the old Left column) sits under Rec, which already says it, with its yearly rate
            yr = (f'<div class="sub">{pct(e["ann"])}/yr</div>' if e['sell'] and not e['unbalanced']
                  and e.get('tot') is not None and e.get('ann') is not None else '')
            rec = f'<b class="{a[1]}">{a[0]}</b><div class="sub">{esc(a[2])}</div>{yr}'
        else:
            ps = loose.get(t) or []
            name = (f'<a href="{esc(k.get("url") or kalshi.WEB)}">{esc(k.get("name") or t)}</a> <span class="v">on Kalshi</span>'
                    + ''.join(f'<br><a href="{esc(x.get("url") or "#")}">{esc(x.get("name") or tok)}</a> '
                              '<span class="v">on Polymarket</span>' for tok, x in poly.items() if x.get('ticker') == t))
            kleg = '<span class="faint">none held</span>'
            pleg = ('<br>'.join(f'<b>{p["side"]} {p["held"]["size"]:,.0f}</b><div class="sub">@ {p["held"]["avg"]:.3f}</div>'
                                for p in ps) or '<span class="faint">none held</span>')
            locked = sell = faint
            rec = ('<b class="down">Unhedged</b><div class="sub">the Kalshi leg is gone</div>' if ps else
                   '<b>Closed</b><div class="sub">its P/L is what both legs made</div>')
        rows.append(f'<tr data-pair="{esc(t)}"><td class="n">{i}</td><td class="mkt">{name}</td>'
                    f'<td data-k="Kalshi leg">{kleg}</td><td data-k="Polymarket leg">{pleg}</td>'
                    f'<td data-k="Value" class="pp-val">{faint}</td>'
                    f'<td data-k="P/L" class="pp-pl">{faint}</td><td data-k="Locked">{locked}</td>'
                    f'<td data-k="Sell now">{sell}</td><td class="rec" data-k="Rec">{rec}</td></tr>')
    return ''.join(rows)


PAIRS_INTRO = ('<p class="note">Your pairs first: their Profit/Loss over time and each pair with both legs, both '
               'venues together. The brief leaves these Polymarket positions out of its Positions, totals and '
               'Profit/Loss. Under them, every pair the morning scan has found.</p>')


def pairs_mine_html(st, rows, book, pheld=()):
    """The pairs page's Profit/Loss card (filled by its script from pair_book()) and Your pairs table (pair_rows()).
    The card also says what the open pairs are sure to make held to the end (pair_whole()'s locked, summed)."""
    if not rows:
        return ''
    wholes = [e for _, e in by_pair([(p, p['pair']) for p, _ in pheld if p.get('pair')])]
    lk = sum(e['locked'] for e in wholes)
    lock = (f'<div class="pnl-lock" title="What the {len(wholes)} open pair{"s" if len(wholes) != 1 else ""} are sure to make '
            'held to the end, against what both sides cost with their fees (Locked in the table)"><b class="'
            f'{"up" if lk >= 0 else "down"}">{"+" if lk >= 0 else "−"}${abs(lk):,.2f}</b> locked in, held to the end</div>'
            if wholes else '')
    at = str((st.get('kpos') or {}).get('at') or 'never').replace('T', ' ')
    tabs = ''.join(f'<button type="button" role="tab" data-k="{k}" aria-selected="{"true" if k == "ALL" else "false"}">{k}</button>'
                   for k in ('1D', '1W', '1M', 'ALL'))
    card = ('<section class="card" id="pairs-pnl" aria-label="The pairs\' profit and loss"><div class="pnl-head"><div>'
            f'<h2>Profit/Loss</h2><span class="pnl-v"></span><span class="pnl-k"></span>{lock}</div>'
            f'<div class="pnl-tabs" role="tablist" aria-label="Period">{tabs}</div></div>'
            '<div class="pnl-plot"><svg role="img"></svg><div class="pnl-tip" hidden></div></div>'
            '<p class="note">Every pair you hold or have held, both venues: at each hour the cash both legs\' fills paid '
            'and brought in, with both venues\' fees, plus what the contracts and shares held were worth then '
            '(Polymarket\'s price, Kalshi\'s midpoint). Built from your fills on both venues; Refresh adds a point at '
            'the midpoints now. A pair\'s P/L moves with the two prices until it resolves; what it is sure to make is '
            'under Locked below. Hover for each pair\'s part.</p></section>' if book else
            '<p class="note">No Profit/Loss chart today: the build had no Kalshi key to read the Kalshi legs\' fills.</p>')
    return (f'{card}<section id="pairs-mine"><h2>Your pairs</h2><p class="note">Read from your Kalshi account (read-only '
            f'key) at {esc(at)} and your Polymarket positions. <b>Value</b> is both legs at the midpoints, with their '
            'cost under it: what both legs\' fills paid with their fees (less any sales). <b>P/L</b> is the difference. '
            '<b>Locked</b> is what the pair is sure to make held to the end, against what both sides cost: a pair pays at '
            'least $1 whatever happens, and one Kalshi position can hedge several Polymarket positions, its contracts '
            'shared among them. <b>Sell now</b> is what both sides fetch at the bids (Kalshi\'s leg less its fee); '
            '<b>Rec</b> says what holding on still earns over that, and its yearly rate.</p><div class="box">'
            '<table id="mine"><thead><tr><th class="n">#</th><th class="mkt">Pair</th><th>Kalshi leg</th>'
            '<th>Polymarket leg</th><th>Value</th><th>P/L</th><th>Locked</th><th>Sell now</th><th class="rec">Rec</th>'
            f'</tr></thead><tbody>{rows}</tbody>'
            '</table></div></section>')


# ---------------------------------------------------------------- smart money

_lock, _last = threading.Lock(), [0.0]


def throttle(rate=3.5):
    with _lock:
        now = time.time()
        wait = _last[0] + 1 / rate - now
        if wait > 0:
            time.sleep(wait)
        _last[0] = max(now, _last[0] + 1 / rate)


def leaderboard(addr):
    for i in range(4):
        throttle()
        try:
            d = get(f'{DATA}/v2/leaderboard?user={addr}&timePeriod=all', tries=1, timeout=10).get('data') or {}
            return addr, d.get('pnl')
        except Exception:
            time.sleep(1.5 * (i + 1))
    return addr, 'fail'


def cmd_smart(a):
    st = load()
    wallets = read(WALLETS)
    picks = [p for p in st['picks'] if not p.get('closed')]

    def holders(p):  # min_balance=1 keeps v1's floor: wallets with dust under one share are left out
        try:
            return p['id'], get(f"{DATA}/v2/holders?condition={p['cid']}&limit=20&min_balance=1", tries=3)['data']
        except Exception:
            return p['id'], None
    with ThreadPoolExecutor(4) as ex:
        H = dict(ex.map(holders, picks))
    seen = {h['proxy_wallet'] for v in H.values() if v for s in v for h in s['holders']} - {ADAPTER}
    stale = str(TODAY - datetime.timedelta(days=WALLET_TTL_DAYS))
    todo = sorted(w for w in seen if w not in wallets) + sorted(w for w in seen if w in wallets and wallets[w][1] < stale)
    todo = todo[:MAX_WALLET_LOOKUPS]
    print(f'{len(picks)} picks, {len(seen)} holder wallets, scoring {len(todo)} new or stale ones ...', flush=True)
    with ThreadPoolExecutor(4) as ex:
        for addr, pnl in ex.map(leaderboard, todo):
            if pnl != 'fail':
                wallets[addr] = [round(pnl) if pnl is not None else None, str(TODAY)]
    write(WALLETS, wallets, indent=None)
    for p in picks:
        v = H.get(p['id'])
        if not v:
            continue
        smart = {'YES': 0.0, 'NO': 0.0}
        names = {'YES': [], 'NO': []}
        for s in v:
            for h in s['holders']:
                name = h.get('name') or h.get('pseudonym') or h['proxy_wallet'][:8]
                if h['proxy_wallet'] == ADAPTER or name.lower() in MAKERS:
                    continue
                pnl = (wallets.get(h['proxy_wallet']) or [None])[0]
                if pnl is not None and pnl >= SMART_PNL:
                    sd = 'YES' if h.get('outcome_index') == 0 else 'NO'
                    smart[sd] += float(h.get('amount') or 0)
                    names[sd].append(f'{name} (+${pnl / 1000:,.0f}k)')
        ours, theirs = p['side'], 'YES' if p['side'] == 'NO' else 'NO'
        px = p.get('ask') or 0.5
        vo, vt = smart[ours] * px, smart[theirs] * (1 - px)
        p['smart'] = dict(share=vo / (vo + vt) if vo + vt >= SMART_MIN_USD else None, ours=round(vo), theirs=round(vt),
                          top_ours=names[ours][:3], top_theirs=names[theirs][:3], day=str(TODAY))
    write(STATE, st)
    for p in picks:
        s = p.get('smart')
        if s and s['share'] is not None and s['share'] <= 0.4:
            print(f"SMART AGAINST {p['id']} {p['name']}: {s['share'] * 100:.0f}% on our side (${s['ours']:,} v ${s['theirs']:,}); "
                  f"their side: {', '.join(s['top_theirs'])}")
    print('smart done')


# ---------------------------------------------------------------- build

# ---------------------------------------------------------------- resolved: the trail of a bet

def life(p):
    """Fetch a resolved pick's trail into p['life']: the wallet's trades and redemptions of our side (Data API activity)
    and our side's price from its first day in the book to resolution (CLOB prices-history). A failed fetch keeps the last
    one; the card then shows what the book itself knows."""
    try:
        if not p.get('resolved_at'):  # picks resolved before reprice() kept the time
            p['resolved_at'] = cph(get(f"{GAMMA}/markets/{p['id']}").get('closedTime'))
        acts = pages(f"{DATA}/v2/activity?user={WALLET}&condition={p['cid']}&limit=500")
        trades = sorted((dict(t=a['timestamp'], kind=a['type'], side=a.get('side') or '', size=round(a['size'], 4),
                              usdc=round(a['usdc_size'], 4), px=round(float(a.get('price') or 0), 4))
                         for a in acts if a.get('token_id') == p['token'] and a['type'] in ('TRADE', 'REDEEM')),
                        key=lambda x: x['t'])
        t0 = min([ts(x['at']) for x in p.get('hist') or []] + [ts(p['added'])] + [x['t'] for x in trades]) - 86400
        t1 = ts(p['resolved_at']) + 3600 if p.get('resolved_at') else int(NOW.timestamp())
        fid, h = max(10, (t1 - t0) // 60 // 150), {}  # about 150 points; the CLOB serves at most ~15 days per call
        for a in range(t0, t1, 14 * 86400):
            for x in get(f"{CLOB}/prices-history?market={p['token']}&startTs={a}&endTs={min(a + 14 * 86400, t1)}"
                         f"&fidelity={fid}").get('history') or []:
                h[x['t']] = round(x['p'], 4)
        p['life'] = dict(trades=trades, series=sorted([t, v] for t, v in h.items()), at=at_now())
    except Exception as e:
        print(f"warning: no trail for the resolved {p['name']}: {e!r}")


def money(p):
    """What a resolved pick did for the wallet, from its trail: dollars in (buys, fees included), back (sales, plus $1 a
    share still held at resolution if our side won, redeemed or not), P/L, and days from the first buy to resolution.
    None if the wallet never bought it. Polymarket's holding rewards aren't per market, so they aren't in it."""
    tr = (p.get('life') or {}).get('trades') or []
    buys = [x for x in tr if x['kind'] == 'TRADE' and x['side'] == 'BUY']
    if not buys:
        return None
    sells = [x for x in tr if x['kind'] == 'TRADE' and x['side'] == 'SELL']
    cost = sum(x['usdc'] for x in buys)
    left = max(sum(x['size'] for x in buys) - sum(x['size'] for x in sells), 0.0)
    pay = left if p['won'] else 0.0
    back = sum(x['usdc'] for x in sells) + pay
    days = max(((ts(p['resolved_at']) if p.get('resolved_at') else tr[-1]['t']) - buys[0]['t']) / 86400, 0)
    ret = (back - cost) / cost if cost else 0.0
    return dict(cost=cost, back=back, pnl=back - cost, ret=ret, days=days, ann=per_year(ret, days), left=left, pay=pay,
                redeemed=any(x['kind'] == 'REDEEM' for x in tr))


def first_add(p):
    """The history's last entry into the book (a pick can leave and come back), or None."""
    return next((x for x in reversed(p.get('hist') or []) if x.get('ev') == 'add'), None)


def resolved_summary(p):
    m = money(p)
    return dict(name=p['name'], side=p['side'], won=p['won'], held=bool(p.get('held')), at=p.get('resolved_at'),
                **(dict(cost=round(m['cost'], 2), pnl=round(m['pnl'], 2)) if m else {}))


def resolved_line(p):
    m = money(p)
    cash = f", {usd(m['pnl'])} on {usd(m['cost'], False)}" if m else ''
    return f"{p['name']}: our {p['side']} {'won' if p['won'] else 'lost'}{cash}"


def fill_icons(picks):
    """The market image for picks that have none yet (reprice() keeps it from the morning's scan on): Gamma's markets,
    40 to a request, and for a market without an image of its own its event's. Never a reason for the build to fail; a
    pick left without one shows a grey square."""
    def batch(kind, ids):
        out = {}
        for i in range(0, len(ids), 40):
            part = ids[i:i + 40]
            try:
                got = get(f"{GAMMA}/{kind}?limit={len(part)}&" + '&'.join(f'id={x}' for x in part), tries=2)
            except Exception as e:
                print(f'icons: {len(part)} {kind} not fetched ({e!r})')
                continue
            out.update({str(m.get('id')): m.get('icon') or m.get('image') for m in got if isinstance(m, dict)})
        return out
    need = [p for p in picks if not p.get('icon')]
    by = batch('markets', [p['id'] for p in need])
    for p in need:
        p['icon'] = by.get(str(p['id'])) or ''
    need = [p for p in need if not p['icon'] and p.get('event')]
    by = batch('events', sorted({str(p['event']) for p in need}))
    for p in need:
        p['icon'] = by.get(str(p['event'])) or ''


def cmd_build(a):
    st = load()
    keep = []
    for p in st['picks']:
        if p.get('closed'):
            st['resolved'].append(p)
            continue
        e = econ(p)
        if e and weak(e) and not p.get('held'):
            prev = f"{p['prev_ask']:.3g}→" if p.get('prev_ask') else ''
            st['dropped'].append(dict(p, reason=f"Edge gone: ask {prev}{p['ask']:.3g}, fair {p['fair']:.2f}, {weak(e)}"))
            continue
        keep.append(p)
    st['picks'] = keep
    fill_icons(keep)
    for p in st['resolved']:
        life(p)
    rows = [(p, econ(p)) for p in keep if econ(p) and not weak(econ(p))]
    rows.sort(key=lambda r: -r[1]['ann'])
    main = [r for r in rows if r[1]['ann'] >= MAIN_ANN]
    extra = [r for r in rows if r[1]['ann'] < MAIN_ANN]
    noask = [p for p in keep if not econ(p) and not p.get('held')]
    try:  # the account's Kalshi positions and their pairs; never a reason for the build to fail
        sync_kalshi(st, ladders=True)
    except Exception as e:
        print(f'KALSHI ACCOUNT warning: pairs not synced ({e!r})')
    for p in keep:
        p.pop('pair', None)
        e = pair_econ(st, p)
        if e:
            p['pair'] = e
    held = [(p, hold_econ(p)) for p in keep if p.get('held')]
    held.sort(key=lambda r: -held_value(r[0]))  # largest first, as the Positions table opens (SORT_JS redoes it from the cells)
    # A pair's Polymarket legs (note_paired: every market that has been one) are left out of the brief's Positions;
    # the pairs page has them, with the Kalshi legs, their P/L and the pairs' own Profit/Loss chart.
    paired = paired_tokens(st)
    pheld = [r for r in held if r[0]['token'] in paired]
    held = [r for r in held if r[0]['token'] not in paired]
    st['built'] = NOW.isoformat(timespec='seconds')
    try:  # the Kalshi part; never a reason for the build to fail
        kl = kalshi_now(st)
    except Exception as e:
        print(f'warning: Kalshi part left out: {e!r}')
        kl = None
    try:  # /pairs/: every pair found, at live prices; never a reason for the build to fail
        pairs_page(st, pheld)
    except Exception as e:
        print(f'warning: pairs page left out: {e!r}')
    try:  # /positions/: Polymarket's positions list with the book's fair values; never a reason for the build to fail
        positions_page(st)
    except Exception as e:
        print(f'warning: positions page left out: {e!r}')

    os.makedirs(SITE, exist_ok=True)
    os.makedirs(WORK, exist_ok=True)
    section, nav = render(st, main, extra, noask, held, kl, pheld)
    with open(SECTION, 'w') as fh:
        fh.write(section)
    write(NAV, nav)
    with open(os.path.join(SITE, 'index.html'), 'w') as fh:  # /hunt/ now only forwards to the brief's section
        fh.write(REDIRECT)
    write(STATE, st)
    write(os.path.join(SITE, 'state.json'), st)
    with open(WALLETS) as src, open(os.path.join(SITE, 'wallets.json'), 'w') as dst:
        dst.write(src.read())
    short = lambda p, e: dict(name=p['name'], side=p['side'], ask=p['ask'], fair=p['fair'], tot=round(e['tot'], 4),
                              ann=round(e['ann'], 4), end=p['end'], hold=bool(p.get('hold')), url=p['url'])
    summary = dict(day=str(TODAY), built=st['built'], main=len(main), extra=len(extra),
                   hold=sum(1 for p, _ in rows if p.get('hold')), dropped=len(st['dropped']),
                   new=sum(1 for p, _ in rows if p.get('added') == str(TODAY)),
                   top=[short(p, e) for p, e in main[:5]],
                   resolved=[resolved_summary(p) for p in st['resolved']],
                   notes=st['notes'],
                   positions={p['token']: dict(fair=p['fair'], bid=p.get('bid'), tot=round(h['tot'], 4) if h else None,
                                               edge=round(h['edge'], 2) if h else None, hold=bool(p.get('hold')),
                                               pair=p['pair']['ticker'] if p.get('pair') else None)
                              for p, h in held},
                   held=len(held), held_above=[p['name'] for p, h in held if h and h['tot'] < 0 and not p.get('pair')],
                   held_unvalued=sum(1 for p, _ in held if p.get('fair') is None and not p.get('pair')),
                   held_edge=round(sum(h['edge'] for p, h in held if h and not p.get('pair')), 2),
                   pairs=[dict(name=p['name'], kalshi=p['pair']['ticker'], kside=p['pair']['kside'], pside=p['side'],
                               n=p['pair']['n'], cost=round(p['pair']['cost'], 2), locked=round(p['pair']['locked'], 2),
                               sell=p['pair']['sell'] and round(p['pair']['sell'], 4),
                               left=p['pair'].get('tot') and round(p['pair']['tot'], 4), rec=pair_advice(p['pair'])[0],
                               end=p['pair']['end']) for p, _ in pheld if p.get('pair')],
                   paired=sorted(paired),
                   kalshi_account=(st.get('kpos') or {}).get('at'),
                   review=st['review'] if (st.get('review') or {}).get('day') == str(TODAY) else None,
                   kalshi=dict(at=kl['at'], swept=kl['swept'], reviewed=kl['reviewed'], picks=len(kl['picks']),
                               pairs=len(kl['pairs']), cheaper=len(kl['cheaper']),
                               top=[dict(name=x['name'], side=x['side'], cost=round(x['cost'], 4), fair=x['fair'],
                                         ann=round(x['ann'], 4), checked=x['checked'], url=x['url'])
                                    for x in kl['picks'][:5]],
                               top_pairs=[dict(name=x['name'], pq=x['pq'], cost=round(x['cost'], 4), tot=round(x['tot'], 4),
                                               ann=round(x['ann'], 4), rel=x['rel'], checked=x['checked'])
                                          for x in kl['pairs'][:5]]) if kl else None)
    write(os.path.join(SITE, 'summary.json'), summary)
    print(f"built the hunt section (hunt/work/section.html): {len(main)} main, {len(extra)} appendix, {len(noask)} without an ask, "
          f"{summary['hold']} earn the APR reward, {summary['new']} new today, {len(st['dropped'])} dropped, "
          f"{len(st['resolved'])} resolved")
    for p, e in main[:10]:
        print(f"  {e['ann'] * 100:+7,.0f}%/yr {e['tot'] * 100:+4.0f}% {'APR ' if p.get('hold') else '    '}{p['side']} "
              f"{p['ask']:.3g} fair {p['fair']:.2f} ends {p['end']}  {p['name']}")
    print(f"positions: {len(held)} held outside pairs (the brief's Positions), {len(pheld)} pair legs (the pairs page), "
          f"{len(summary['held_above'])} with the bid above fair, {summary['held_unvalued']} without a fair value, "
          f"hold-vs-sell edge ${summary['held_edge']:+,.0f}")
    legs = {id(p) for p, _ in pheld}
    for p, h in pheld + held:
        if id(p) in legs and not p.get('pair'):
            print(f"  paired leg {p['held']['size']:>8,.0f} {p['side']} with no Kalshi leg left: on the pairs page, not in "
                  f"Positions  {p['name']}")
            continue
        if p.get('pair'):
            e = p['pair']
            print(f"  pair {e['n']:>8,.0f} Kalshi {e['kside']} + {p['side']} here: cost {e['cost']:,.2f}, pays {e['n']:,.0f} "
                  f"by {e['end']} ({e['locked_tot'] * 100:+.1f}% locked), sells {px(e['sell'])} a pair now, "
                  f"{'%+.1f%% left' % (e['tot'] * 100) if e.get('tot') is not None else 'no bids'} "
                  f"{pair_advice(e)[0]}  {p['name']}")
            continue
        fair = f"{p['fair']:.3f}" if p.get('fair') is not None else '–'
        hvs = f"{h['tot'] * 100:+.1f}% ({h['ann'] * 100:+,.0f}%/yr)" if h else '–'
        rec = (advice(p) or ('–',))[0]
        print(f"  held {p['held']['size']:>8,.0f} {p.get('outcome') or p['side']:4} bid {px(p.get('bid')):>5} "
              f"sells {px(h['sell'] if h else None):>5} "
              f"ask {px(p.get('ask')):>5} fair {fair:<5} hold vs sell {hvs:>16} {rec:<6}  {p['name']}")
    for p in st['dropped']:
        print(f"  dropped: {p['name']}: {p['reason']}")
    for p in st['resolved']:
        print(f"  resolved: {resolved_line(p)}")
    if kl:
        print(f"kalshi: {len(kl['picks'])} picks, {len(kl['pairs'])} cross-venue pairs, {len(kl['cheaper'])} book picks cheaper "
              f"on Kalshi, at prices from {kl['at']} ({kl['reviewed']} reviewed Kalshi markets)")
        for x in kl['pairs'][:5]:
            print(f"  pair {x['ann'] * 100:+7,.0f}%/yr {x['tot'] * 100:+.1f}% cost {x['cost']:.3f}: Kalshi {x['kside']} + "
                  f"Polymarket {x['pside']} ({x['rel']}{', checked' if x['checked'] else ''})  {x['name']}")
        for x in kl['picks'][:5]:
            print(f"  kalshi {x['ann'] * 100:+7,.0f}%/yr {x['tot'] * 100:+4.0f}% {x['side']} {x['cost']:.3f} fair {x['fair']:.2f} "
                  f"{'checked ' if x['checked'] else ''} {x['name']}")
    else:
        print('kalshi: no Kalshi data (scan found none, or the part failed)')


# ---------------------------------------------------------------- page

def esc(s):
    return html.escape(str(s or ''))


def pct(x):
    return f'{x * 100:+,.0f}%'


def px(x):
    return f'{x:.3g}' if x is not None else '–'


def fv(x):
    """A fair value: two decimals, three near the ends where the third one matters."""
    return f'{x:.3f}' if x >= 0.95 or x <= 0.05 else f'{x:.2f}'


def fair_was(p):
    """Under a pick's fair value: what it was in the last day's build, when the number shown has changed since."""
    was = p.get('prev_fair')
    if was is None or p.get('fair') is None or fv(was) == fv(p['fair']):
        return ''
    return f'<div class="sub">was {fv(was)}</div>'


def usd(x, sign=True):
    s = f'${abs(x):,.2f}'
    return (('+' if x >= 0 else '−') + s) if sign else s


def when(t, clock=True):
    d = datetime.datetime.fromtimestamp(t, TZ)
    return f'{d.day} {d:%b %H:%M}' if clock else f'{d.day} {d:%b}'


def life_rows(p, m):
    """A resolved pick's story, oldest first, as (time, label, text, reason or None): entering the book with the price and
    fair value then, each change of fair value (the reason shown with the last one), the wallet's buys and sales (fills
    of the same day and side together), resolution and redemption."""
    rows, hist = [], p.get('hist') or []
    if not hist:  # a pick from before the history was kept: what the book still knows
        hist = [dict(at=p['added'], ev='add', how='position' if p.get('origin') == 'position' else 'hunt'),
                dict(at=p.get('reviewed') or p['added'], ev='fair', fair=p.get('fair'), why=p.get('why') or '')]
    prev, last_change = None, None  # the last change of fair value shows its reason
    for i, x in enumerate(hist):
        if x['ev'] == 'add':
            prev = x.get('fair')
        elif x['ev'] == 'fair' and x.get('fair') is not None and x['fair'] != prev:
            last_change, prev = i, x['fair']
    prev = None
    for i, x in enumerate(hist):
        t, clock = ts(x['at']), len(str(x['at'])) > 10
        if x['ev'] == 'add':
            bits = [f"{p['side']} at a {px(x['ask'])} ask" if x.get('ask') else f"{p['side']}, no ask"]
            if x.get('fair') is not None:
                bits.append(f"fair {fv(x['fair'])}")
                if x.get('ask'):
                    bits.append(f"{(x['fair'] / x['ask'] - 1) * 100:+.0f}% to resolution")
            how = 'Into the book from the wallet' if x.get('how') == 'position' else 'Picked'
            rows.append((t, when(t, clock), f"{how}: {', '.join(bits)}", x.get('why')))
            prev = x.get('fair')
        elif x['ev'] == 'drop':
            rows.append((t, when(t, clock), 'Dropped from the book', x.get('why')))
        elif x.get('fair') is not None and x['fair'] != prev:
            text = f"Fair {fv(prev)} → {fv(x['fair'])}" if prev is not None else f"Fair {fv(x['fair'])}"
            rows.append((t, when(t, clock), text, x.get('why') if i == last_change else None))
            prev = x['fair']
    tr = (p.get('life') or {}).get('trades') or []
    groups = {}
    for x in tr:
        if x['kind'] == 'TRADE':
            g = groups.setdefault((datetime.datetime.fromtimestamp(x['t'], TZ).date(), x['side']),
                                  dict(t=x['t'], n=0, sh=0.0, cost=0.0, usdc=0.0))
            g['n'] += 1
            g['sh'] += x['size']
            g['cost'] += x['size'] * x['px']
            g['usdc'] += x['usdc']
    for (_, side), g in groups.items():
        fills = f" in {g['n']} fills" if g['n'] > 1 else ''
        rows.append((g['t'], when(g['t']), f"{'Bought' if side == 'BUY' else 'Sold'} {g['sh']:,.0f} shares at "
                                           f"{g['cost'] / g['sh']:.3f} for {usd(g['usdc'], False)}{fills}", None))
    if p.get('resolved_at'):
        t = ts(p['resolved_at'])
        early = (datetime.date.fromisoformat(p['end']) - datetime.date.fromisoformat(p['resolved_at'][:10])).days
        early = f", {early} days before its end date" if early >= 2 else ''
        rows.append((t, when(t), f"Resolved: {p['side']} {'won' if p['won'] else 'lost'}{early}", None))
    for x in tr:
        if x['kind'] == 'REDEEM':
            rows.append((x['t'], when(x['t']), f"Redeemed {x['size']:,.0f} shares for {usd(x['usdc'], False)}", None))
    if m and m['pay'] > 0.005 and not m['redeemed']:
        rows.append((int(NOW.timestamp()), 'Now', f"{m['left']:,.0f} shares to redeem for {usd(m['pay'], False)}", None))
    rows.sort(key=lambda r: r[0])
    return rows


def spark_html(p):
    """Our side's price from the pick's first day in the book to resolution, my fair value as a dashed step line (broken
    while the pick was out of the book) and the wallet's buys and sales as dots. GRAVE_JS adds the crosshair."""
    series = (p.get('life') or {}).get('series') or []
    if len(series) < 2:
        return ''
    x0, x1 = series[0][0], series[-1][0]
    steps = []  # (time, fair or None)
    for x in p.get('hist') or []:
        if x['ev'] == 'drop':
            steps.append((ts(x['at']), None))
        elif x.get('fair') is not None:
            steps.append((ts(x['at']), x['fair']))
    groups = {}
    for x in (p.get('life') or {}).get('trades') or []:
        if x['kind'] == 'TRADE' and x0 <= x['t'] <= x1:
            g = groups.setdefault((datetime.datetime.fromtimestamp(x['t'], TZ).date(), x['side']), [x['t'], 0.0, 0.0])
            g[1] += x['size']
            g[2] += x['size'] * x['px']
    dots = [(side, g[0], g[2] / g[1], g[1]) for (_, side), g in groups.items() if g[1]]
    vals = [v for _, v in series] + [f for t, f in steps if f is not None and t <= x1] + [d[2] for d in dots]
    lo, hi = min(vals), max(vals)
    pad = max((hi - lo) * 0.08, 0.01)
    lo, hi = max(0.0, lo - pad), min(1.0, hi + pad)
    X = lambda t: (min(max(t, x0), x1) - x0) / (x1 - x0) * 1000
    Y = lambda v: (hi - v) / (hi - lo) * 100
    line = ' '.join(f'{X(t):.1f},{Y(v):.2f}' for t, v in series)
    path = []
    for i, (t, f) in enumerate(steps):
        if f is None or t > x1:
            continue
        end = steps[i + 1][0] if i + 1 < len(steps) else x1
        if path and i and steps[i - 1][1] is not None:
            path.append(f'V{Y(f):.2f}')
        else:
            path.append(f'M{X(t):.1f},{Y(f):.2f}')
        path.append(f'H{X(min(end, x1)):.1f}')
    pct_x = lambda t: X(t) / 10
    marks = ''.join(f'<span class="dot{" sell" if side == "SELL" else ""}" style="left:{pct_x(t):.2f}%;top:{Y(v):.2f}%"></span>'
                    for side, t, v, _ in dots)
    label = (f"Price of {p['side']} from {series[0][1]:.2f} on {when(x0, False)} to {series[-1][1]:.2f} on {when(x1, False)}"
             + (f", fair value last {fv(steps[-1][1])}" if steps and steps[-1][1] is not None else ''))
    fair_data = ' '.join(f"{t},{'' if f is None else f}" for t, f in steps)
    return (f'<div class="spark" role="img" aria-label="{esc(label)}" data-x0="{x0}" data-x1="{x1}" data-lo="{lo:.4f}" '
            f'data-hi="{hi:.4f}" data-pts="{" ".join(f"{t},{v}" for t, v in series)}" data-fair="{fair_data}">'
            f'<svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">'
            f'<path class="fl" d="{" ".join(path)}" vector-effect="non-scaling-stroke"/>'
            f'<polyline class="pl" points="{line}" vector-effect="non-scaling-stroke"/></svg>{marks}'
            f'<span class="yl" style="top:0">{hi:.2f}</span><span class="yl lo" style="top:100%">{lo:.2f}</span>'
            f'<span class="xl" style="left:0">{when(x0, False)}</span><span class="xl" style="right:0">{when(x1, False)}</span></div>'
            f'<p class="key"><span class="k-pl"></span>price of {p["side"]}<span class="k-fl"></span>my fair value'
            + ('<span class="k-buy"></span>buy' if any(d[0] == 'BUY' for d in dots) else '')
            + ('<span class="k-sell"></span>sale' if any(d[0] == 'SELL' for d in dots) else '') + '</p>')


def grave_html(p):
    """One resolved pick as a card: the result, the money, the price path and the story from entering the book."""
    m = money(p)
    won = p['won']
    res = f'<b class="res {"up" if won else "down"}">{"Won" if won else "Lost"}</b>'
    fairs = [x['fair'] for x in p.get('hist') or [] if x.get('fair') is not None] or ([p['fair']] if p.get('fair') is not None else [])
    fair_cell = (f'{fv(fairs[0])} → {fv(fairs[-1])}' if len(fairs) > 1 and fairs[0] != fairs[-1]
                 else fv(fairs[-1]) if fairs else '–')
    if m:
        head = (f'<div class="g-pl {"up" if m["pnl"] >= 0 else "down"}"><b>{usd(m["pnl"])}</b>'
                f'<span>{m["ret"] * 100:+.1f}% in {max(round(m["days"]), 1)} day{"s" if round(m["days"]) != 1 else ""}</span></div>')
        nums = [('In', usd(m['cost'], False)), ('Back', usd(m['back'], False)), ('A year', pct(m['ann'])), ('Fair', fair_cell)]
    else:
        a = first_add(p)
        paper = ((1.0 if won else 0.0) / a['ask'] - 1) if a and a.get('ask') else None
        head = (f'<div class="g-pl {"up" if (paper or 0) >= 0 else "down"}"><b>{pct(paper) if paper is not None else "–"}</b>'
                f'<span>not held: at the {px(a["ask"])} ask</span></div>' if paper is not None else
                '<div class="g-pl"><b>–</b><span>not held</span></div>')
        nums = [('Ask then', px(a['ask']) if a and a.get('ask') else '–'), ('Paid', '$1' if won else '$0'),
                ('In book', f"{max((ts(p['resolved_at']) - ts(a['at'])) // 86400, 0)} days" if a and p.get('resolved_at') else '–'),
                ('Fair', fair_cell)]
    rows = ''.join(f'<li><time>{esc(label)}</time><div>{esc(text)}{f"<p class=why>{esc(why)}</p>" if why else ""}</div></li>'
                   for _, label, text, why in life_rows(p, m))
    return (f'<article class="grave" id="r{esc(p["id"])}"><div class="g-head"><div><a href="{esc(p["url"])}">{esc(p["name"])}</a>'
            f'<div class="meta">{side_pill(p)}{res}{"<span class=held>Held</span>" if m else ""}</div></div>{head}</div>'
            f'<dl class="g-nums">{"".join(f"<div><dt>{k}</dt><dd>{esc(v)}</dd></div>" for k, v in nums)}</dl>'
            f'{spark_html(p)}<ol class="life">{rows}</ol></article>')


def graves_html(resolved):
    ms = [money(p) for p in resolved]
    won = sum(1 for p in resolved if p['won'])
    held = [m for m in ms if m]
    tally = f"{won} won, {len(resolved) - won} lost"
    if held:
        cost, pnl = sum(m['cost'] for m in held), sum(m['pnl'] for m in held)
        tally += (f". The wallet held {len(held)} of them: {usd(cost, False)} in, {usd(cost + pnl, False)} back, "
                  f"<b class=\"{'up' if pnl >= 0 else 'down'}\">{usd(pnl)}</b> ({pnl / cost * 100:+.1f}%)")
    return (f'<section id="hunt-resolved"><h3>Resolved since the last run: {len(resolved)}</h3><p class="note">{tally}. '
            'Each bet from the day it entered the book: the price and my fair value then, every change of fair value, '
            'the wallet\'s buys and sales, resolution and redemption. <b>In</b> is what the buys cost, fees included; '
            '<b>Back</b> is what sales fetched plus $1 a share held at resolution when our side won; <b>A year</b> is the '
            f'return over the days from the first buy to resolution, as a yearly rate (at least {ANN_MIN_DAYS} days).</p>'
            f'<div class="graves">{"".join(grave_html(p) for p in resolved)}</div></section>')


def side_pill(p):
    out = p.get('outcome') or p['side']
    label = out.upper() if out.lower() in ('yes', 'no') else out
    return f'<span class="side {p["side"].lower()}">{esc(label)}</span>'


def smart_cell(p):
    s = p.get('smart') or {}
    if s.get('share') is None:
        return '<span class="faint">–</span>'
    v = s['share'] * 100
    t = 'up' if v >= 60 else 'down' if v <= 40 else ''
    tip = esc('Ours: ' + (', '.join(s['top_ours']) or 'none') + ' · Theirs: ' + (', '.join(s['top_theirs']) or 'none'))
    return f'<b class="{t}" title="{tip}">{v:.0f}%</b><div class="sub">${s["ours"]:,} v ${s["theirs"]:,}</div>'


def live_attrs(p):
    """What the page's Refresh button needs to redo a row's math at live prices: the built bid and ask too,
    which its "was" lines and the Rec column compare against. A paired position also carries its pair (data-pair):
    the Kalshi leg as built (Kalshi's API refuses browser requests) and the Polymarket legs' total, for REFRESH_JS's
    pairNow."""
    fair = '' if p.get('fair') is None else p['fair']
    nz = lambda x: '' if x is None else x
    pair = ''
    if p.get('held') and p.get('pair'):
        e = p['pair']
        pair = esc(json.dumps(dict(kc=e['kcount'], pt=e['ptotal'], nl=e['nlegs'], ks=e['ksell'] and round(e['ksell'], 6),
                                   cpp=round(e['cost'] / e['n'], 6), lt=round(e['locked_tot'], 6), end=e['end'])))
        pair = f' data-pair="{pair}"'
    return (f'data-token="{esc(p["token"])}" data-fair="{fair}" data-end="{esc(p["end"])}" data-hold="{1 if p.get("hold") else 0}" '
            f'data-held="{1 if p.get("held") else 0}" data-bid="{nz(p.get("bid"))}" data-ask="{nz(p.get("ask"))}"{pair}')


def other_quote(name, x):
    """The other side of the book under a row's price: "bid 0.86" under an ask, "ask 0.87" under a bid."""
    return f'<div class="sub">{f"{name} {px(x)}" if x else f"no {name}s"}</div>'


def rec_cell(p):
    a = advice(p)
    if not a:
        return '<span class="faint">–</span>'
    label, tone, sub = a
    return f'<b class="{tone}">{label}</b>' + (f'<div class="sub">{esc(sub)}</div>' if sub else '')


def held_badge(h):
    """A held pick's badge: what the shares cost and their average entry, e.g. "$36 @ 0.30" (markHeld mirrors it)."""
    if not h.get('size') or not h.get('avg'):
        return '<span class="held">Held</span>'
    return (f'<span class="held" title="{h["size"]:,.0f} shares at an average {h["avg"]:.3f}">'
            f'${h["size"] * h["avg"]:,.0f} @ {fv(h["avg"])}</span>')


def edge_sigma(ask, fair):
    """A pick's edge per unit of risk, held to resolution (Mads's request, 4 Dec 2026): (fair − ask) ÷ √(fair × (1 − fair)),
    the bet's Sharpe ratio, which the stake doesn't change; and σ, the standard deviation of its return per dollar,
    √(fair × (1 − fair)) ÷ ask. Holding rewards and fees are left out. REFRESH_JS's edgeSigma() mirrors it."""
    if not ask or fair is None or not 0 < fair < 1:
        return None, None
    sd = (fair * (1 - fair)) ** 0.5
    return (fair - ask) / sd, sd / ask


def es_tone(z):
    """Edge/σ's colour: green from 0.4 (a 0.65 ask on a 0.84 fair is 0.52), red under 0.2 (a 0.07 ask on a 0.12 fair
    is 0.15). REFRESH_JS's pick() uses the same cut-offs."""
    return 'up' if z >= 0.4 else 'down' if z < 0.2 else ''


def es_cell(ask, fair):
    z, sd = edge_sigma(ask, fair)
    if z is None:
        return '<span class="faint">–</span>'
    return f'<b class="{es_tone(z)}">{z:.2f}</b><div class="sub">σ {sd * 100:,.0f}% per $</div>'


def by_date(end):
    """A resolution date as the Per yr cell writes it: "31 Dec", with the year when it is 300 days or more away."""
    d = datetime.date.fromisoformat(end)
    return f'{d.day} {d:%b}' + (f' {d.year}' if (d - TODAY).days >= 300 else '')


def ret_tone(ann):
    return 'r3' if ann >= 1 else 'r2' if ann >= 0.5 else 'r1' if ann >= MAIN_ANN else 'r0'


def pick_word(p):
    """A pick's side as Polymarket's badge writes it: Yes, No, or the outcome's name."""
    out = p.get('outcome') or p['side']
    return out.capitalize() if out.lower() in ('yes', 'no') else out


def row_html(i, p, e):
    """A Picks (or Slower picks) row, drawn as the Positions list since 4 Dec 2026 (Mads's request): market image, name,
    side and badges; Ask with my fair value under it (green above the ask) and the best bid; Per yr with the return to
    resolution; Edge/σ; Smart $; Depth; Rec. A click opens the details row under it (tr.more): the fair value's change,
    the resolution date, the chance of losing the stake, and my reasoning."""
    badges = ''
    if p.get('hold'):
        badges += '<span class="apr">3.25% APR</span>'
    if p.get('held'):
        badges += held_badge(p['held'])
    if p.get('tag'):
        badges += f'<span class="tag">{esc(p["tag"])}</span>'
    if p.get('added') == str(TODAY):
        badges += '<span class="new">New</span>'
    prev = p.get('prev_ask')
    if p.get('added') == str(TODAY) or prev is None or abs(p['ask'] - prev) < 0.0005:
        move = ''
    else:  # cheaper entry is good news for us
        move = f' <span class="pm-was {"up" if p["ask"] < prev else "down"}">was {pm_cents(prev)}</span>'
    word = pick_word(p)
    d = p['fair'] - p['ask']
    fcls = 'flat' if abs(d) < 0.0005 else 'up' if d > 0 else 'down'
    ftip = f'My fair value for {word}: {pm_cents(p["fair"])}, {"+" if d >= 0 else "−"}{abs(d) * 100:.1f}¢ against the ask'
    ask = (f'<b>{pm_cents(p["ask"])}</b>{move}'
           f'<div class="pm-fair {fcls}" title="{esc(ftip)}"><span class="k">Fair</span> {pm_cents(p["fair"])}</div>'
           f'<div class="pm-q">{"Bid " + pm_cents(p["bid"]) if p.get("bid") else "No bids"}</div>')
    bonus = f'<div class="sub gold">incl. +{e["bonus"] * 100:.1f}% reward</div>' if p.get('hold') else ''
    z, _ = edge_sigma(p['ask'], p['fair'])
    s = (p.get('smart') or {}).get('share')
    sv = lambda x: '' if x is None else round(x, 6)
    img = (f'<img src="{esc(p["icon"])}" alt="" loading="lazy" width="48" height="48">' if p.get('icon')
           else '<span class="pm-ph"></span>')
    title = p.get('q') or p['name']
    days = max((datetime.date.fromisoformat(p['end']) - TODAY).days, 0)
    figs = [('Fair', f'<b>{fv(p["fair"])}</b>{fair_was(p)}'),
            ('Resolves', f'<b>{by_date(p["end"])}</b><div class="sub">in {days:,} day{"s" * (days != 1)}</div>'),
            ('Lose the stake', f'<b>{(1 - p["fair"]) * 100:.0f}%</b><div class="sub">at my fair value</div>')]
    dl = ''.join(f'<div><dt>{k}</dt><dd data-k="{k}">{v}</dd></div>' for k, v in figs)
    why = f'<p class="why">{esc(p["why"])}</p>' if p.get('why') else ''
    return f'''<tr id="m{esc(p['id'])}" {live_attrs(p)} data-i="{i}">
  <td class="mkt"><div class="pm-m">{img}<div class="pm-t"><a href="{esc(p['url'])}" title="{esc(title)}">{esc(p['name'])}</a><div class="pm-sub meta"><span class="pmb {p['side'].lower()}"><span class="side">{esc(word)}</span></span>{badges}</div></div></div></td>
  <td class="pm-an" data-k="Ask">{ask}</td>
  <td class="num ret {ret_tone(e['ann'])}" data-k="Per yr" data-v="{sv(e['ann'])}"><b>{pct(e['ann'])}</b><div class="sub">{pct(e['tot'])} by <span class="by">{by_date(p['end'])}</span></div>{bonus}</td>
  <td class="num c-es" data-k="Edge/σ" data-v="{sv(z)}">{es_cell(p['ask'], p['fair'])}</td>
  <td class="num c-smart" data-k="Smart $" data-v="{sv(s)}">{smart_cell(p)}</td>
  <td class="num c-depth" data-k="Depth" data-v="{p.get('depth') or 0}">${p.get('depth') or 0:,}</td>
  <td class="rec" data-k="Rec">{rec_cell(p)}</td>
  <td class="pm-xc"><button type="button" class="pm-x" aria-expanded="false" aria-label="Details: {esc(p['name'])}"></button></td>
</tr>
<tr class="more" data-for="{esc(p['token'])}" hidden><td colspan="{PICK_COLS}"><div class="pm-more"><dl class="pm-figs">{dl}</dl>{why}</div></td></tr>'''


PICK_COLS = 8


def sort_th(label, key, cls, title, first='desc', state='none'):
    """A sortable column head of a Polymarket-style list: SORT_JS sorts by the cells' data-v, first click `first`, the
    next one reversed. `state` marks the head the list opens sorted by."""
    return (f'<th class="{cls}" title="{title}" data-sort="{key}" data-first="{first}" aria-sort="{state}">'
            f'<button type="button" class="sort">{label}</button></th>')


def table_html(rows, tid):
    """The Picks list (or Slower picks), in the build's order: today's new picks, then by Per yr. A head sorts it."""
    head = ('<thead><tr><th class="mkt">Market</th>'
            '<th class="pm-an" title="Best ask for our side. Under it, my fair value: green when it is above the ask; then the '
            'best bid.">Ask<span class="pm-i" aria-hidden="true">i</span></th>' +
            sort_th('Per yr', 'Per yr', 'num ret', 'The return to resolution ÷ years to it. Under it, the return to '
                    'resolution, with the holding reward') +
            sort_th('Edge/σ', 'Edge/σ', 'num c-es', 'Edge per unit of risk: (fair − ask) ÷ √(fair × (1 − fair)), the '
                    'bet\'s Sharpe ratio held to resolution. Higher is steadier money; green from 0.4, red under 0.2. '
                    'Under it, σ: the standard deviation of the return per dollar staked') +
            sort_th('Smart $', 'Smart $', 'num c-smart', 'Share of smart-money dollars on our side') +
            sort_th('Depth', 'Depth', 'num c-depth', 'Dollars on offer within 2¢ of the ask') +
            '<th class="rec" title="Bigger or smaller edge: the return to resolution against the last run (after a refresh, '
            'against the build). Edge gone: the ask is at or above fair. A pick you hold gets the positions\' call instead.">Rec</th>'
            '<th class="pm-xc"><span class="vh">Details</span></th></tr></thead>')
    body = '\n'.join(row_html(i, p, e) for i, (p, e) in enumerate(rows, 1))
    return f'<div class="pm-box"><table class="pm pm-picks" id="{tid}">{head}<tbody>{body}</tbody></table></div>'


def held_row_html(i, p, h):
    d = p['held']
    badges = ''
    if p.get('hold'):
        badges += '<span class="apr">3.25% APR</span>'
    if p.get('origin') != 'position':
        badges += '<span class="new">Hunt pick</span>'
    if p.get('tag'):
        badges += f'<span class="tag">{esc(p["tag"])}</span>'
    pr = p.get('pair')
    if pr:
        part = f'{pr["n"]:,.0f} of {pr["kcount"]:,.0f}' if pr['nlegs'] > 1 else f'{pr["kcount"]:,.0f}'
        badges += (f'<a class="tag pair" href="{esc(pr["kurl"])}" title="Hedged on Kalshi: {pr["kcount"]:,.0f} {pr["kside"]} '
                   f'contracts at an average {pr["kavg"]:.3f}'
                   + (f', shared with {pr["nlegs"] - 1} other Polymarket position{"s" if pr["nlegs"] > 2 else ""}' if pr['nlegs'] > 1 else '')
                   + f'. Rec and the hold-vs-sell figures are the pair\'s.">Pair: Kalshi {pr["kside"]} {part} @ {fv(pr["kavg"])}</a>')
    prev = p.get('prev_bid')
    move = ''
    if p.get('bid') and prev is not None and abs(p['bid'] - prev) >= 0.005:  # a higher bid is good news for a holder
        move = f'<div class="sub {"up" if p["bid"] > prev else "down"}">was {px(prev)}</div>'
    sells = ''
    if h and (p['bid'] - h['sell'] >= 0.005 or h['sold'] < d['size'] - 0.5):  # half a cent under the bid, or shares left
        short = d['size'] - h['sold']
        sells = f'<div class="sub">sells at {px(h["sell"])}</div>' + (f'<div class="sub down">{short:,.0f} sh find no bid</div>' if short >= 0.5 else '')
    if pr:
        fair = '<b>Pair</b><div class="sub">hedged on Kalshi</div>'
    elif p.get('fair') is None:
        fair = '<span class="faint">–</span><div class="sub">not valued yet</div>'
    else:
        fair = f'<b>{fv(p["fair"])}</b>{fair_was(p)}'
    if pr:  # the pair's figures: both legs sold now against the $1 a pair is sure to pay
        h = pr.get('tot') is not None and dict(tot=pr['tot'], ann=pr['ann'], edge=pr['edge'], value=pr['value'], bonus=0,
                                                sell=pr['psell'], sold=pr['sold'])
    if pr and h:
        tone = 'down' if h['tot'] < 0 else 'flat' if h['tot'] < 0.02 else 'up'
        hvs = f'<b class="{tone}">{h["tot"] * 100:+.1f}%</b><div class="sub">the pair</div>'
        per_yr = f'<b class="{tone}">{pct(h["ann"])}</b>'
        edge = f'<b class="{tone}">{"+" if h["edge"] >= 0 else "−"}${abs(h["edge"]):,.0f}</b><div class="sub">on ${h["value"]:,.0f}</div>'
    elif h:
        tone = 'down' if h['tot'] < 0 else 'flat' if h['tot'] < 0.02 else 'up'
        bonus = f'<div class="sub gold">incl. +{h["bonus"] * 100:.1f}% reward</div>' if p.get('hold') else ''
        hvs = f'<b class="{tone}">{h["tot"] * 100:+.1f}%</b>{bonus}'
        per_yr = f'<b class="{tone}">{pct(h["ann"])}</b>'
        edge = f'<b class="{tone}">{"+" if h["edge"] >= 0 else "−"}${abs(h["edge"]):,.0f}</b><div class="sub">on ${h["value"]:,.0f}</div>'
    else:
        hvs = per_yr = edge = '<span class="faint">–</span>'
    why = f'<p class="why">{esc(p["why"])}</p>' if p.get('why') else ''
    if pr:
        why = f'<p class="why">{esc(pair_story(pr))}</p>' + why
    # each sortable cell's value for SORT_JS (empty sorts last); REFRESH_JS rewrites them with the cells
    a = advice(p)
    sv = lambda x: '' if x is None else round(x, 6)
    rank = REC_RANK.get(a[1]) if a else None
    tok = esc(p['token'])
    now = d.get('now') or (d['value'] / d['size'] if d.get('value') and d.get('size') else None)
    traded = d['size'] * d['avg']
    title = d.get('title') or p.get('q') or p['name']
    word = d.get('outcome') or p.get('outcome') or ('No' if p['side'] == 'NO' else 'Yes')
    img = (f'<img src="{esc(d["icon"])}" alt="" loading="lazy" width="48" height="48">' if d.get('icon')
           else '<span class="pm-ph"></span>')
    slug = (re.match(r'https://polymarket\.com/event/([^/?#"]+)', p.get('url') or '') or [None, ''])[1]
    figs = [('Bid', f'<b>{px(p.get("bid"))}</b>{other_quote("ask", p.get("ask"))}{move}{sells}'), ('Fair', fair),
            ('Hold vs sell', hvs), ('Per yr', per_yr), ('$ edge', edge), ('Smart $', smart_cell(p))]
    dl = ''.join(f'<div><dt>{k}</dt><dd data-k="{k}">{v}</dd></div>' for k, v in figs)
    return f'''<tr {live_attrs(p)} data-size="{d['size']}" data-avg="{d['avg']}" data-sell="{sv(h and h['sell'])}" data-i="{i}" data-word="{esc(word)}">
  <td class="mkt"><div class="pm-m">{img}<div class="pm-t"><a href="{esc(p['url'])}" title="{esc(title)}">{esc(title)}</a><div class="pm-sub"><span class="pmb {p['side'].lower()}"><span class="side">{esc(word)}</span> <span class="pmb-avg">{pm_cents(d['avg'])}</span></span><span data-k="Held">{d['size']:,.1f} shares</span></div></div></div></td>
  <td class="pm-an" data-k="Now">{pm_now(d['avg'], now, None if pr else p.get('fair'), word, bool(pr), p.get('bid'))}</td>
  <td class="num c-traded" data-k="Traded" data-v="{sv(traded)}">{pm_usd(traded)}</td>
  <td class="num c-towin" data-k="To win" data-v="{sv(d['size'])}">{pm_usd(d['size'])}</td>
  {pos_cell('value', tok)}
  {pos_cell('d24', tok)}
  <td class="rec" data-k="Rec" data-v="{sv(rank)}">{rec_cell(p)}</td>
  <td class="pm-xc"><button type="button" class="pm-x" aria-expanded="false" aria-label="Details: {esc(title)}"></button></td>
</tr>
<tr class="more" data-for="{tok}" data-event="{esc(slug)}" hidden><td colspan="{HELD_COLS}"><div class="pm-more"><div class="meta">{badges}</div><dl class="pm-figs">{dl}</dl>{why}<!--pos:why:{tok}--></div></td></tr>'''


def pm_cents(x):
    """A price as Polymarket's list writes it: 91.5¢, 93¢ (PM_JS's cents() mirrors it)."""
    c = int(x * 1000 + 0.5) / 10
    c = 99.9 if x < 1 and c >= 100 else 0.1 if x > 0 and c <= 0 else c
    return (f'{c:.0f}' if c == int(c) else f'{c:.1f}') + '¢'


def pm_usd(x):
    return f'${abs(x):,.2f}'


def pm_now(avg, now, fair, word, pair=False, bid=None):
    """The Positions list's Avg → Now cell: your average price, Polymarket's price now, and under them my fair value for
    your side, green when it is above the price and red when below; under a red one, the best bid for your side (Mads's
    request, 4 Dec 2026). REFRESH_JS's face() and pmBid() redo it after a refresh."""
    top = f'{pm_cents(avg)} <span class="to">→</span> <b>{pm_cents(now) if now is not None else "–"}</b>'
    if pair:
        return top + '<div class="pm-fair flat" title="Hedged on Kalshi: Rec and the hold-vs-sell figures are the pair\'s">Pair</div>'
    if fair is None:
        return top + '<div class="pm-fair flat" title="No fair value yet">Fair –</div>'
    d = fair - now if now is not None else 0
    cls = 'flat' if abs(d) < 0.0005 else 'up' if d > 0 else 'down'
    tip = (f'My fair value for {word}: {pm_cents(fair)}' +
           (f', {"+" if d >= 0 else "−"}{abs(d) * 100:.1f}¢ against the price now' if now is not None else ''))
    out = top + f'<div class="pm-fair {cls}" title="{esc(tip)}"><span class="k">Fair</span> {pm_cents(fair)}</div>'
    if cls == 'down' and bid:
        out += pm_bid(bid)
    return out


def pm_bid(bid):
    """The best bid under a red fair value (REFRESH_JS's pmBid() writes the same)."""
    return (f'<div class="pm-bid" title="The best bid for your side now: what your first shares would sell at">'
            f'<span class="k">Bid</span> {pm_cents(bid)}</div>')


# The Positions table's parts that come from the brief's refresh.py, which fills them in when it puts this section on the
# page: Value (the position at Polymarket's mid, with its P/L) and 24h (the day's change net of trades, with its chart)
# per row, a "Why it moved" note in the details row under a big mover (the pos:why comment), and the totals (the
# comments in the footer). Until then a cell shows a dash, and a comment shows nothing.
# Since 3 Dec 2026 (Mads's request) the table is drawn as Polymarket's own positions list: market image, side at the
# average price and shares, Avg → Now with my fair value under it, Traded, To win, Value; then 24H and Rec. Each position
# has a details row under it (tr.more, hidden until the row is clicked) with its badges, the hunt's figures (Bid, Fair,
# Hold vs sell, Per yr, $ edge, Smart $), my reasoning and the "Why it moved" note.
HELD_COLS = 8
# The Polymarket-style lists for the section's CSS: all three, and the two Picks lists (table_html)
PMT = ':is(#hunt-held-table, #hunt-picks-table, #hunt-slower-table)'
PKT = ':is(#hunt-picks-table, #hunt-slower-table)'


def pos_cell(kind, tok):
    label, cls = {'value': ('Value', 'num c-val'), 'd24': ('24h', 'd24')}[kind]
    return f'<td class="{cls}" data-k="{label}" data-pos="{kind}:{tok}"><span class="faint">–</span></td>'


def held_value(p):
    """A held position's value for the build's order: Polymarket's figure from the last positions sync, else its shares
    at the mid (or whichever quote there is)."""
    d = p['held']
    if d.get('value'):
        return d['value']
    q = [x for x in (p.get('bid'), p.get('ask')) if x]
    return d['size'] * (sum(q) / len(q) if q else d['avg'])


# The positions' Rec column sorts by the call: sell, reduce, keep, expand (advice()'s tones; REFRESH_JS has the same)
REC_RANK = {'down': 0, 'warn': 1, 'ink': 2, 'up': 3}
# The Rec filter's chips, in that order: the call, its tone, and the chip's tooltip
REC_CALLS = [('Edge reversed, sell', 'down', f'Sell price more than {MIN_EDGE * 100:.0f}% over fair'),
             ('Edge gone, reduce', 'warn', f'Sell price at fair up to {MIN_EDGE * 100:.0f}% over'),
             ('Keep', 'ink', 'Below fair; with Bigger edge, keep and Smaller edge, keep'),
             ('Expand', 'up', 'Below fair, and buying more at the ask would make Picks; with Bigger and Smaller edge, expand')]


def held_table_html(held):
    def th(label, key, cls, title, first='desc'):
        """The table opens largest Value first (cmd_build's order, which SORT_JS redoes from the cells), so that head
        starts out marked."""
        return sort_th(label, key, cls, title, first, 'descending' if key == 'Value' else 'none')
    head = ('<thead><tr><th class="mkt">Market</th>'
            '<th class="pm-an" title="Your average price, then Polymarket\'s price now (the midpoint). Under them, my fair value '
            'for your side: green when it is above the price, red when below.">Avg → Now<span class="pm-i" aria-hidden="true">i</span></th>' +
            th('Traded', 'Traded', 'num c-traded', 'Shares × your average price') +
            th('To win', 'To win', 'num c-towin', 'What the shares pay if your side wins: $1 each') +
            th('Value', 'Value', 'num c-val', 'The position at Polymarket\'s price now, with the P/L against what it cost') +
            th('24H', '24h', 'd24', 'The last 24 hours: the change in the position\'s value net of your trades, with the '
               'price chart (dashed: the price 24 hours ago)') +
            th('Rec', 'Rec', 'rec', f'Edge reversed, sell: sell price more than {MIN_EDGE * 100:.0f}% over fair. Edge gone, '
               f'reduce: sell price at fair up to {MIN_EDGE * 100:.0f}% over. Expand: below fair, and buying more at the ask '
               'would make Picks. Keep: below fair. Bigger or smaller edge first when hold vs sell moved since the last run '
               '(after a refresh, since the build). Sorts sell first, then reduce, keep and expand.', 'asc') +
            '<th class="pm-xc"><span class="vh">Details</span></th></tr></thead>')
    body = '\n'.join(held_row_html(i, p, h) for i, (p, h) in enumerate(held, 1))
    # the totals: refresh.py fills in the comments (see pos_cell)
    towin = sum(p['held']['size'] for p, _ in held)
    foot = ('<tfoot><tr>'
            f'<td class="mkt">Total, {len(held)} open positions</td><td class="pm-an"></td>'
            '<td class="num c-traded"><!--pos:foot:traded--></td>'
            f'<td class="num c-towin">{pm_usd(towin)}</td>'
            '<td class="num c-val"><!--pos:foot:value--></td>'
            '<td class="d24"><!--pos:foot:d24--></td>'
            '<td class="rec"><!--pos:foot:sell--></td><td class="pm-xc"></td></tr></tfoot>')
    ranks = [REC_RANK[a[1]] if a else None for a in (advice(p) for p, _ in held)]
    return (f'{rec_filter_html(ranks)}<div class="pm-box"><table class="pm" id="hunt-held-table">{head}'
            f'<tbody>{body}</tbody>{foot}</table></div>')


def rec_filter_html(ranks):
    """The positions' Rec filter (SORT_JS): a toggle chip per call with its count, from the rows' REC_RANK (None for a
    position not valued yet). None pressed shows every row; SORT_JS redoes the counts after a refresh."""
    def chip(key, label, tone, n, title):
        return (f'<button type="button" class="{tone}" data-rec="{key}" aria-pressed="false" title="{title}"'
                f'{" disabled" if not n else ""}>{label} <span class="c">{n}</span></button>')
    chips = (f'<button type="button" data-rec="" aria-pressed="true" title="Every position">All <span class="c">{len(ranks)}</span></button>' +
             ''.join(chip(REC_RANK[tone], label, tone, ranks.count(REC_RANK[tone]), title) for label, tone, title in REC_CALLS))
    if None in ranks:
        chips += chip('none', 'Not valued', 'flat', ranks.count(None), 'No fair value yet, so no call')
    return (f'<div class="rec-filter" id="hunt-rec-filter" role="group" aria-label="Show positions by Rec"><span class="k">Show</span>'
            f'{chips}</div>')

def pairs_note(pheld):
    """The Positions note's last sentence: the pairs' legs are on the pairs page, out of this table and the brief's
    totals and Profit/Loss."""
    if not pheld:
        return ''
    n = len(pheld)
    return (f'<b>Pairs</b>: {n} Polymarket position{"s" if n != 1 else ""} hedged on Kalshi {"are" if n != 1 else "is"} '
            'left out of this table, the totals and Profit/Loss; <a href="/pairs/#pairs-mine">the pairs page</a> has '
            'them with their Kalshi legs and the pairs\' own P/L.')


def by_pair(mine):
    """The held pairs' Polymarket legs [(position, pair_econ)] grouped by Kalshi ticker, in the order first met:
    [(legs, pair_whole)]."""
    out = {}
    for p, e in mine:
        out.setdefault(e['ticker'], []).append((p, e))
    return [(legs, pair_whole([e for _, e in legs])) for legs in out.values()]


def mine_html(mine):
    """The pairs you hold (pair_econ), whole: the Kalshi leg and every Polymarket leg it hedges, what they cost, what
    they are sure to pay and what both sides sell for now. Built once; Refresh leaves it (the Positions table's paired
    rows redo the Polymarket legs)."""
    rows = []
    for i, (legs, e) in enumerate(by_pair(mine), 1):
        a = pair_advice(e)
        end = datetime.date.fromisoformat(e['end'])
        left = (f'<b>{e["tot"] * 100:+.1f}%</b><div class="sub">{pct(e["ann"])}/yr</div>' if e.get('tot') is not None
                else '<span class="faint">–</span>')
        poly = ''.join(f'<br><a href="{esc(p["url"])}">{esc(p["name"])}</a> <span class="faint">on Polymarket</span>'
                       f'<div class="meta"><span class="tag">{esc(REL_TEXT.get(x["rel"], x["rel"]))}</span></div>'
                       for p, x in legs)
        pleg = '<br>'.join(f'<b>{p["side"]} {x["pcount"]:,.0f}</b><div class="sub">@ {p["held"]["avg"]:.3f}</div>'
                           for p, x in legs)
        rows.append(f'''<tr>
  <td class="n">{i}</td>
  <td class="mkt"><a href="{esc(e['kurl'])}">{esc(e['kname'])}</a> <span class="faint">on Kalshi</span>{poly}</td>
  <td class="num" data-k="Kalshi leg"><b>{e['kside']} {e['kcount']:,.0f}</b><div class="sub">@ {e['kavg']:.3f} + ${e['kfees']:,.2f} fees</div></td>
  <td class="num" data-k="Polymarket leg">{pleg}</td>
  <td class="num" data-k="Cost"><b>${e['cost']:,.2f}</b><div class="sub">{e['cost'] / e['n']:.3f} a pair</div></td>
  <td class="num" data-k="Pays at least"><b>${e['n']:,.0f}</b><div class="sub">by {end.day} {end:%b}</div></td>
  <td class="num" data-k="Locked"><b class="{'up' if e['locked'] >= 0 else 'down'}">{"+" if e['locked'] >= 0 else "−"}${abs(e['locked']):,.2f}</b><div class="sub">{e['locked_tot'] * 100:+.1f}%</div></td>
  <td class="num" data-k="Sell now"><b>{px(e['sell'])}</b><div class="sub">a pair</div></td>
  <td class="num" data-k="Left">{left}</td>
  <td class="rec" data-k="Rec"><b class="{a[1]}">{a[0]}</b><div class="sub">{esc(a[2])}</div></td>
</tr>''')
    at = str(mine[0][1]['at'] or 'never').replace('T', ' ') if mine else ''
    return (f'<h4>Your pairs</h4><p class="note">Read from your Kalshi account (read-only key) at {esc(at)}. A pair pays '
            'at least $1 whatever happens; one Kalshi position can hedge several Polymarket positions, its contracts '
            'shared among them. <b>Locked</b> is that against what both sides cost with their fees; <b>Sell now</b> '
            'is what both sides fetch at the bids (Kalshi\'s leg less its fee), and <b>Left</b> what holding on still earns '
            'over that.</p><div class="table-box"><table class="hunt"><thead><tr><th class="n">#</th><th class="mkt">Pair</th>'
            '<th>Kalshi leg</th><th>Polymarket leg</th><th>Cost</th><th>Pays at least</th><th>Locked</th><th>Sell now</th>'
            f'<th>Left</th><th class="rec">Rec</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def kalshi_html(kl, mine=(), npairs=0):
    """The hunt's Kalshi part (kalshi_now()): your own pairs (mine_html), cross-venue pairs, Kalshi picks, and book
    picks cheaper on Kalshi. Its rows carry no data-token, so the page's Refresh (Polymarket's books) leaves them as
    built; the pairs page (pairs_page(), npairs pairs, 0 when it wasn't built) has every pair at live prices. Without
    Kalshi data (kl None) it shows only your pairs, if any."""
    if not kl:
        np_ = len(by_pair(mine))
        return (f'<section id="hunt-kalshi" class="kalshi"><h3>Kalshi: {np_} pair{"s" if np_ != 1 else ""} '
                f'you hold</h3>{mine_html(mine)}</section>' if mine else '')
    held_t = {(e['ticker'], p['id']) for p, e in mine}
    sw = kl['swept']
    tone = lambda a: 'r3' if a >= 1 else 'r2' if a >= 0.5 else 'r1' if a >= MAIN_ANN else 'r0'
    def badge(x):
        if x['checked']:
            return '<span class="tag" title="The routine re-read the rules and the news and confirmed this fair value">Checked</span>'
        return ('<span class="tag" title="A research subagent\'s fair value, not yet checked by the routine: read the rules '
                'before acting on it">Reviewer only</span>')
    pair_rows = []
    for i, x in enumerate(kl['pairs'], 1):
        how = rel_how(x['rel'])
        rtag = ('<span class="tag" title="Not the scan\'s twin: another Polymarket market on the same subject">Related market</span>'
                if x.get('kind') == 'related' else '')
        pair_rows.append(f'''<tr>
  <td class="n">{i}</td>
  <td class="mkt"><a href="{esc(x['url'])}">{esc(x['name'])}</a> <span class="faint">on Kalshi</span><br>
    <a href="{esc(x['purl'])}">{esc(x['pq'])}</a> <span class="faint">on Polymarket</span>
    <div class="meta"><span class="tag">{esc(REL_TEXT[x['rel']])}</span>{rtag}{badge(x)}{'<span class="held">Held</span>' if (x['id'][2:], x['pid']) in held_t else ''}</div><p class="why">{esc(how)}</p></td>
  <td class="num" data-k="Kalshi leg"><b>{x['kside']} {px(x['kask'])}</b><div class="sub">{x['kcost']:.3f} with fee</div></td>
  <td class="num" data-k="Polymarket leg"><b>{x['pside']} {px(x['pask'])}</b><div class="sub">{x['pcost']:.3f} with fee</div></td>
  <td class="num" data-k="Cost"><b>{x['cost']:.3f}</b></td>
  <td class="num" data-k="Return"><b>{x['tot'] * 100:+.1f}%</b></td>
  <td class="num ret {tone(x['ann'])}" data-k="Per yr"><b>{pct(x['ann'])}</b></td>
</tr>''')
    pairs = (f'<div class="table-box"><table class="hunt"><thead><tr><th class="n">#</th><th class="mkt">Pair</th>'
             '<th title="Kalshi side and ask; under it the cost with Kalshi\'s taker fee">Kalshi leg</th>'
             '<th title="Polymarket side and ask (a NO costs 1 − the YES bid); under it the cost with its taker fee">Polymarket leg</th>'
             '<th title="Both legs with their fees; the pair pays at least $1">Cost</th>'
             '<th title="1 ÷ cost − 1">Return</th><th title="Return ÷ years to the later end">Per yr ▾</th></tr></thead>'
             f'<tbody>{"".join(pair_rows)}</tbody></table></div>' if pair_rows else
             f'<p class="note">No pair makes {PAIR_MIN * 100:.0f}% or more after both fees today.</p>')
    pick_rows = []
    for i, x in enumerate(kl['picks'][:KALSHI_SHOW], 1):
        twin = (f'<a class="tag" href="{esc(x["purl"])}" title="The same question on Polymarket">Polymarket twin</a>'
                if x['purl'] else '')
        if x['poly'] is not None:
            poly = (f'<b>{x["poly"]:.3f}</b><div class="sub {"down" if x["poly"] < x["cost"] - 0.005 else ""}">'
                    f'{"cheaper there" if x["poly"] < x["cost"] - 0.005 else "not cheaper"}</div>')
        else:
            poly = '<span class="faint">–</span>'
        pick_rows.append(f'''<tr>
  <td class="n">{i}</td>
  <td class="mkt"><a href="{esc(x['url'])}">{esc(x['name'])}</a><div class="meta"><span class="side {x['side'].lower()}">{x['side']}</span>{badge(x)}{twin}</div><p class="why">{esc(x['why'])}</p></td>
  <td class="num" data-k="Cost"><b>{x['cost']:.3f}</b><div class="sub">ask {px(x['ask'])} + fee</div></td>
  <td class="num" data-k="Fair"><b>{fv(x['fair'])}</b></td>
  <td class="num" data-k="Return"><b>{pct(x['tot'])}</b></td>
  <td class="num ret {tone(x['ann'])}" data-k="Per yr"><b>{pct(x['ann'])}</b></td>
  <td class="num" data-k="Polymarket">{poly}</td>
  <td class="num" data-k="Open int.">{x['oi']:,}</td>
</tr>''')
    more = len(kl['picks']) - len(pick_rows)
    picks = (f'<div class="table-box"><table class="hunt"><thead><tr><th class="n">#</th><th class="mkt">Kalshi market</th>'
             '<th title="Kalshi\'s ask for our side plus its taker fee, per contract">Cost</th><th>Fair</th>'
             '<th title="Fair ÷ cost − 1, held to resolution">Return</th><th title="Return ÷ years to resolution">Per yr ▾</th>'
             '<th title="The same side on Polymarket with its fee, where the twin has the same rules">Polymarket</th>'
             '<th title="Contracts open on Kalshi">Open int.</th></tr></thead>'
             f'<tbody>{"".join(pick_rows)}</tbody></table></div>'
             + (f'<p class="note">{more} more below these {len(pick_rows)}.</p>' if more > 0 else '') if pick_rows else
             f'<p class="note">No Kalshi market clears {MAIN_ANN * 100:.0f}% a year after the fee today.</p>')
    cheaper = ''
    if kl['cheaper']:
        cheaper = ('<h4>Same bet, cheaper on Kalshi</h4><ul class="plain">' + ''.join(
            f'<li><a href="{esc(x["purl"])}">{esc(x["pname"])}</a> <span class="faint">{x["side"]}'
            f'{", held" if x["held"] else ""}</span><div class="li-body">Polymarket {x["pcost"]:.3f} (ask {px(x["pask"])}), '
            f'<a href="{esc(x["url"])}">Kalshi</a> {x["kcost"]:.3f} (ask {px(x["kask"])}) with the fees: '
            f'{x["save"] * 100:.1f}¢ a share less, {pct(x["ann"])} a year there at the book\'s fair value'
            f'{"; Kalshi pays no 3.25% APR reward" if x["hold"] else ""}.</div></li>' for x in kl['cheaper']) + '</ul>')
    n = lambda k, word: f'{k} {word}{"s" if k != 1 else ""}'
    return (f'<section id="hunt-kalshi" class="kalshi"><h3>Kalshi: {n(len(kl["picks"]), "pick")}, '
            f'{n(len(kl["pairs"]), "cross-venue pair")}{f", {len(by_pair(mine))} held" if mine else ""}</h3>'
            '<p class="note">Kalshi is a US exchange regulated by the CFTC, with its own markets and order books. '
            'The routine buys nothing; your own pairs are read from your Kalshi account with a read-only key and listed '
            'first. Kalshi publishes no holders for a smart-money check. '
            f'Today\'s sweep kept {sw.get("candidates", 0):,} Kalshi markets (from {sw.get("events", 0):,} open events); '
            f'{sw.get("twins", 0)} have a Polymarket twin asking the same thing. The daily review prices them and compares '
            'each twin\'s rules. <b>Cost</b> includes Kalshi\'s taker fee (7% × price × (1 − price) a contract) and, on a '
            'pair\'s Polymarket leg, that market\'s own fee. A <b>pair</b> buys a side on each venue so that together they '
            'pay at least $1 whatever happens, as long as both rule texts resolve as read. <b>Reviewer only</b>: a research '
            'subagent\'s value the routine hasn\'t checked yet. '
            f'Prices at {esc(str(kl["at"]).replace("T", " "))}; Refresh doesn\'t update this part'
            + (f', but <a href="/pairs/">all {npairs} pairs found so far</a> have a page of their own with live prices '
               'for both legs.' if npairs else '.') + '</p>'
            f'{mine_html(mine) if mine else ""}<h4>Cross-venue pairs</h4>{pairs}<h4>Kalshi picks (at least {MAIN_ANN * 100:.0f}% a year after the fee)</h4>'
            f'{picks}{cheaper}</section>')


def render(st, main, extra, noask, held, kl=None, pheld=()):
    """The brief's Positions table and Mispricing hunt section (markup, styles and scripts, all scoped to #hunt-scope) and
    the hunt's part of the page's top menu (tabs and the Refresh button). refresh.py puts both on the page, filling in the
    Positions table's Value, 24h and "Why it moved" parts (pos_cell). kl is the Kalshi part (kalshi_now()) or None.
    held: the positions outside pairs; pheld: the pairs' Polymarket legs, which only the Kalshi part shows (as pairs)."""
    rows = main + extra
    n_hold = sum(1 for p, _ in rows if p.get('hold'))
    n_fast, n_slow = len(main), len(extra)  # by rate, for the summary stats
    # today's new picks open the main list whatever their rate, slower ones included; the rest follow by Per yr
    is_new = lambda p: p.get('added') == str(TODAY)
    fresh = [r for r in rows if is_new(r[0])]
    main = fresh + [r for r in main if not is_new(r[0])]
    extra = [r for r in extra if not is_new(r[0])]
    boxes = []
    if st['notes']:
        boxes.append('<div class="box warn" id="hunt-changes"><h3>What changed</h3><ul>' +
                     ''.join(f'<li>{esc(n)}</li>' for n in st['notes']) + '</ul></div>')
    boxes_html = f'<div class="boxes">{"".join(boxes)}</div>' if boxes else ''
    resolved_html = graves_html(st['resolved']) if st['resolved'] else ''
    # the hunt's tabs in the page's top menu, in page order, with their counts: the main parts of the section
    # (Slower and Dropped have none, at Mads's request on 17 Nov; the main list is "Picks" in its tab and heading). The
    # positions part opens the section, above the hunt, and is the brief's Positions tab (refresh.py's top_menu).
    tabs = [('Hunt', 'hunt', None)]
    if st['notes']:
        tabs.append(('What changed', 'hunt-changes', None))
    if st['resolved']:
        tabs.append(('Resolved', 'hunt-resolved', len(st['resolved'])))
    tabs.append(('Picks', 'hunt-main', len(main)))
    mine = [(p, p['pair']) for p, _ in pheld if p.get('pair')]
    if kl or mine:
        tabs.append(('Kalshi', 'hunt-kalshi', (len(kl['picks']) + len(kl['pairs']) if kl else 0) + len(by_pair(mine))))
    if st.get('twinpairs') and os.path.exists(os.path.join(PAIRS_SITE, 'index.html')):
        tabs.append(('All pairs ↗', '/pairs/', len(st['twinpairs'])))  # its own page (pairs_page), live prices on Refresh
    tabs.append(('Pair bot ↗', '/bot/', None))  # the paper pair bot's log (bot/www/, added by deploy.body())
    if noask:
        tabs.append(('No sellers', 'hunt-noask', len(noask)))
    button = (f'<button type="button" class="refresh" id="hunt-refresh" data-apr="{HOLD_APR}" data-sell-depth="{SELL_DEPTH}" data-min-days="{ANN_MIN_DAYS}" '
        f'data-main="{MAIN_ANN}" data-min-edge="{MIN_EDGE}" data-built="{NOW:%H:%M}" data-built-ts="{int(NOW.timestamp())}" '
        f'data-pair-ann="{PAIR_ANN}" data-pair-tol="{PAIR_TOL}" '
        f'data-wallet="{WALLET}" data-paired="{",".join(sorted(paired_tokens(st)))}" '
        f'title="Fetch the current order books, your positions and your P/L from Polymarket: redo the bids, asks, returns and '
        f'recommendations at those prices and redraw the Profit/Loss chart. Fair values and the ranking stay as built.">'
        f'<span aria-hidden="true">↻</span>'
        f'<span class="lbl">Refresh</span><span class="when"></span></button>')
    nav = dict(day=str(TODAY), tabs=tabs, button=button)
    dropped = ''
    if st['dropped']:
        dropped = ('<section id="hunt-dropped"><h3>Dropped today</h3><ul class="plain">' + ''.join(
            f'<li><a href="{esc(p["url"])}">{esc(p["name"])}</a> <span class="faint">{p["side"]} '
            f'{px(p.get("prev_ask"))} → {px(p.get("ask"))}</span><div class="li-body">{esc(p["reason"])}</div></li>'
            for p in st['dropped']) + '</ul></section>')
    noask_html = ''
    if noask:
        noask_html = ('<section id="hunt-noask"><h3>No sellers today</h3><p class="note">Still in the book, but nobody is offering our side, '
                      'so there is no return to show.</p><ul class="plain">' + ''.join(
                          f'<li {live_attrs(p)}><a href="{esc(p["url"])}">{esc(p["name"])}</a> <span class="faint">{p["side"]}, fair '
                          f'{p["fair"]:.2f}{(", bid " + px(p.get("bid"))) if p.get("bid") else ""}</span><span class="live"></span></li>'
                          for p in noask) + '</ul></section>')
    above = sum(1 for p, h in held if h and h['tot'] < 0 and not p.get('pair'))
    unvalued = sum(1 for p, _ in held if p.get('fair') is None and not p.get('pair'))
    held_html = ''
    if held:
        held_html = (f'<section id="hunt-positions"><h3>Your open positions: {len(held)}</h3><p class="note">Everything the '
                     'wallet holds, laid out as Polymarket\'s own positions list. <b>Avg → Now</b> is your average price and '
                     'Polymarket\'s price now (the midpoint); under them is my fair value for your side, green when it is '
                     'above the price and red when below. <b>Traded</b> is shares × average price, <b>To win</b> what the '
                     'shares pay if your side wins, <b>Value</b> the position at the price now with its P/L. <b>24H</b> is the '
                     'change over the last day net of your trades, with the price chart (dashed: the price 24 hours ago). '
                     f'<b>Rec</b>: <b>Edge reversed, sell</b> when the sell price is more than {MIN_EDGE * 100:.0f}% over fair '
                     f'(outside a fair value\'s own error); <b>Edge gone, reduce</b> when it is at fair up to {MIN_EDGE * 100:.0f}% over; '
                     f'<b>Expand</b> when it is below fair and buying more at the ask would make Picks ({MAIN_ANN * 100:.0f}% a year); '
                     '<b>Keep</b> when it is below fair, however thin the edge; Keep and Expand say first whether the edge '
                     'got bigger or smaller since the last run. The sell price is what your shares average when the bids from '
                     f'the best one down to {SELL_DEPTH * 100:.0f}¢ below it take them. <b>Click a position</b> for the '
                     'hunt\'s figures (bid, hold vs sell, per year, $ edge, smart money), my reasoning and, for a big mover, '
                     'why it moved. Sorted by Value, largest first; click Traded, To win, Value, 24H or Rec to sort by it, '
                     'and again to reverse. The chips above show only the Rec calls you pick; All shows every position. '
                     'Refresh redoes the prices, Value, P/L, Rec and the hold-vs-sell figures; 24H stays as built. '
                     f'{pairs_note(pheld)}'
                     f'{f" {unvalued} not valued yet." if unvalued else ""}</p>{held_table_html(held)}</section>')
    main_html = table_html(main, 'hunt-picks-table') if main else f'<p class="note">Nothing clears {MAIN_ANN * 100:.0f}% a year today.</p>'
    rest = len(main) - len(fresh)
    main_h2 = (f'Picks: today\'s {len(fresh)} new {"ones" if len(fresh) != 1 else "one"} first, then {rest} returning at least '
               f'{MAIN_ANN * 100:.0f}% a year' if fresh else
               f'Picks: {len(main)} returning at least {MAIN_ANN * 100:.0f}% a year')
    extra_html = (f'<section id="hunt-slower"><h3>Slower picks ({MIN_ANN * 100:.0f}–{MAIN_ANN * 100:.0f}% a year)</h3>{table_html(extra, "hunt-slower-table")}</section>'
                  if extra else '')
    new = [p for p, _ in rows if p.get('added') == str(TODAY)]
    jump = lambda text, n, href: f'<a href="{href}">{text}</a>' if n else text  # "new" goes to the first new row
    new_href = f'#m{esc(new[0]["id"])}' if new else ''
    changes = (f'<span class="v">{jump(len(new), len(new), new_href)} / {jump(len(st["dropped"]), len(st["dropped"]), "#hunt-dropped")}</span>'
               f'<span class="s">{jump("new", len(new), new_href)} / {jump("dropped", len(st["dropped"]), "#hunt-dropped")}</span>')
    swept = st.get('swept') or {}
    rv = st.get('review') or {}
    reviewed = (f"<br>{rv['markets']:,} of {rv['of']:,} candidate markets researched today"
                f"{f', {rv['checked']:,} checked in depth' if rv.get('checked') else ''}" if rv.get('day') == str(TODAY)
                else '')
    kal_swept = f", plus {kl['swept'].get('candidates', 0):,} Kalshi markets" if kl else ''
    return f'''<style>
/* The brief's Positions table and Mispricing hunt section. Every rule is nested under #hunt-scope, which holds both, so
   none reaches the rest of the brief. */
#hunt-scope {{
  --gold: #8F6200; --gold-bg: #FFF4D1; --gold-line: #E9C46A;
  /* the Polymarket-style lists' colours (Positions, Picks, Slower picks); the dark ones are at the end */
  --pm-bg: #FFFFFF; --pm-row: #F3F4F6; --pm-hover: #E9EBEF; --pm-ink: #0E1015; --pm-head: #3B3E45; --pm-muted: #5F646D;
  --pm-faint: #7A7E86; --pm-dim: #A3A6AD; --pm-up: #2F8A3A; --pm-down: #C93121; --pm-no-bg: #FCE6E2; --pm-no-ink: #B42E1F;
  --pm-yes-bg: #E1F3DE; --pm-yes-ink: #2B7A33; --pm-chip: #E4E6EA; --pm-line: #E4E6EA;
  display: grid; grid-template-columns: minmax(0, 1fr); gap: 32px; min-width: 0;
  #hunt {{ display: grid; grid-template-columns: minmax(0, 1fr); gap: 24px; min-width: 0; }}
  /* the brief's own table, list and cell rules reach in here: undo what the hunt doesn't set itself */
  table.hunt {{ min-width: 0; }}
  tbody tr:hover td {{ background: none; }}
  td.mkt {{ max-width: none; }}
  td.mkt a {{ display: inline; }}
  td.num {{ color: var(--ink); }}
  ul {{ list-style: disc; }}
  li {{ display: list-item; padding: 0; border: 0; gap: 0; }}
  .note {{ display: block; font-weight: 400; }}
  .li-body {{ max-width: none; }}
  .stat {{ border-bottom: 0; }}
  .stat .s {{ font-family: var(--body); }}

  .up {{ color: var(--up); }} .down {{ color: var(--down); }} .faint {{ color: var(--faint); }} .gold {{ color: var(--gold); }}
  .hunt-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: end; gap: 12px 32px; }}
  .hunt-head h2 {{ font-size: clamp(26px, 3.2vw, 34px); font-weight: 700; line-height: 1.05; letter-spacing: -.02em; margin: 0; }}
  .lede {{ margin: 8px 0 0; color: var(--muted); max-width: 72ch; font-size: 14px; }}
  .hunt-stamp {{ font-family: var(--mono); font-size: 12.5px; color: var(--muted); text-align: right; line-height: 1.6; }}
  .summary {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); border-top: 2px solid var(--ink); border-bottom: 1px solid var(--rule); }}
  .stat {{ padding: 14px 20px 16px 0; display: grid; gap: 2px; align-content: start; }}
  .stat + .stat {{ padding-left: 20px; border-left: 1px solid var(--rule); }}
  .stat .k {{ font-size: 12px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); font-weight: 600; }}
  .stat .v {{ font-family: var(--mono); font-size: 24px; font-weight: 500; }}
  .stat .s {{ font-size: 12.5px; color: var(--muted); }}
  section, tr, .box {{ scroll-margin-top: 64px; }}
  section > h3 {{ font-family: var(--display); font-size: 19px; font-weight: 600; letter-spacing: -.01em; margin: 0 0 10px; }}
  td.flash {{ animation: hunt-flash 2.5s ease-out; }}
  @media (prefers-reduced-motion: reduce) {{ td.flash {{ animation: none; }} }}
  .live {{ color: var(--muted); font-size: 13px; }}
  tr:target {{ background: color-mix(in srgb, var(--accent) 12%, transparent); }}
  .stat.goldk {{ background: var(--gold-bg); padding-left: 20px; }}
  .stat.goldk .v {{ color: var(--gold); }}
  .boxes {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 14px; }}
  .box {{ border-left: 3px solid var(--accent); background: var(--surface); border-radius: 0 8px 8px 0; padding: 12px 16px; font-size: 14px; }}
  .box.warn {{ border-color: var(--warn-ink); }}
  .box h3 {{ margin: 0 0 4px; font-size: 12px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); }}
  .box p {{ margin: 0; }}
  .box ul {{ margin: 0; padding-left: 18px; display: grid; gap: 4px; }}
  .box.warn ul {{ display: block; columns: 2 380px; column-gap: 40px; }}  /* the notes run two columns when the box is wide */
  .box.warn li {{ break-inside: avoid; margin-bottom: 6px; }}
  .table-box {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; overflow-x: auto; }}
  table.hunt {{ width: 100%; border-collapse: collapse; }}
  th {{ text-align: right; font-size: 11.5px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); font-weight: 600; padding: 12px 10px 8px; border-bottom: 1px solid var(--rule); white-space: nowrap; }}
  th.mkt {{ text-align: left; }}
  td {{ padding: 12px 10px; border-bottom: 1px solid var(--rule); vertical-align: top; }}
  tr:last-child td {{ border-bottom: 0; }}
  td.n, th.n {{ width: 36px; color: var(--faint); text-align: right; font-family: var(--mono); font-size: 12.5px; padding-right: 0; }}
  td.mkt {{ min-width: 260px; width: 42%; }}
  td.mkt a {{ font-weight: 600; line-height: 1.35; }}
  td.mkt a.deep {{ display: inline-block; font-weight: 500; line-height: 1.5; }}  /* deep.py's chip keeps its own look */
  .meta {{ display: flex; flex-wrap: wrap; gap: 4px 6px; margin-top: 5px; }}
  /* the Positions table, drawn as Polymarket's own positions list in its colours (sampled from its dark theme on
     3 Dec 2026; the light theme is ours), and since 4 Dec the Picks and Slower picks lists too ({PMT} is the three).
     Rows alternate in a filled pill (SORT_JS sets .alt on every other row shown); a click opens the details row under
     a row (tr.more): for a position the hunt's figures, my reasoning and refresh.py's "Why it moved", for a pick the
     fair value's change, the resolution date and my reasoning. The brief's own table rules reach in here, so these
     tables set their own. */
  .pm-box {{ background: var(--pm-bg); color: var(--pm-ink); border-radius: 14px; padding: 14px 12px 10px; overflow-x: auto;
             font-family: "Inter", var(--body); }}
  {PMT} {{ width: 100%; min-width: 0; border-collapse: separate; border-spacing: 0; table-layout: fixed; }}
  {PMT} th {{ text-transform: none; letter-spacing: 0; font: 500 14.5px/1.3 "Inter", var(--body); color: var(--pm-head);
                         text-align: left; padding: 2px 12px 12px; border: 0; white-space: nowrap; vertical-align: bottom; }}
  #hunt-held-table th.mkt {{ width: auto; }} #hunt-held-table th.pm-an {{ width: 138px; }}
  #hunt-held-table th.c-traded, #hunt-held-table th.c-towin {{ width: 112px; }} #hunt-held-table th.c-val {{ width: 150px; }}
  #hunt-held-table th.d24 {{ width: 146px; }} #hunt-held-table th.rec {{ width: 186px; }} #hunt-held-table th.pm-xc {{ width: 36px; }}
  {PMT} th button.sort {{ font: inherit; color: inherit; display: inline-flex; align-items: center; gap: 7px; padding: 0; }}
  {PMT} th button.sort::after {{ content: '↓'; width: 16px; height: 16px; border-radius: 50%; background: var(--pm-chip);
    font-size: 10px; line-height: 16px; text-align: center; color: var(--pm-head); visibility: hidden; }}
  {PMT} th[aria-sort="ascending"] button.sort::after {{ content: '↑'; }}
  {PMT} th[aria-sort="ascending"] button.sort, {PMT} th[aria-sort="descending"] button.sort {{ color: var(--pm-head); }}
  {PMT} th[aria-sort="none"] button.sort:hover::after {{ visibility: visible; opacity: .5; color: var(--pm-head); }}
  {PMT} th button.sort:hover {{ color: var(--pm-ink); }}
  .pm-i {{ display: inline-block; width: 13px; height: 13px; margin-left: 6px; border-radius: 50%; background: var(--pm-chip);
           color: var(--pm-muted); font: 700 9px/13px "Inter", var(--body); text-align: center; vertical-align: 1px; }}
  .vh {{ position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }}
  {PMT} td {{ padding: 14px 12px; border: 0; vertical-align: middle; text-align: left; font: 400 15px/1.35 "Inter", var(--body);
                         color: var(--pm-muted); background: none; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  {PMT} td::before {{ content: none; }}
  {PMT} tbody tr[data-token] {{ cursor: pointer; }}
  {PMT} tr.alt > td {{ background: var(--pm-row); }}
  {PMT} tbody tr[data-token]:hover > td, {PMT} tbody tr[data-token]:hover + tr.more > td,
  {PMT} tbody tr.open > td, {PMT} tbody tr.open + tr.more > td {{ background: var(--pm-hover); }}
  {PMT} tbody tr[data-token] > td:first-child {{ border-radius: 12px 0 0 12px; }}
  {PMT} tbody tr[data-token] > td:last-child {{ border-radius: 0 12px 12px 0; }}
  {PMT} tbody tr.open > td:first-child {{ border-bottom-left-radius: 0; }}
  {PMT} tbody tr.open > td:last-child {{ border-bottom-right-radius: 0; }}
  {PMT} tr.more > td {{ padding: 0 12px 16px; border-radius: 0 0 12px 12px; white-space: normal; cursor: auto; }}
  {PMT} tr[hidden] {{ display: none !important; }}
  {PMT} td.mkt {{ min-width: 0; width: auto; max-width: none; }}
  .pm-m {{ display: flex; align-items: center; gap: 13px; min-width: 0; }}
  .pm-m img, .pm-ph {{ flex: none; width: 48px; height: 48px; border-radius: 8px; object-fit: cover; background: var(--pm-chip); display: block; }}
  .pm-t {{ min-width: 0; }}
  {PMT} td.mkt .pm-t > a {{ display: block; color: var(--pm-ink); font-weight: 500; font-size: 15px; line-height: 1.35;
                                       overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-decoration: none; }}
  {PMT} td.mkt .pm-t > a:hover {{ text-decoration: underline; text-decoration-color: var(--pm-dim); text-underline-offset: 3px; }}
  .pm-sub {{ display: flex; align-items: center; gap: 7px; margin-top: 6px; font-size: 14px; color: var(--pm-faint); white-space: nowrap; }}
  .pmb {{ font-weight: 600; font-size: 14px; padding: 2px 7px; border-radius: 6px; }}
  .pmb .side {{ all: unset; }}
  .pmb.no {{ background: var(--pm-no-bg); color: var(--pm-no-ink); }} .pmb.yes {{ background: var(--pm-yes-bg); color: var(--pm-yes-ink); }}
  {PMT} td.pm-an b, {PMT} td.c-val b {{ color: var(--pm-ink); font-weight: 500; }}
  {PMT} td.pm-an .to {{ margin: 0 1px; }}
  .pm-fair {{ margin-top: 5px; font-size: 13.5px; font-weight: 500; cursor: help; }}
  .pm-fair .k, .pm-bid .k {{ color: var(--pm-faint); font-weight: 400; }}
  .pm-bid {{ margin-top: 2px; font-size: 13.5px; font-weight: 500; color: var(--pm-ink); cursor: help; }}
  {PMT} .up {{ color: var(--pm-up); }} {PMT} .down {{ color: var(--pm-down); }}
  {PMT} .flat {{ color: var(--pm-muted); }}
  {PMT} td.c-val b {{ display: block; font-size: 16px; }}
  {PMT} td.c-val .sub {{ font-size: 14px; margin-top: 3px; }}
  {PMT} td.d24 svg.spark {{ display: block; width: 112px; height: 30px; margin: 0 0 3px; }}
  {PMT} td.d24 .d24-l {{ font-size: 14px; }} {PMT} td.d24 .d24-l b {{ font-weight: 500; }}
  {PMT} td.d24 .d24-l .mv {{ margin-left: 6px; font-size: 13px; }}
  {PMT} td.d24 .d24-note {{ font-size: 12px; color: var(--accent); white-space: normal; margin-top: 2px; }}
  {PMT} td.d24 .pm-why {{ font-size: 12px; color: var(--accent); margin-top: 2px; }}
  {PMT} td.rec {{ white-space: normal; }}
  {PMT} td.rec b {{ font-size: 12.5px; padding: 3px 10px; white-space: nowrap; }}
  {PMT} td.rec .sub {{ font-size: 12.5px; color: var(--pm-faint); margin-top: 4px; }}
  {PMT} td.pm-xc {{ padding-left: 0; text-align: right; }}
  .pm-x {{ width: 26px; height: 26px; border: 0; border-radius: 50%; background: none; color: var(--pm-faint); cursor: pointer; padding: 0; }}
  .pm-x::before {{ content: '▾'; font-size: 14px; display: inline-block; transition: transform .15s; }}
  .pm-x[aria-expanded="true"]::before {{ transform: rotate(180deg); }}
  .pm-x:hover {{ color: var(--pm-ink); background: var(--pm-chip); }}
  .pm-x:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 1px; }}
  @media (prefers-reduced-motion: reduce) {{ .pm-x::before {{ transition: none; }} }}
  .pm-more {{ display: grid; gap: 10px; padding-left: 61px; color: var(--pm-muted); font-size: 14px; }}
  .pm-more .meta {{ margin: 0; }} .pm-more .meta:empty {{ display: none; }}
  .pm-figs {{ display: flex; flex-wrap: wrap; gap: 10px 30px; margin: 0; }}
  .pm-figs > div {{ min-width: 84px; }}
  .pm-figs dt {{ font-size: 12px; color: var(--pm-faint); }}
  .pm-figs dd {{ margin: 2px 0 0; font: 13px/1.4 var(--mono); color: var(--pm-ink); font-variant-numeric: tabular-nums; }}
  .pm-figs dd .sub {{ font-size: 12px; }}
  .pm-figs dd.flash {{ animation: hunt-flash 2.5s ease-out; }}
  .pm-more .why {{ margin: 0; max-width: 120ch; color: var(--pm-muted); }}
  .pm-more .why-box {{ max-width: 120ch; margin: 0; }}
  {PMT} tfoot td {{ border-top: 1px solid var(--pm-line); background: none; color: var(--pm-ink); font-weight: 600; padding-top: 14px; }}
  {PMT} tfoot td b {{ font-weight: 600; }}
  {PMT} tfoot .sub {{ font-weight: 400; color: var(--pm-faint); white-space: normal; }}
  @media (max-width: 900px) {{
    {PMT} .c-traded, {PMT} .c-towin {{ display: none; }}
  }}
  @media (max-width: 640px) {{  /* phones: a card per position, the name on top, then Avg → Now and Value, then 24H and Rec */
    .pm-box {{ padding: 6px; }}
    {PMT} thead {{ display: none; }}
    {PMT}, {PMT} tbody, {PMT} tfoot {{ display: block; }}
    {PMT} tr[data-token], {PMT} tfoot tr {{ display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 28px;
      align-items: center; gap: 10px 12px; padding: 12px 10px; border-radius: 12px; }}
    {PMT} tr.open {{ border-radius: 12px 12px 0 0; }}
    {PMT} tr[data-token] > td, {PMT} tfoot td {{ padding: 0; background: none !important; border-radius: 0 !important; border: 0; }}
    {PMT} tr.alt, {PMT} tr.more.alt {{ background: var(--pm-row); }}
    {PMT} tbody tr[data-token]:hover, {PMT} tbody tr.open, {PMT} tbody tr.open + tr.more {{ background: var(--pm-hover); }}
    {PMT} td.mkt {{ grid-column: 1 / -1; }}
    #hunt-held-table td.pm-an {{ grid-area: 2 / 1; }} #hunt-held-table td.c-val {{ grid-area: 2 / 2; }} #hunt-held-table td.pm-xc {{ grid-area: 2 / 3; }}
    #hunt-held-table td.d24 {{ grid-area: 3 / 1; }} #hunt-held-table td.rec {{ grid-area: 3 / 2 / auto / -1; }}
    {PMT} tr.more {{ display: block; border-radius: 0 0 12px 12px; }}
    {PMT} tr.more > td {{ display: block; padding: 0 10px 14px; background: none !important; }}
    {PMT} tfoot tr {{ grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); border-top: 1px solid var(--pm-line); border-radius: 0; }}
    {PMT} tfoot td.pm-an, {PMT} tfoot td.pm-xc, {PMT} tfoot td.c-traded,
    {PMT} tfoot td.c-towin {{ display: none; }}
    {PMT} tfoot td.mkt {{ grid-column: 1 / -1; }}
    {PMT} tfoot td.d24 {{ grid-column: 1; }} {PMT} tfoot td.c-val {{ grid-column: 2; grid-row: 2; }}
    {PMT} tfoot td.rec {{ grid-column: 1 / -1; }}
    .pm-m img, .pm-ph {{ width: 40px; height: 40px; }} .pm-more {{ padding-left: 0; }}
  }}
  /* the Picks lists' own columns */
  {PKT} th.mkt {{ width: auto; }} {PKT} th.pm-an {{ width: 118px; }} {PKT} th.ret {{ width: 132px; }} {PKT} th.c-es {{ width: 112px; }}
  {PKT} th.c-smart {{ width: 132px; }} {PKT} th.c-depth {{ width: 96px; }} {PKT} th.rec {{ width: 170px; }} {PKT} th.pm-xc {{ width: 36px; }}
  {PKT} .pm-sub {{ flex-wrap: wrap; row-gap: 5px; white-space: normal; }}
  {PKT} .pm-sub .apr, {PKT} .pm-sub .tag, {PKT} .pm-sub .new, {PKT} .pm-sub .held {{ font: 500 12.5px/1.45 "Inter", var(--body); padding: 2px 7px; border-radius: 6px; }}
  {PKT} .pm-sub .tag {{ color: var(--pm-head); background: var(--pm-chip); border-color: transparent; }}
  {PKT} td.pm-an b {{ font-size: 16px; }}
  .pm-was {{ margin-left: 3px; font-size: 12.5px; }}
  .pm-q {{ margin-top: 2px; font-size: 13px; color: var(--pm-faint); }}
  {PKT} td.num b {{ color: var(--pm-ink); font-weight: 500; font-size: 15.5px; }}
  {PKT} td.num b.up {{ color: var(--pm-up); }} {PKT} td.num b.down {{ color: var(--pm-down); }}
  {PKT} td.ret b {{ font-size: 16px; font-weight: 600; }}
  {PKT} td.r3 b {{ color: var(--pm-up); }} {PKT} td.r2 b {{ color: color-mix(in srgb, var(--pm-up) 70%, var(--pm-ink)); }} {PKT} td.r0 b {{ color: var(--pm-muted); }}
  {PKT} td .sub {{ font-size: 13px; color: var(--pm-faint); margin-top: 3px; white-space: normal; }} {PKT} td .sub.gold {{ color: var(--gold); }}
  {PKT} td.c-smart {{ white-space: normal; }}
  @media (max-width: 900px) {{
    {PKT} .c-smart, {PKT} .c-depth {{ display: none; }}
  }}
  @media (max-width: 640px) {{  /* phones: the name on top, then Ask and Per yr, then Edge/σ and Rec */
    {PKT} td.pm-an {{ grid-area: 2 / 1; }} {PKT} td.ret {{ grid-area: 2 / 2; }} {PKT} td.pm-xc {{ grid-area: 2 / 3; }}
    {PKT} td.c-es {{ grid-area: 3 / 1; }} {PKT} td.rec {{ grid-area: 3 / 2 / auto / -1; }}
    {PKT} td.num::before {{ content: attr(data-k); display: block; font: 400 12px/1.3 "Inter", var(--body); letter-spacing: 0;
                            text-transform: none; color: var(--pm-faint); margin-bottom: 1px; }}  /* none: σ would turn Σ */
  }}
  .side, .apr, .tag, .new, .held {{ font-size: 11px; font-weight: 600; padding: 1px 6px; border-radius: 4px; line-height: 1.5; }}
  .side {{ font-family: var(--mono); border: 1px solid var(--rule); background: var(--surface-2); }}
  .side.no {{ color: var(--down); }} .side.yes {{ color: var(--up); }}
  .apr {{ color: var(--gold); background: var(--gold-bg); border: 1px solid var(--gold-line); }}
  .tag {{ color: var(--muted); border: 1px solid var(--rule); }}
  .new {{ color: var(--accent); border: 1px solid color-mix(in srgb, var(--accent) 40%, transparent); }}
  .held {{ color: var(--surface); background: var(--ink); }}
  b.flat {{ color: var(--muted); }}
  td.rec, th.rec {{ text-align: left; white-space: nowrap; }}
  /* the positions' sortable heads (SORT_JS): the arrow shows the column and direction in use */
  th button.sort {{ font: inherit; letter-spacing: inherit; text-transform: inherit; color: inherit; background: none; border: 0;
                    padding: 0; margin: 0; cursor: pointer; white-space: nowrap; }}
  th button.sort:hover, th button.sort:focus-visible {{ color: var(--ink); }}
  th button.sort::after {{ content: '▾'; display: inline-block; width: 1em; text-align: center; visibility: hidden; }}
  th[aria-sort="none"] button.sort:hover::after {{ visibility: visible; color: var(--faint); }}
  th[aria-sort="ascending"] button.sort, th[aria-sort="descending"] button.sort {{ color: var(--ink); }}
  th[aria-sort="ascending"] button.sort::after {{ content: '▴'; visibility: visible; }}
  th[aria-sort="descending"] button.sort::after {{ visibility: visible; }}
  /* the positions' Rec filter (SORT_JS): toggle chips in the Rec column's colours, none pressed shows every row */
  .rec-filter {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; margin: 0 0 12px; }}
  .rec-filter .k {{ font-size: 11.5px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); font-weight: 600; margin-right: 4px; }}
  .rec-filter button {{ font: inherit; font-size: 12.5px; font-weight: 600; line-height: 1.5; padding: 3px 11px; border-radius: 999px;
                        cursor: pointer; color: var(--ink); background: none; border: 1px solid var(--rule); }}
  .rec-filter button.up {{ color: var(--up); }} .rec-filter button.down {{ color: var(--down); }}
  .rec-filter button.warn {{ color: var(--warn-ink); }} .rec-filter button.flat {{ color: var(--muted); }}
  .rec-filter button .c {{ font-family: var(--mono); font-weight: 500; color: var(--faint); margin-left: 3px; }}
  .rec-filter button:hover {{ border-color: currentColor; }}
  .rec-filter button:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
  .rec-filter button:disabled {{ opacity: .4; cursor: default; border-color: var(--rule); }}
  .rec-filter button[aria-pressed="true"] {{ background: var(--surface-2); border-color: currentColor; }}
  .rec-filter button.up[aria-pressed="true"] {{ background: color-mix(in srgb, var(--up) 13%, transparent); }}
  .rec-filter button.down[aria-pressed="true"] {{ background: color-mix(in srgb, var(--down) 13%, transparent); }}
  .rec-filter button.warn[aria-pressed="true"] {{ background: var(--warn-bg); }}
  .rec-filter button[aria-pressed="true"] .c {{ color: inherit; }}
  table.hunt tr[hidden] {{ display: none !important; }}
  table.hunt tr.end td {{ border-bottom: 0; }}  /* the last row the filter shows */
  td.rec b {{ display: inline-block; font-size: 12.5px; font-weight: 600; padding: 1px 8px; border-radius: 999px; line-height: 1.5;
              color: var(--ink); background: var(--surface-2); }}
  td.rec b.up {{ color: var(--up); background: color-mix(in srgb, var(--up) 13%, transparent); }}
  td.rec b.down {{ color: var(--down); background: color-mix(in srgb, var(--down) 13%, transparent); }}
  td.rec b.warn {{ color: var(--warn-ink); background: var(--warn-bg); }}
  td.rec b.flat {{ color: var(--muted); background: none; padding-left: 0; }}
  .why {{ margin: 6px 0 0; font-size: 13px; color: var(--muted); max-width: 80ch; }}
  td.num {{ text-align: right; font-family: var(--mono); font-size: 14px; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  td.num b {{ font-weight: 500; }}
  td.ret b {{ font-weight: 600; }}
  td.r3 b {{ color: var(--up); }} td.r2 b {{ color: color-mix(in srgb, var(--up) 75%, var(--ink)); }} td.r0 b {{ color: var(--muted); }}
  .sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; font-family: inherit; white-space: inherit; font-variant-numeric: inherit; }}
  .sub.up {{ color: var(--up); }} .sub.down {{ color: var(--down); }} .sub.gold {{ color: var(--gold); }}
  .note {{ color: var(--muted); font-size: 13.5px; margin: 0 0 8px; max-width: 90ch; }}
  .kalshi h4 {{ font-family: var(--display); font-size: 15px; font-weight: 600; margin: 18px 0 8px; }}
  .kalshi a.tag {{ font-weight: 600; }}
  ul.plain {{ list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }}
  ul.plain li {{ padding-top: 10px; border-top: 1px solid var(--rule); }}
  ul.plain a {{ font-weight: 600; }}
  .li-body {{ color: var(--muted); font-size: 13.5px; }}
  /* Resolved since the last run: one card per bet, from entering the book to resolution */
  .graves {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); gap: 14px; align-items: start; }}
  .grave {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; padding: 14px 16px; display: grid;
            gap: 12px; min-width: 0; scroll-margin-top: 64px; }}
  .g-head {{ display: flex; justify-content: space-between; align-items: start; gap: 12px; }}
  .g-head a {{ font-weight: 600; line-height: 1.35; }}
  .res {{ font-size: 11px; font-weight: 600; padding: 1px 6px; border-radius: 4px; line-height: 1.5; }}
  .res.up {{ background: color-mix(in srgb, var(--up) 13%, transparent); }}
  .res.down {{ background: color-mix(in srgb, var(--down) 13%, transparent); }}
  .g-pl {{ text-align: right; font-family: var(--mono); white-space: nowrap; }}
  .g-pl b {{ display: block; font-size: 20px; font-weight: 500; line-height: 1.2; }}
  .g-pl span {{ font-size: 12px; color: var(--muted); }}
  .g-pl.up b {{ color: var(--up); }} .g-pl.down b {{ color: var(--down); }}
  .g-nums {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin: 0; padding: 8px 0;
             border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule); }}
  .g-nums div {{ display: grid; gap: 1px; min-width: 0; }}
  .g-nums dt {{ font-size: 11px; letter-spacing: .06em; text-transform: uppercase; color: var(--faint); font-weight: 600; }}
  .g-nums dd {{ margin: 0; font-family: var(--mono); font-size: 13.5px; white-space: nowrap; }}
  .spark {{ position: relative; height: 84px; margin: 6px 0 16px; touch-action: pan-y; }}
  .spark svg {{ position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }}
  .spark .pl {{ fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }}
  .spark .fl {{ fill: none; stroke: var(--muted); stroke-width: 1.5; stroke-dasharray: 4 3; }}
  .spark .dot, .spark .cd {{ position: absolute; width: 9px; height: 9px; margin: -4.5px 0 0 -4.5px; border-radius: 50%;
                             background: var(--ink); box-shadow: 0 0 0 2px var(--surface); pointer-events: none; }}
  .spark .dot.sell {{ background: var(--surface); border: 2px solid var(--ink); }}
  .spark .yl {{ position: absolute; left: 0; font: 11px/1 var(--mono); color: var(--faint);
                background: var(--surface); padding: 1px 4px 1px 0; pointer-events: none; }}
  .spark .yl.lo {{ transform: translateY(-100%); }}
  .spark .xl {{ position: absolute; top: calc(100% + 5px); font: 11px/1 var(--mono); color: var(--faint); }}
  .spark .cx {{ position: absolute; top: 0; bottom: 0; width: 1px; background: var(--faint); display: none; pointer-events: none; }}
  .spark .cd {{ background: var(--accent); display: none; }}
  .spark .tip {{ position: absolute; top: -8px; transform: translate(-50%, -100%); display: none; pointer-events: none; z-index: 1;
                 font: 12px/1.4 var(--mono); white-space: nowrap; padding: 3px 8px; border-radius: 6px;
                 background: var(--surface-2); border: 1px solid var(--rule); color: var(--ink); }}
  .spark.on .cx, .spark.on .cd, .spark.on .tip {{ display: block; }}
  .key {{ margin: -4px 0 0; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 6px; font-size: 12px; color: var(--muted); }}
  .key span {{ display: inline-block; margin-left: 8px; }}
  .key span:first-child {{ margin-left: 0; }}
  .key .k-pl {{ width: 16px; height: 2px; background: var(--accent); }}
  .key .k-fl {{ width: 16px; border-top: 1.5px dashed var(--muted); }}
  .key .k-buy, .key .k-sell {{ width: 9px; height: 9px; border-radius: 50%; background: var(--ink); }}
  .key .k-sell {{ background: none; border: 2px solid var(--ink); }}
  ol.life {{ list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; font-size: 13.5px; }}
  ol.life li {{ display: grid; grid-template-columns: 92px minmax(0, 1fr); gap: 10px; }}
  ol.life time {{ font-family: var(--mono); font-size: 12px; color: var(--muted); padding-top: 2px; white-space: nowrap; }}
  ol.life .why {{ margin: 3px 0 0; font-size: 12.5px; color: var(--muted); }}
  footer {{ color: var(--muted); font-size: 12.5px; max-width: 110ch; display: grid; gap: 6px; }}
  footer p {{ margin: 0; }}
  @media (max-width: 720px) {{
    .hunt-stamp {{ text-align: left; }}
    .summary {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .stat, .stat + .stat {{ padding: 12px 12px 12px 0; border-left: 0; border-bottom: 1px solid var(--rule); }}
    .stat.goldk {{ padding-left: 12px; }}
    .boxes {{ grid-template-columns: 1fr; }}
    .g-nums {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    ol.life li {{ grid-template-columns: 1fr; gap: 0; }}
  }}
  @media (max-width: 1040px) {{
    table.hunt thead {{ display: none; }}
    table.hunt, table.hunt tbody {{ display: block; }}
    table.hunt tr {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(88px, 1fr)); gap: 8px 12px; padding: 14px 14px 16px; border-bottom: 1px solid var(--rule); }}
    table.hunt tr:last-child, table.hunt tr.end {{ border-bottom: 0; }}
    table.hunt td {{ padding: 0; border: 0; }}
    td.n {{ display: none; }}
    td.mkt {{ grid-column: 1 / -1; min-width: 0; width: auto; }}
    td.rec {{ grid-column: span 2; }}  /* room for "Smaller edge, expand" */
    td.num {{ text-align: left; white-space: normal; }}
    td.num::before, td.rec::before {{ content: attr(data-k); display: block; font-family: var(--body); font-size: 11px; letter-spacing: .06em; text-transform: uppercase; color: var(--faint); font-weight: 600; }}
    td.d24 {{ grid-column: span 2; }}  /* room for the chart */
    td.d24 svg.spark {{ margin-left: 0; }}
    table.hunt tfoot {{ display: block; }}
    table.hunt tr.more {{ display: block; padding: 0 14px 16px; }}
    table.hunt tr:has(+ tr.more) {{ border-bottom: 0; }}
    tfoot td:empty {{ display: none; }}
  }}
  @media print {{
    td {{ padding: 5px 6px; }} th {{ padding: 6px; }}
    td.mkt {{ min-width: 0; }}
    tr {{ break-inside: avoid; }}
    .table-box {{ border: 0; }}
  }}
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) #hunt-scope {{ --gold: #F2C14E; --gold-bg: #33290C; --gold-line: #7A5D16; }}
  :root:not([data-theme="light"]) #hunt-scope {{ --pm-bg: #0C0E13; --pm-row: #14171D; --pm-hover: #1A1E25; --pm-ink: #FFFFFF; --pm-head: #D3D4D8; --pm-muted: #9A9EA6; --pm-faint: #7E8189; --pm-dim: #63646A; --pm-up: #44913E; --pm-down: #C93121; --pm-no-bg: #400803; --pm-no-ink: #EB806C; --pm-yes-bg: #1A3F11; --pm-yes-ink: #83E189; --pm-chip: #2A2D33; --pm-line: #22262E; }}
}}
:root[data-theme="dark"] #hunt-scope {{ --gold: #F2C14E; --gold-bg: #33290C; --gold-line: #7A5D16; }}
:root[data-theme="dark"] #hunt-scope {{ --pm-bg: #0C0E13; --pm-row: #14171D; --pm-hover: #1A1E25; --pm-ink: #FFFFFF; --pm-head: #D3D4D8; --pm-muted: #9A9EA6; --pm-faint: #7E8189; --pm-dim: #63646A; --pm-up: #44913E; --pm-down: #C93121; --pm-no-bg: #400803; --pm-no-ink: #EB806C; --pm-yes-bg: #1A3F11; --pm-yes-ink: #83E189; --pm-chip: #2A2D33; --pm-line: #22262E; }}
/* The recent moves after a Refresh: a card under the Profit/Loss one. It ships in this section, hidden, and
   REFRESH_JS moves it up there, so its rules stand outside #hunt-scope. */
#hunt-moves {{
  display: grid; gap: 6px; min-width: 0; padding: 18px 20px 12px; background: var(--surface); border: 1px solid var(--rule);
  border-radius: 10px; scroll-margin-top: 64px;
  &[hidden] {{ display: none; }}
  .moves-head {{ display: flex; justify-content: space-between; align-items: start; gap: 16px; }}
  .moves-head h2 {{ margin: 0; }}
  .moves-head p {{ margin: 2px 0 0; font-size: 13px; color: var(--muted); }}
  .moves-close {{ flex: none; width: 32px; height: 32px; font-size: 20px; line-height: 1; color: var(--muted); background: none; cursor: pointer;
                  border: 1px solid var(--rule); border-radius: 999px; }}
  .moves-close:hover {{ color: var(--ink); }}
  .moves-close:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
  .moves-list {{ list-style: none; margin: 0; padding: 0; display: grid; gap: 0 28px;
                 grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); }}
  /* the change column fits "won 100¢" */
  .moves-list li {{ display: grid; grid-template-columns: minmax(0, 1fr) auto 72px; gap: 4px 16px; align-items: baseline; padding: 11px 0;
                    border-top: 1px solid var(--rule); }}
  .moves-list a {{ font-weight: 600; line-height: 1.35; }}
  .moves-list .sub {{ grid-column: 1; grid-row: 2 / span 2; font-size: 12px; color: var(--muted); margin-top: 2px; font-family: inherit; white-space: normal; }}
  /* the mini chart (REFRESH_JS draws it once the price history arrives) under the change, the fair value under it */
  .moves-list .mchart {{ grid-column: 2 / -1; grid-row: 2; justify-self: end; align-self: start; width: 112px; height: 30px; margin-top: 4px; }}
  /* the book now and my fair value, under the chart; the quote the change tracks is in ink */
  .moves-list .prices {{ grid-column: 2 / -1; grid-row: 3; text-align: right; font-family: var(--mono); font-size: 12px; color: var(--muted); white-space: nowrap; }}
  .moves-list .prices b {{ font-weight: 400; color: var(--ink); }}
  .moves-list .chg, .moves-list .d {{ font-family: var(--mono); font-size: 14px; white-space: nowrap; text-align: right; font-variant-numeric: tabular-nums; }}
  .moves-list .chg {{ color: var(--muted); }}
  .moves-list .d {{ font-weight: 600; }}
  .moves-empty {{ margin: 0; padding: 12px 0; color: var(--muted); border-top: 1px solid var(--rule); }}
  .moves-foot {{ margin: 0; padding: 10px 0 2px; font-size: 12.5px; color: var(--muted); border-top: 1px solid var(--rule); }}
  .moves-foot:empty {{ display: none; }}
  @media (max-width: 720px) {{
    padding: 16px 14px 10px;
    /* the name takes its own line, the numbers sit under it */
    .moves-list li {{ grid-template-columns: minmax(0, 1fr) auto auto; gap: 3px 12px; }}
    .moves-list a {{ grid-column: 1 / -1; }}
    .moves-list .sub {{ grid-row: 2 / span 2; }}
    .moves-list .chg {{ grid-column: 2; grid-row: 2; }}
    .moves-list .d {{ grid-column: 3; grid-row: 2; }}
    .moves-list .mchart {{ grid-row: 3; }}
    .moves-list .prices {{ grid-column: 1 / -1; grid-row: 4; }}  /* too wide beside the text: its own line */
  }}
  @media print {{ display: none; }}
}}
@keyframes hunt-spin {{ to {{ transform: rotate(360deg); }} }}
@keyframes hunt-flash {{ from {{ background: color-mix(in srgb, var(--accent) 22%, transparent); }} to {{ background: transparent; }} }}
</style>
<div id="hunt-scope">
{held_html}
<section id="hunt" aria-labelledby="hunt-title">
  <div class="hunt-head">
    <div>
      <h2 id="hunt-title">Mispricing hunt</h2>
      <p class="lede">Markets where my fair value beats the best ask, mostly "nothing ever happens" NO bets on politics and
      geopolitics, ranked by annualized return: a small edge that pays out in weeks beats a big one that takes years.
      Return is fair ÷ ask − 1 held to resolution, plus the holding reward where it applies. Not financial advice.</p>
    </div>
    <div class="hunt-stamp"><span id="hunt-asks-at">Prices at {NOW:%-d %b %Y, %H:%M}</span><br>{swept.get('events', 0):,} events swept{kal_swept}{reviewed}<br>{len(st['picks'])} picks in the book</div>
  </div>
  <div class="summary" role="group" aria-label="Hunt summary">
    <div class="stat"><span class="k">≥ {MAIN_ANN * 100:.0f}% a year</span><span class="v"><a href="#hunt-main">{n_fast}</a></span><span class="s"><a href="#hunt-main">picks</a></span></div>
    <div class="stat"><span class="k">Slower picks</span><span class="v">{jump(n_slow, n_slow, "#hunt-slower" if extra else "#hunt-main")}</span><span class="s">{MIN_ANN * 100:.0f}–{MAIN_ANN * 100:.0f}% a year</span></div>
    <div class="stat goldk"><span class="k">Earn 3.25% APR</span><span class="v">{n_hold}</span><span class="s">gold badge</span></div>
    <div class="stat"><span class="k">Your positions</span><span class="v"><a href="#hunt-positions">{len(held)}</a></span><span class="s">{above} with the bid above fair</span></div>
    <div class="stat"><span class="k">Changes today</span>{changes}</div>
  </div>
  {boxes_html}
  {resolved_html}
  <section id="hunt-main"><h3>{main_h2}</h3>{main_html}</section>
  {extra_html}
  {kalshi_html(kl, mine, len(st.get('twinpairs') or {}) if os.path.exists(os.path.join(PAIRS_SITE, 'index.html')) else 0)}
  {noask_html}
  {dropped}
  <footer>
    <p><b>Ask</b> is the best offer for our side now, with the best bid (what selling would fetch) under it; "was" shows
    the last run's ask (green = cheaper today). <b>Rec</b> on a pick you don't hold says whether its edge (Return)
    is bigger or smaller than at the last run, or "Edge gone" once the ask reaches fair; on a pick you hold it is the
    positions' call ("Edge reversed, sell", "Edge gone, reduce", Expand, Keep), with Expand and Keep led by whether the
    position's edge grew or shrank ("Smaller edge, keep").
    <b>Refresh</b> in the top menu refetches every order book from Polymarket, and the wallet's positions, and redoes Bid, Ask, Rec,
    Return, Per yr, Depth and the positions' figures at those prices: a pick bought since the build gets the "$x @ y" badge and
    the positions' call, one sold loses them. It redraws the Profit/Loss chart at the top too. "Was" and Rec then compare with the prices when the page was built. It does no
    research: fair values and the order stay as built. <b>Fair</b> is my
    probability that our side pays out. <b>Per yr</b> is the return as a yearly rate, return ÷ years to resolution: what
    a dollar would make in 12 months if bets like this one kept paying the same (simple, not compounded). The lists are
    ranked by it, except that today's new picks open Picks whatever their rate, slower ones included. Picks ending within {ANN_MIN_DAYS} days count as {ANN_MIN_DAYS} days, so the last days before resolution
    don't blow the rate up. A pick leaves the book below {MIN_ANN * 100:.0f}% a year or below
    +{MIN_EDGE * 100:.0f}% to resolution, which is inside a fair value's own error.
    <b>Depth</b> is the dollars on offer at or within 2¢ of the ask.</p>
    <p><b>Smart $</b> is the share of dollars held by wallets with at least $50k all-time profit (Polymarket leaderboard) among
    the top 20 holders of each side that sits on our side; green ≥ 60%, red ≤ 40%, "–" under $300 of such money. Two
    liquidity-reward makers and the neg-risk adapter are excluded; other makers and basket hedgers are not, so read it as a hint.</p>
    <p>Holding-reward eligibility is Gamma's <i>holdingRewardsEnabled</i> flag, read today. Prices from Polymarket's CLOB.
    Rebuilt every morning by the morning brief routine.</p>
  </footer>
  <section class="moves" id="hunt-moves" aria-labelledby="moves-title" aria-live="polite" hidden>
    <div class="moves-head"><div><h2 id="moves-title">Recent moves</h2><p id="moves-since"></p></div>
      <button type="button" class="moves-close" id="moves-close" aria-label="Hide until the next refresh" title="Hide until the next refresh">×</button></div>
    <ol class="moves-list" id="moves-list"></ol>
    <p class="moves-foot" id="moves-foot"></p>
  </section>
</section>
</div>
<script>
{REFRESH_JS}
</script>
<script>
{SORT_JS}
</script>
<script>
{GRAVE_JS}
</script>
''', nav


# /hunt/ was a page of its own until 12 Nov 2026. Links to it (bookmarks, old summaries) now land on the brief's
# hunt section, the old #positions, #main, ... anchors on their hunt-prefixed parts there.
REDIRECT = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="robots" content="noindex">
<title>Mispricing hunt</title>
<meta http-equiv="refresh" content="0; url=/#hunt">
<script>
const h = location.hash.slice(1), parts = ['changes', 'resolved', 'positions', 'main', 'slower', 'kalshi', 'noask', 'dropped'];
location.replace('/#' + (parts.includes(h) ? 'hunt-' + h : /^m\d+$/.test(h) ? h : 'hunt'));
</script></head>
<body><p>The mispricing hunt is now part of the <a href="/#hunt">morning brief</a>.</p></body></html>
'''


# The page's Refresh button (the hunt's, in the top menu): live order books from Polymarket's CLOB (it allows any origin), the same math as econ(),
# hold_econ() and advice(), written into the rows in place. Nothing is researched and nothing is saved.
# /positions/ (positions_page()): the positions as Polymarket's own Positions list draws them, in its dark colours (taken
# from a screenshot of it, 3 Dec), drawn by its script from the data block (__DATA__) at the build's positions, then
# at live ones: it fetches them again on opening and on each click of Refresh. Under each Avg → Now sits the book's
# fair value for the side held (green above the price, red below), with its reasoning on hover. No Sell or share
# buttons.
POSITIONS_HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<meta name="color-scheme" content="dark">
<title>Positions · Morning brief</title>
<link rel="icon" type="image/svg+xml" href="__ICON__">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
<style>
:root { --bg:#0C0E13; --row:#14171D; --hover:#1A1E25; --ink:#FFFFFF; --head:#D3D4D8; --muted:#9A9EA6; --faint:#7E8189;
  --dim:#63646A; --line:#22262E; --up:#44913E; --down:#C93121; --no-bg:#400803; --no-ink:#EB806C; --yes-bg:#1A3F11;
  --yes-ink:#83E189; --accent:#4A6CF7;
  --font:"Inter",system-ui,-apple-system,"Segoe UI",sans-serif; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font-family: var(--font); font-size: 15px; line-height: 1.4;
  -webkit-font-smoothing: antialiased; }
.wrap { max-width: 1060px; margin: 0 auto; padding: 26px 20px 64px; }
a { color: inherit; text-decoration: none; }
.back { color: var(--muted); font-size: 14px; font-weight: 500; } .back:hover { color: var(--ink); }
h1 { font-size: 26px; font-weight: 600; letter-spacing: -.01em; margin: 14px 0 4px; }
.bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; margin: 0 0 18px; font-size: 14px; color: var(--muted); }
.bar b { color: var(--ink); font-weight: 600; }
#pos-refresh { display: inline-flex; align-items: center; gap: 7px; font: 600 14px var(--font); color: var(--ink);
  background: var(--row); border: 1px solid var(--line); border-radius: 8px; padding: 6px 13px; cursor: pointer; margin-left: auto; }
#pos-refresh:hover { background: var(--hover); }
#pos-refresh:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
#pos-refresh:disabled { cursor: progress; opacity: .7; }
#pos-refresh.busy span[aria-hidden] { display: inline-block; animation: spin 1s linear infinite; }
#pos-refresh.err { color: var(--no-ink); }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { #pos-refresh.busy span[aria-hidden] { animation: none; } }
#pos-at { font-size: 12.5px; color: var(--faint); width: 100%; }
.grid { display: grid; grid-template-columns: minmax(0, 1fr) 150px 118px 118px 170px; column-gap: 12px; align-items: center; }
.head { padding: 0 18px 12px; color: var(--head); font-size: 15px; }
.head button { all: unset; cursor: pointer; display: inline-flex; align-items: center; gap: 7px; color: var(--head); }
.head button:hover { color: var(--ink); }
.head button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; border-radius: 4px; }
.head .arr { display: none; width: 16px; height: 16px; border-radius: 50%; background: #2A2D33; color: var(--head);
  font-size: 10px; line-height: 16px; text-align: center; }
.head [aria-sort] .arr { display: inline-block; }
.info { display: inline-block; width: 13px; height: 13px; margin-left: 6px; border-radius: 50%; background: #2A2D33;
  color: var(--muted); font: 700 9px/13px var(--font); text-align: center; vertical-align: 1px; cursor: help; }
.row { padding: 15px 18px; border-radius: 12px; }
.row:nth-child(odd) { background: var(--row); }
.row:hover { background: var(--hover); }
.mkt { display: flex; align-items: center; gap: 13px; min-width: 0; }
.mkt img, .mkt .ph { flex: none; width: 48px; height: 48px; border-radius: 8px; object-fit: cover; background: #1F232B; }
.t { min-width: 0; }
.title { display: block; font-weight: 500; font-size: 15px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.title:hover { text-decoration: underline; text-decoration-color: var(--dim); text-underline-offset: 3px; }
.sub { display: flex; align-items: center; gap: 7px; margin-top: 6px; font-size: 14px; color: var(--faint); white-space: nowrap; }
.side { font-weight: 600; font-size: 14px; padding: 2px 7px; border-radius: 6px; }
.side.no { background: var(--no-bg); color: var(--no-ink); } .side.yes { background: var(--yes-bg); color: var(--yes-ink); }
.num { color: var(--muted); font-size: 15.5px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.an b { color: var(--ink); font-weight: 500; } .an .to { color: var(--muted); margin: 0 2px; }
.fair { margin-top: 5px; font-size: 13.5px; font-weight: 500; cursor: help; }
.fair .k { color: var(--faint); font-weight: 400; }
.val b { display: block; font-size: 16px; font-weight: 500; color: var(--ink); }
.val .pl { margin-top: 3px; font-size: 14px; }
.up { color: var(--up); } .down { color: var(--down); } .flat { color: var(--muted); }
.row.moved { animation: flash 2.4s ease-out; }
@keyframes flash { from { box-shadow: inset 0 0 0 999px rgba(74,108,247,.14); } to { box-shadow: inset 0 0 0 999px transparent; } }
@media (prefers-reduced-motion: reduce) { .row.moved { animation: none; } }
.empty { padding: 30px 18px; color: var(--muted); }
footer { margin-top: 30px; padding-top: 14px; border-top: 1px solid var(--line); font-size: 13px; color: var(--faint); }
footer a { color: var(--muted); text-decoration: underline; text-decoration-color: var(--dim); }
@media (max-width: 820px) {
  .grid { grid-template-columns: minmax(0, 1fr) 120px 130px; }
  .grid > .c-traded, .grid > .c-towin { display: none; }
  .row, .head { padding-left: 12px; padding-right: 12px; }
  .wrap { padding: 18px 10px 56px; }
}
@media (max-width: 520px) { .grid { grid-template-columns: minmax(0, 1fr) 104px; } .grid > .c-val { display: none; }
  .mkt img, .mkt .ph { width: 40px; height: 40px; } }
</style></head>
<body><div class="wrap">
<a class="back" href="/">← Morning brief</a>
<h1>Positions</h1>
<div class="bar">
  <span id="pos-counts"></span>
  <button type="button" id="pos-refresh" title="Fetch the positions again from Polymarket"><span aria-hidden="true">↻</span><span class="lbl">Refresh</span></button>
  <span id="pos-at">Positions from the build at __BUILT__</span>
</div>
<div class="list" role="table" aria-label="Open positions">
<div class="head grid" role="row">
  <span role="columnheader">Market</span>
  <span role="columnheader">Avg → Now<span class="info" title="Your average price, then the market's price now (the midpoint, as Polymarket shows it). Under it, the hunt book's latest fair value for your side: green where it is above the price, red where below. Hover a fair value for its reasoning.">i</span></span>
  <span role="columnheader" class="c-traded"><button type="button" data-sort="traded">Traded <span class="arr" aria-hidden="true">↓</span></button></span>
  <span role="columnheader" class="c-towin"><button type="button" data-sort="towin">To win <span class="arr" aria-hidden="true">↓</span></button></span>
  <span role="columnheader" class="c-val"><button type="button" data-sort="value" aria-sort="descending">Value <span class="arr" aria-hidden="true">↓</span></button></span>
</div>
<div id="rows" role="rowgroup"><div class="empty">The list needs JavaScript.</div></div>
</div>
<footer>Fair values are the hunt book's, from the morning build (the daily review and the deep dives); prices and
positions are Polymarket's, live when the page opens. Nothing here is financial advice.
<a href="/#hunt-positions">The brief's Positions table</a> · <a href="/">Morning brief</a></footer>
</div>
<script type="application/json" id="pos-data">__DATA__</script>
<script>
(() => {
  const D = JSON.parse(document.getElementById('pos-data').textContent);
  const $ = s => document.querySelector(s);
  const rowsEl = $('#rows'), btn = $('#pos-refresh'), lbl = btn.querySelector('.lbl'), stamp = $('#pos-at'), counts = $('#pos-counts');
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  // Polymarket's own formats: 91.5¢ / 93¢, $2,738.33, 2,993.0 shares, +$45.20 (1.65%), -$0.57 (0.07%)
  const cents = p => { let c = Math.round(p * 1000) / 10; if (p < 1 && c >= 100) c = 99.9; if (p > 0 && c <= 0) c = 0.1;
    return (Number.isInteger(c) ? String(c) : c.toFixed(1)) + '¢'; };
  const usd = x => '$' + Math.abs(x).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const shares = x => x.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const econ = x => {
    const size = +x.current_size, avg = +x.avg_price, now = +x.current_price;
    const traded = size * avg, value = x.current_value != null ? +x.current_value : size * now;
    return { size, avg, now, traded, towin: size, value, pl: value - traded, pct: traded > 0 ? (value - traded) / traded : 0 };
  };
  let sortKey = 'value', sortDir = -1, pos = D.positions, moved = new Set(), first = true;
  const row = x => {
    const e = x.e, f = D.fairs[x.token_id], no = x.outcome_index === 1 || /^no$/i.test(x.outcome || '');
    const url = x.event_slug ? `https://polymarket.com/event/${encodeURIComponent(x.event_slug)}` + (x.slug && x.slug !== x.event_slug ? `/${encodeURIComponent(x.slug)}` : '') : null;
    let fair = '<div class="fair flat" title="Not in the hunt book yet: no fair value">Fair –</div>';
    if (f) {
      const d = f.fair - e.now, cls = Math.abs(d) < 0.0005 ? 'flat' : d > 0 ? 'up' : 'down';
      const tip = `Fair ${cents(f.fair)} for ${x.outcome}, ${d >= 0 ? '+' : '−'}${Math.abs(d * 100).toFixed(1)}¢ against the price now` +
        (f.at ? ` (set ${f.at})` : '') + (f.why ? `\n\n${f.why}` : '');
      fair = `<div class="fair ${cls}" title="${esc(tip)}"><span class="k">Fair</span> ${cents(f.fair)}</div>`;
    }
    const pl = e.pl, plc = pl >= 0.005 ? 'up' : pl <= -0.005 ? 'down' : 'flat';
    const img = x.icon ? `<img src="${esc(x.icon)}" alt="" loading="lazy" width="48" height="48">` : '<span class="ph"></span>';
    const link = (h, cls) => url ? `<a class="${cls}" href="${esc(url)}" target="_blank" rel="noopener">${h}</a>` : `<span class="${cls}">${h}</span>`;
    return `<div class="row grid${moved.has(x.token_id) ? ' moved' : ''}" role="row">
<div class="mkt" role="cell">${url ? `<a href="${esc(url)}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">${img}</a>` : img}
<div class="t">${link(esc(x.title), 'title')}<div class="sub"><span class="side ${no ? 'no' : 'yes'}">${esc(x.outcome)} ${cents(e.avg)}</span>${shares(e.size)} shares</div></div></div>
<div class="an num" role="cell">${cents(e.avg)} <span class="to">→</span> <b>${cents(e.now)}</b>${fair}</div>
<div class="num c-traded" role="cell">${usd(e.traded)}</div>
<div class="num c-towin" role="cell">${usd(e.towin)}</div>
<div class="val c-val" role="cell"><b>${usd(e.value)}</b><div class="pl ${plc}">${pl >= 0 ? '+' : '-'}${usd(pl)} (${Math.abs(e.pct * 100).toFixed(2)}%)</div></div>
</div>`;
  };
  const render = () => {
    for (const x of pos) x.e = econ(x);
    const list = pos.slice().sort((a, b) => (a.e[sortKey] - b.e[sortKey]) * sortDir || b.e.value - a.e.value);
    rowsEl.innerHTML = list.map(row).join('') || '<div class="empty">No open positions.</div>';
    const val = pos.reduce((s, x) => s + x.e.value, 0), pl = pos.reduce((s, x) => s + x.e.pl, 0);
    const nf = pos.filter(x => D.fairs[x.token_id]).length;
    counts.innerHTML = `<b>${pos.length}</b> positions · Value <b>${usd(val)}</b> · P/L <b class="${pl >= 0 ? 'up' : 'down'}">${pl >= 0 ? '+' : '-'}${usd(pl)}</b>` +
      (nf < pos.length ? ` · ${pos.length - nf} without a fair value` : '');
  };
  document.querySelectorAll('.head button[data-sort]').forEach(b => b.addEventListener('click', () => {
    const k = b.dataset.sort;
    sortDir = k === sortKey ? -sortDir : -1;
    sortKey = k;
    document.querySelectorAll('.head button[data-sort]').forEach(h => h.removeAttribute('aria-sort'));
    b.setAttribute('aria-sort', sortDir > 0 ? 'ascending' : 'descending');
    b.querySelector('.arr').textContent = sortDir > 0 ? '↑' : '↓';
    moved = new Set();
    render();
  }));
  const fetchAll = async () => {
    let out = [], cursor = null;
    for (let i = 0; i < 20; i++) {
      const r = await fetch(`${D.data}/v2/positions?user=${D.wallet}&limit=500&filter_amount=0.1` + (cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''), { cache: 'no-store' });
      if (!r.ok) throw new Error(`Polymarket answered ${r.status}`);
      const d = await r.json();
      out = out.concat(d.data || []);
      cursor = d.pagination && d.pagination.next_cursor;
      if (!cursor) break;
    }
    return out.filter(x => !x.redeemable);
  };
  const refresh = async () => {
    btn.disabled = true; btn.classList.add('busy'); btn.classList.remove('err'); lbl.textContent = 'Refreshing…';
    const before = new Map(pos.map(x => [x.token_id, x.e && x.e.value]));
    try {
      pos = await fetchAll();
      moved = new Set(pos.filter(x => { const a = before.get(x.token_id); return a == null || Math.abs(econ(x).value - a) >= 0.005; }).map(x => x.token_id));
      if (first) moved = new Set();  // the fetch on opening: no flashes for the moves since the build
      first = false;
      render();
      const t = new Date().toLocaleTimeString('en-GB', { timeZone: 'Europe/Copenhagen', hour: '2-digit', minute: '2-digit' });
      stamp.textContent = `Live at ${t}` + (moved.size ? `, ${moved.size} changed` : '') + ` · fair values from the build at __BUILT__`;
      lbl.textContent = 'Refresh';
    } catch (err) {
      stamp.textContent = `Couldn't reach Polymarket (${err.message || 'no answer'}): positions from the build at __BUILT__`;
      btn.classList.add('err'); lbl.textContent = 'Retry';
    }
    btn.disabled = false; btn.classList.remove('busy');
  };
  btn.addEventListener('click', refresh);
  render();
  refresh();
})();
</script>
</body></html>
'''


# /pairs/ (pairs_page()): every cross-venue pair, drawn by its script from the data block (__DATA__) at the build's
# prices, then at live ones: it refreshes once on opening and again on each click of Refresh. Kalshi's quotes come
# through the site's own KALSHI_PROXY (a vercel.json rewrite: Kalshi's API sends browsers no CORS headers),
# Polymarket's from its CLOB's order books.
PAIRS_HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Cross-venue pairs · Morning brief</title>
<link rel="icon" type="image/svg+xml" href="__ICON__">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700&family=IBM+Plex+Mono:wght@400;500;600&family=Schibsted+Grotesk:wght@400;500;600&display=swap">
<style>
:root { --ground:#F3F5F9; --surface:#FFFFFF; --surface-2:#EEF1F7; --ink:#141A26; --muted:#5D6679; --faint:#8A93A6;
  --rule:#DCE1EA; --accent:#2F4BCF; --up:#177A47; --down:#BD3434; --warn-bg:#FFF1D6; --warn-ink:#8A5300;
  --display:"Bricolage Grotesque","Schibsted Grotesk",system-ui,sans-serif;
  --body:"Schibsted Grotesk",system-ui,-apple-system,"Segoe UI",sans-serif;
  --mono:"IBM Plex Mono",ui-monospace,"SF Mono",Menlo,monospace; }
@media (prefers-color-scheme: dark) { :root { --ground:#0D111A; --surface:#141A25; --surface-2:#1A2130; --ink:#E7EAF1;
  --muted:#9AA3B5; --faint:#6E7789; --rule:#262E3D; --accent:#8CA0FF; --up:#4FC98C; --down:#F27A7A;
  --warn-bg:#3A2A0B; --warn-ink:#F5C165; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--ground); color: var(--ink); font-family: var(--body); font-size: 15px; line-height: 1.5; }
.wrap { max-width: 1240px; margin: 0 auto; padding: 28px 20px 72px; }
a { color: var(--accent); text-decoration: none; } a:hover { text-decoration: underline; }
.back { font-size: 14px; font-weight: 600; }
.kicker { margin: 24px 0 6px; font: 600 12px var(--body); letter-spacing: .08em; text-transform: uppercase; color: var(--accent); }
h1 { font-family: var(--display); font-weight: 700; font-size: clamp(28px, 5vw, 38px); line-height: 1.08; letter-spacing: -.02em; margin: 0 0 12px; }
.note { color: var(--muted); font-size: 13.5px; max-width: 96ch; margin: 0 0 14px; }
.bar { position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap; align-items: center; gap: 10px 16px;
  padding: 10px 0; margin: 0 0 4px; background: var(--ground); border-bottom: 1px solid var(--rule); }
#pairs-refresh { display: inline-flex; align-items: center; gap: 8px; font: 600 14px var(--body); color: var(--accent);
  background: var(--surface); border: 1px solid color-mix(in srgb, var(--accent) 45%, transparent); border-radius: 8px;
  padding: 6px 14px; cursor: pointer; }
#pairs-refresh:hover { background: color-mix(in srgb, var(--accent) 10%, var(--surface)); }
#pairs-refresh:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
#pairs-refresh:disabled { cursor: progress; opacity: .7; }
#pairs-refresh .when { font-family: var(--mono); font-weight: 500; font-size: 12px; color: var(--muted); }
#pairs-refresh .when:empty { display: none; }
#pairs-refresh.busy span[aria-hidden] { animation: spin 1s linear infinite; }
#pairs-refresh.err { color: var(--down); border-color: color-mix(in srgb, var(--down) 50%, transparent); }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { #pairs-refresh.busy span[aria-hidden] { animation: none; } }
#pairs-at { font-family: var(--mono); font-size: 12px; color: var(--muted); }
#pairs-counts { font-size: 13.5px; }
label.only { font-size: 13.5px; color: var(--muted); display: inline-flex; gap: 6px; align-items: center; cursor: pointer; margin-left: auto; }
label.only + label.only { margin-left: 0; }
label.only select { font: 500 13px var(--body); color: var(--ink); background: var(--surface); border: 1px solid var(--rule); border-radius: 6px; padding: 2px 4px; }
.box { background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; overflow-x: auto; margin: 10px 0 14px; }
table { width: 100%; border-collapse: collapse; }
th { text-align: right; font-size: 11px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); font-weight: 600;
  padding: 11px 12px 8px; border-bottom: 1px solid var(--rule); white-space: nowrap; }
th[data-sort] { cursor: pointer; user-select: none; } th[data-sort]:hover { color: var(--ink); }
th[aria-sort] { color: var(--ink); }
td { text-align: right; padding: 10px 12px; border-bottom: 1px solid var(--rule); vertical-align: top; white-space: nowrap;
  font-family: var(--mono); font-size: 13px; font-variant-numeric: tabular-nums; }
tr:last-child td { border-bottom: 0; }
th.n, td.n { text-align: right; width: 1%; padding-right: 4px; color: var(--faint); }
th.mkt, td.mkt { text-align: left; font-family: var(--body); font-size: 14px; white-space: normal; min-width: 320px; }
td.mkt .v { color: var(--faint); font-size: 12.5px; }
td b { font-weight: 600; }
.sub { font-size: 11.5px; color: var(--muted); margin-top: 1px; }
.meta { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 5px; }
.tag, .held { font: 600 11px var(--body); padding: 1px 6px; border-radius: 4px; line-height: 1.5; }
.tag { color: var(--muted); border: 1px solid var(--rule); }
.tag.warn { color: var(--warn-ink); background: var(--warn-bg); border-color: transparent; }
.tag.new { color: var(--accent); border-color: color-mix(in srgb, var(--accent) 40%, transparent); }
.held { color: var(--surface); background: var(--ink); }
.why { margin: 4px 0 0; font-size: 12.5px; color: var(--muted); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
tr.clear td:first-child { box-shadow: inset 3px 0 0 var(--up); }
tr.deep td:not(.n):not(.mkt), tr.depth td { border-bottom: 0; padding-bottom: 4px; }
tr.depth td { padding-top: 4px; }
tr.depth.last td { border-bottom: 1px solid var(--rule); padding-bottom: 10px; }
tr.depth:last-child td { border-bottom: 0; }
tr.depth b { font-weight: 500; }
tr.depth .same { color: var(--faint); }
#pairs th.mkt, #pairs td.mkt { min-width: 300px; }
tr.dim td:not(.mkt) { color: var(--faint); } tr.dim td:not(.mkt) b { font-weight: 500; }
.r3 b { color: var(--up); } .r2 b { color: color-mix(in srgb, var(--up) 75%, var(--ink)); } .r0 b { color: var(--muted); }
.up { color: var(--up); } .down { color: var(--down); }
tr.moved td { animation: flash 2.4s ease-out; }
@keyframes flash { from { background: color-mix(in srgb, var(--accent) 16%, transparent); } to { background: transparent; } }
@media (prefers-reduced-motion: reduce) { tr.moved td { animation: none; } }
footer { margin-top: 30px; padding-top: 14px; border-top: 1px solid var(--rule); font-size: 13px; color: var(--muted); }
h2 { font-family: var(--display); font-weight: 700; font-size: 22px; line-height: 1.15; letter-spacing: -.01em; margin: 30px 0 8px; }
.card { background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; padding: 18px 20px 12px; margin: 16px 0 6px; }
.card h2 { margin: 0 0 2px; font-size: 20px; }
.card .note { margin: 10px 0 0; }
.pnl-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: start; gap: 8px 20px; }
.pnl-v { font: 500 28px var(--mono); letter-spacing: -.02em; font-variant-numeric: tabular-nums; }
.pnl-k { font-size: 13px; color: var(--muted); margin-left: 10px; }
.pnl-lock { font-size: 13px; color: var(--muted); margin-top: 2px; } .pnl-lock b { font: 600 13px var(--mono); }
.pnl-tabs { display: flex; gap: 2px; }
.pnl-tabs button { font: 600 12.5px var(--mono); color: var(--muted); background: none; border: 0; border-radius: 6px; padding: 5px 10px; cursor: pointer; }
.pnl-tabs button:hover { color: var(--ink); background: var(--surface-2); }
.pnl-tabs button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.pnl-tabs button[aria-selected="true"] { color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, transparent); }
.pnl-plot { position: relative; margin-top: 10px; }
.pnl-plot svg { display: block; width: 100%; height: 220px; overflow: visible; cursor: crosshair; touch-action: pan-y; }
.pnl-plot .grid { stroke: var(--rule); stroke-width: 1; }
.pnl-plot .zero { stroke: var(--faint); stroke-width: 1; }
.pnl-plot .tick { font: 11px var(--mono); fill: var(--muted); font-variant-numeric: tabular-nums; }
.pnl-plot .area { fill: var(--accent); opacity: .1; }
.pnl-plot .line { fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.pnl-plot .end { fill: var(--surface); stroke: var(--accent); stroke-width: 2; }
.pnl-plot .end.live { fill: var(--accent); stroke: var(--surface); }
.pnl-plot .cross { stroke: var(--faint); stroke-dasharray: 3 3; }
.pnl-plot .dot { fill: var(--accent); stroke: var(--surface); stroke-width: 2; }
.pnl-tip { position: absolute; top: -8px; transform: translateY(-100%); pointer-events: none; z-index: 3; background: var(--surface);
  border: 1px solid var(--rule); border-radius: 8px; padding: 8px 10px; font: 12px var(--mono); white-space: nowrap;
  box-shadow: 0 6px 18px rgb(0 0 0 / .1); display: grid; gap: 2px; }
.pnl-tip[hidden] { display: none; }  /* display: grid above would otherwise show the empty tip over the card's head */
.pnl-tip .t { color: var(--muted); }
.pnl-tip .r { display: flex; justify-content: space-between; gap: 16px; }
#mine th.mkt, #mine td.mkt { min-width: 240px; }
#mine td.rec { text-align: left; white-space: normal; min-width: 130px; font-family: var(--body); }
#mine th.rec { text-align: left; }
#mine .ink { color: var(--ink); } #mine .warn { color: var(--warn-ink); }
@media (max-width: 640px) { .wrap { padding: 18px 12px 56px; } label.only { margin-left: 0; } th.mkt, td.mkt { min-width: 240px; } }
</style></head>
<body><div class="wrap">
<a class="back" href="/">← Morning brief</a>
<div class="kicker">Kalshi × Polymarket</div>
<h1>Cross-venue pairs</h1>
__INTRO__
<div class="bar">
  <button type="button" id="pairs-refresh" title="Fetch both legs' order books again: Kalshi's quotes and Polymarket's books"><span aria-hidden="true">↻</span><span class="lbl">Refresh</span><span class="when"></span></button>
  <span id="pairs-counts"></span>
  <span id="pairs-at">Prices from the build at __BUILT__</span>
  <label class="only" title="Rows under each pair that costs under $1: the next pairs both books hold, at worse prices">Depth
    <select id="pairs-depth"><option value="0">none</option><option value="3">3 rows</option><option value="5" selected>5 rows</option><option value="10">10 rows</option></select></label>
  <label class="only"><input type="checkbox" id="pairs-under"> Under $1 only</label>
</div>
__MINE__
<h2 id="pairs-all">Every pair found</h2>
<p class="note">Every pair the morning scan has found, whether it pays or not: a Kalshi market and its Polymarket twin,
or a related Polymarket market on the same subject, whose rules the daily review compared. Same rules pair either way
round (Kalshi's side with Polymarket's other side); a wider YES pairs with the other venue's NO and pays $2 if only it
comes true; two YES of which one always comes true pair YES with YES ($2 if both do); two YES that can't both come true
pair NO with NO ($2 if neither does). Each pays at least $1 whatever happens, as long as both rule texts resolve as
read. A Kalshi market can be in several pairs, one for each Polymarket market. <b>Cost</b> is both best asks with
their taker fees (Kalshi 7% × p × (1 − p) a contract, Polymarket the market's own rate), the cheaper way round where both work.
<b>Size</b> is how many pairs those two asks hold, and what they cost. Book levels of fewer than five shares or contracts are passed over,
so the best ask is the best one with at least that much behind it. <b>Per yr</b> counts to the later of the two ends. A green edge marks
a pair that makes 1% and 10% a year; <b>Reviewer only</b> means the routine hasn't re-read the rules itself. Under a pair that
costs under $1 come rows further down both books (<b>Depth</b> sets how many): each is the next batch of pairs the two books
hold, at the next ask on one leg (a price in grey is the level above it, not used up yet), with that batch's own cost,
return and yearly rate; under its Cost and Return, the average over every pair down to it. A depth row's Size counts
every pair down to it, with what they cost.</p>
<div class="box"><table id="pairs">
<thead><tr><th class="n">#</th><th class="mkt">Pair</th>
<th title="The Kalshi side to buy and its best ask of at least five contracts; under it the cost with Kalshi's fee and the contracts at that ask">Kalshi leg</th>
<th title="The Polymarket side the pair needs and its best ask of at least five shares (a NO costs 1 − the YES bid); under it the cost with its fee and the shares at that ask">Polymarket leg</th>
<th data-sort="cost" data-first="asc" title="Both legs with their fees: the pair pays at least $1">Cost</th>
<th data-sort="tot" data-first="desc" title="1 ÷ cost − 1, held to the end">Return</th>
<th data-sort="ann" data-first="desc" aria-sort="descending" title="Return ÷ years to the later end (at least 14 days)">Per yr ▾</th>
<th data-sort="size" data-first="desc" title="Pairs the two best asks hold (the smaller of the two sizes) and what they cost; in a depth row, every pair down to it">Size</th></tr></thead>
<tbody><tr><td class="mkt" colspan="8">The table needs JavaScript.</td></tr></tbody></table></div>
<footer>Built by the morning routine from the hunt's Kalshi scan and the daily review of each twin's rules. Nothing here is
bought automatically, and nothing here is financial advice. <a href="/#hunt-kalshi">The hunt's Kalshi part</a> ·
<a href="/">Morning brief</a></footer>
</div>
<script type="application/json" id="pairs-data">__DATA__</script>
<script>
// The pairs' Profit/Loss card and Your pairs table (pair_book() and pair_rows() in hunt.py). The chart is the build's
// hourly P/L of every pair, both venues; Refresh (window.pairsLive) prices the legs held now at live midpoints and
// puts that on as the last point, and redoes each pair's Value (with its cost under it) and P/L.
(() => {
  const D = JSON.parse(document.getElementById('pairs-data').textContent), B = D.book;
  const card = document.getElementById('pairs-pnl');
  if (!B || !card) return;
  const svg = card.querySelector('svg'), tip = card.querySelector('.pnl-tip'), big = card.querySelector('.pnl-v');
  const sub = card.querySelector('.pnl-k'), tabs = [...card.querySelectorAll('.pnl-tabs button')];
  const usd = (x, sign) => (sign ? (x > 0.005 ? '+' : x < -0.005 ? '−' : '') : x < -0.005 ? '−' : '') + '$' +
    Math.abs(x).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const tone = x => x > 0.005 ? 'up' : x < -0.005 ? 'down' : '';
  const when = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Copenhagen' });
  const day = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'Europe/Copenhagen' });
  const hour = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Copenhagen' });
  const keys = Object.keys(B.by);
  const T = B.t.slice(), TOT = B.total.slice(), BY = Object.fromEntries(keys.map(k => [k, B.by[k].slice()]));
  const SPAN = { '1D': 86400, '1W': 7 * 86400, '1M': 30 * 86400, 'ALL': Infinity };
  const LABEL = { '1D': 'past day', '1W': 'past week', '1M': 'past month', 'ALL': 'since the first pair trade' };
  let period = 'ALL', live = false, liveAt = null;
  for (const b of tabs) if (b.dataset.k !== 'ALL' && T[T.length - 1] - T[0] <= SPAN[b.dataset.k]) b.hidden = true;  // as long as ALL
  const startOf = k => { const t0 = T[T.length - 1] - SPAN[k]; const i = T.findIndex(t => t >= t0); return i < 0 ? 0 : i; };
  // P/L of one pair now: the cash its fills paid and brought in, plus its legs at their marks
  const plNow = (k, marks) => B.cash[k] + (B.legs[k] || []).reduce((s, l) => s + l.n * (marks.get(l.id) ?? l.mark ?? 0), 0);
  const costOf = k => -B.cash[k], valueOf = (k, marks) => (B.legs[k] || []).reduce((s, l) => s + l.n * (marks.get(l.id) ?? l.mark ?? 0), 0);
  const rows = (marks) => {
    for (const tr of document.querySelectorAll('#mine tr[data-pair]')) {
      const k = tr.dataset.pair;
      if (!(k in B.cash)) continue;
      const cost = costOf(k), value = valueOf(k, marks), pl = value - cost, held = (B.legs[k] || []).length;
      tr.querySelector('.pp-val').innerHTML = held ? `<b>${usd(value)}</b><div class="sub">cost ${usd(cost)}</div>` : '<span class="faint">–</span>';
      tr.querySelector('.pp-pl').innerHTML = `<b class="${tone(pl)}">${usd(pl, true)}</b>` +
        (held && cost > 0 ? `<div class="sub ${tone(pl)}">${pl >= 0 ? '+' : '−'}${Math.abs(pl / cost * 100).toFixed(2)}%</div>` : '<div class="sub">realized</div>');
    }
  };
  const W = () => svg.clientWidth || 800, H = 220, PAD = { l: 64, r: 12, t: 10, b: 24 };
  let geo = null;
  const draw = () => {
    const i0 = startOf(period), base = TOT[i0], xs = T.slice(i0), ys = TOT.slice(i0).map(v => v - base);
    const w = W(), x0 = xs[0], x1 = Math.max(xs[xs.length - 1], x0 + 1);
    let lo = Math.min(0, ...ys), hi = Math.max(0, ...ys);
    if (hi - lo < 1) { hi += 0.5; lo -= 0.5; }
    const padY = (hi - lo) * 0.08; lo -= padY; hi += padY;
    const X = t => PAD.l + (t - x0) / (x1 - x0) * (w - PAD.l - PAD.r), Y = v => PAD.t + (hi - v) / (hi - lo) * (H - PAD.t - PAD.b);
    const step = (() => { const r = (hi - lo) / 4, m = 10 ** Math.floor(Math.log10(r)); return [1, 2, 2.5, 5, 10].map(f => f * m).find(s => s >= r) || r; })();
    let g = '';
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step)
      g += `<line class="${Math.abs(v) < step / 1e6 ? 'zero' : 'grid'}" x1="${PAD.l}" x2="${w - PAD.r}" y1="${Y(v)}" y2="${Y(v)}"/>` +
           `<text class="tick" x="${PAD.l - 8}" y="${Y(v) + 4}" text-anchor="end">${usd(v, true).replace('.00', '')}</text>`;
    const nx = Math.max(2, Math.floor((w - PAD.l) / 110)), fmt = x1 - x0 <= 2 * 86400 ? hour : day;
    for (let j = 0; j <= nx; j++) {
      const t = x0 + (x1 - x0) * j / nx;
      g += `<text class="tick" x="${X(t)}" y="${H - 6}" text-anchor="${j === 0 ? 'start' : j === nx ? 'end' : 'middle'}">${fmt.format(t * 1000)}</text>`;
    }
    const pts = xs.map((t, j) => `${X(t).toFixed(1)},${Y(ys[j]).toFixed(1)}`);
    const area = `M${X(x0)},${Y(0)} L${pts.join(' L')} L${X(xs[xs.length - 1])},${Y(0)} Z`;
    const end = ys[ys.length - 1];
    svg.setAttribute('viewBox', `0 0 ${w} ${H}`);
    svg.innerHTML = g + `<path class="area" d="${area}"/><polyline class="line" points="${pts.join(' ')}"/>` +
      `<circle class="end${live ? ' live' : ''}" r="4" cx="${X(xs[xs.length - 1])}" cy="${Y(end)}"/>` +
      `<g class="hover" visibility="hidden"><line class="cross" y1="${PAD.t}" y2="${H - PAD.b}"/><circle class="dot" r="3.5"/></g>`;
    svg.setAttribute('aria-label', `The pairs' P/L ${LABEL[period]}: ${usd(end, true)}`);
    big.className = 'pnl-v ' + tone(end); big.textContent = usd(end, true);
    sub.textContent = period === 'ALL' ? `all pairs, both venues, since ${day.format(x0 * 1000)}` : LABEL[period];
    geo = { i0, xs, ys, X, Y, base };
  };
  const names = D.book_names || {};
  const show = e => {
    if (!geo) return;
    const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * W();
    let j = 0;
    for (let k = 1; k < geo.xs.length; k++) if (Math.abs(geo.X(geo.xs[k]) - x) < Math.abs(geo.X(geo.xs[j]) - x)) j = k;
    const i = geo.i0 + j, hv = svg.querySelector('.hover'), px = geo.X(geo.xs[j]), py = geo.Y(geo.ys[j]);
    hv.setAttribute('visibility', 'visible');
    hv.querySelector('line').setAttribute('x1', px); hv.querySelector('line').setAttribute('x2', px);
    hv.querySelector('circle').setAttribute('cx', px); hv.querySelector('circle').setAttribute('cy', py);
    const by = keys.map(k => [k, BY[k][i] - BY[k][geo.i0]]).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
    tip.innerHTML = `<span class="t">${when.format(T[i] * 1000)}${live && i === T.length - 1 ? ' · live' : ''}</span>` +
      `<span class="r"><b>All pairs</b><b class="${tone(geo.ys[j])}">${usd(geo.ys[j], true)}</b></span>` +
      by.map(([k, v]) => `<span class="r"><span>${names[k] || k}</span><span class="${tone(v)}">${usd(v, true)}</span></span>`).join('');
    tip.hidden = false;
    const tw = tip.offsetWidth;
    tip.style.left = Math.min(Math.max(px / W() * r.width - tw / 2, 0), r.width - tw) + 'px';
  };
  svg.addEventListener('pointermove', show);
  svg.addEventListener('pointerdown', show);
  svg.addEventListener('pointerleave', () => { tip.hidden = true; const hv = svg.querySelector('.hover'); if (hv) hv.setAttribute('visibility', 'hidden'); });
  for (const b of tabs) b.addEventListener('click', () => {
    period = b.dataset.k;
    tabs.forEach(x => x.setAttribute('aria-selected', String(x === b)));
    draw();
  });
  addEventListener('resize', () => draw());
  // Refresh: live marks for the legs held (Kalshi's YES midpoint, the side's own Polymarket midpoint), the last point
  // replaced by P/L at them, and the rows redone. A leg without a live quote keeps the build's mark.
  window.pairsLive = (kq, pq) => {
    const marks = new Map();
    for (const k of keys) for (const l of B.legs[k] || []) {
      if (l.v === 'k' && kq && kq.get(l.id)) {
        const q = kq.get(l.id);
        let y = null;
        if (q.result === 'yes' || q.result === 'no') y = q.result === 'yes' ? 1 : 0;
        else if (q.yes_bid != null && q.yes_ask != null && q.yes_bid > 0 && q.yes_ask < 1 && q.yes_bid <= q.yes_ask) y = (q.yes_bid + q.yes_ask) / 2;
        if (y != null) marks.set(l.id, l.side === 'NO' ? 1 - y : y);
      } else if (l.v === 'p' && pq && pq.get(l.id)) {
        const b = pq.get(l.id);
        if (b.bid != null && b.ask != null && b.ask >= b.bid) marks.set(l.id, (b.bid + b.ask) / 2);
      }
    }
    if (!marks.size) return;
    live = true;
    const now = Math.floor(Date.now() / 1000), last = T.length - 1;
    const vals = Object.fromEntries(keys.map(k => [k, (B.legs[k] || []).length ? plNow(k, marks) : BY[k][last]]));
    const tot = keys.reduce((s, k) => s + vals[k], 0);
    if (liveAt) { T[last] = now; TOT[last] = tot; keys.forEach(k => BY[k][last] = vals[k]); }  // the last refresh's point
    else { T.push(now); TOT.push(tot); keys.forEach(k => BY[k].push(vals[k])); }
    liveAt = now;
    rows(marks);
    draw();
  };
  rows(new Map());
  draw();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(draw);
})();
</script>
<script>
(() => {
  const D = JSON.parse(document.getElementById('pairs-data').textContent);
  const $ = s => document.querySelector(s);
  const tbody = $('#pairs tbody'), btn = $('#pairs-refresh'), lbl = btn.querySelector('.lbl'), when = btn.querySelector('.when');
  const stamp = $('#pairs-at'), counts = $('#pairs-counts'), only = $('#pairs-under');
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const num = v => v == null || v === '' || isNaN(+v) ? null : +v;
  const px = x => x == null ? '–' : String(+x.toPrecision(3));
  const f3 = x => x == null ? '–' : x.toFixed(3);
  const pct1 = x => (x >= 0 ? '+' : '−') + Math.abs(x * 100).toFixed(1) + '%';
  const pct0 = x => (x >= 0 ? '+' : '−') + Math.round(Math.abs(x * 100)).toLocaleString('en-US') + '%';
  const qty = x => x == null ? '–' : Math.floor(x).toLocaleString('en-US');
  const ok = x => x != null && x > 0 && x < 1;
  const LOT = D.min_lot ?? 1;  // book levels of less than this many shares or contracts are passed over
  const DEPTH = D.depth || 12;  // ask levels a side kept of each book, for the depth rows
  const today = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Europe/Copenhagen' });
  const live = s => !s || s === 'active' || s === 'open';
  // Every way round the relation allows (PAIR_WAYS in hunt.py: same rules either way, a wider YES with the other
  // venue's NO, either YES with YES, exclusive NO with NO), each with its cost after both fees, return to the later
  // end, yearly rate and size; best is the cheapest priced way. A NO's ask is 1 − the YES bid, its size the bid's.
  const WAYS = { same: [['YES', 'NO'], ['NO', 'YES']], wider: [['YES', 'NO']], narrower: [['NO', 'YES']],
                 either: [['YES', 'YES']], exclusive: [['NO', 'NO']] };
  // The pairs both legs' books hold, cheapest first: walk the two ask ladders (ya/na: [price, size], best first)
  // together, each step taking as many pairs as the smaller of its two levels has left, at that step's cost after both
  // fees; the first step is the best asks. avg is the cost of every pair down to a step, all how many there are.
  const walk = (e, kl, pl, days) => {
    const K = kl.map(([a, z]) => [+a, +z]).filter(x => ok(x[0])), P = pl.map(([a, z]) => [+a, +z]).filter(x => ok(x[0]));
    const out = [];
    let i = 0, j = 0, all = 0, spent = 0;
    while (i < K.length && j < P.length) {
      const ka = K[i][0], pa = P[j][0], n = Math.min(K[i][1], P[j][1]);
      const kc = ka + D.taker * (e.mult || 1) * ka * (1 - ka), pc = pa + (e.fee || 0) * pa * (1 - pa), cost = kc + pc;
      all += n; spent += n * cost;
      out.push({ ka, kc, pa, pc, cost, n, all, avg: spent / all, tot: 1 / cost - 1, ann: (1 / cost - 1) * 365 / Math.max(days, D.min_days) });
      K[i][1] -= n; P[j][1] -= n;
      if (K[i][1] <= 1e-9) i++;
      if (P[j][1] <= 1e-9) j++;
    }
    return out;
  };
  const econ = e => {
    const k = e.kq || {}, p = e.pq || {};
    const kleg = { YES: [k.yes_ask, k.yes_ask_size, k.ya], NO: [k.no_ask ?? (k.yes_bid != null ? 1 - k.yes_bid : null), k.yes_bid_size, k.na] };
    const pleg = { YES: [p.ask, p.ask_size, p.ya], NO: [p.bid != null ? 1 - p.bid : null, p.bid_size, p.na] };
    const ways = (WAYS[e.rel] || []).map(([ks, ps]) => ({ ks, ka: kleg[ks][0], kz: kleg[ks][1], kl: kleg[ks][2],
                                                          ps, pa: pleg[ps][0], pz: pleg[ps][1], pl: pleg[ps][2] }));
    const end = e.kend > e.pend ? e.kend : e.pend;
    const days = Math.max(1, Math.round((Date.parse(end) - Date.parse(today())) / 864e5));
    for (const w of ways) {
      if (!ok(w.ka) || !ok(w.pa) || !live(k.status) || e.pclosed) continue;
      w.kc = w.ka + D.taker * (e.mult || 1) * w.ka * (1 - w.ka);
      w.pc = w.pa + (e.fee || 0) * w.pa * (1 - w.pa);
      w.cost = w.kc + w.pc; w.tot = 1 / w.cost - 1; w.ann = w.tot * 365 / Math.max(days, D.min_days);
      w.size = w.kz != null && w.pz != null ? Math.min(w.kz, w.pz) : null;
      w.steps = w.kl && w.kl.length && w.pl && w.pl.length ? walk(e, w.kl, w.pl, days) : [];
    }
    const priced = ways.filter(w => w.cost != null).sort((a, b) => a.cost - b.cost);
    return { best: priced[0] || ways[0] || null, other: priced[1] || null };
  };
  let sortKey = 'ann', sortDir = -1, moved = new Map(), depthN = 5;
  const since = D.pairs.reduce((m, e) => e.first < m ? e.first : m, D.day);  // the page's first day: nothing is New then
  const tone = a => a >= 1 ? 'r3' : a >= 0.5 ? 'r2' : a >= D.min_ann ? 'r1' : 'r0';
  const relHow = e => ({ same: 'Same question on both: one leg pays $1, whichever way it goes.',
    wider: "Pays $1, or $2 if only Kalshi's wider YES comes true.",
    narrower: "Pays $1, or $2 if only Polymarket's wider YES comes true.",
    either: 'One of the two YES always comes true: pays $1, or $2 if both do.',
    exclusive: "The two YES can't both come true: pays $1, or $2 if neither does." })[e.rel] || '';
  const key = e => e.key || e.ticker;
  const leg = (side, ask, cost, size, unit) => ok(ask)
    ? `<b>${side} ${px(ask)}</b><div class="sub">${f3(cost ?? null)} with fee · ${qty(size)} ${unit}</div>`
    : `<b>${side}</b><div class="sub">nobody sells</div>`;
  const row = (e, i) => {
    const { best: w, other } = e.x, k = e.kq || {};
    const tags = [`<span class="tag" title="${esc(relHow(e))}">${esc(D.rel_text[e.rel] || e.rel)}</span>`];
    if (e.kind === 'related') tags.push('<span class="tag" title="Not the scan\'s twin of the Kalshi market: another Polymarket market on the same subject, whose rules the review compared with it">Related market</span>');
    if (e.held) tags.push('<span class="held" title="You hold both legs">Held</span>');
    if (e.rejected) tags.push(`<span class="tag warn" title="${esc(e.rejected)}">Rejected by the routine</span>`);
    else tags.push(e.checked ? '<span class="tag" title="The routine re-read both rule texts and confirmed how they compare">Checked</span>'
      : '<span class="tag" title="A research subagent compared the rules; the routine hasn\'t checked them: read both before trading">Reviewer only</span>');
    if (e.first === D.day && since < D.day) tags.push('<span class="tag new" title="Found in this morning\'s scan">New</span>');
    if (!live(k.status)) tags.push(`<span class="tag warn">Kalshi ${esc(k.status)}${k.result ? ' ' + esc(k.result) : ''}</span>`);
    if (e.pclosed) tags.push('<span class="tag warn">Polymarket closed</span>');
    if (e.seen < D.day) tags.push(`<span class="tag" title="The scan last matched this twin on ${esc(e.seen)}: its spread or prices may have left the scan's bars">Last seen ${esc(e.seen)}</span>`);
    const d = moved.get(key(e));
    const cost = w && w.cost != null
      ? `<b>${f3(w.cost)}</b>` + (d ? `<div class="sub ${d < 0 ? 'up' : 'down'}" title="Since the last prices">${d < 0 ? '▼' : '▲'} ${Math.abs(d * 100).toFixed(1)}¢</div>` : '')
        + (other ? `<div class="sub" title="Kalshi ${other.ks} + Polymarket ${other.ps}">other way ${f3(other.cost)}</div>` : '')
      : '<span class="sub">–</span>';
    const priced = w && w.cost != null;
    // Depth rows: the walk's next steps while a pair still costs under $1 to three decimals (steps of less than LOT
    // pairs are passed over, but count in the totals under them)
    const deep = priced && w.cost < 1 ? w.steps.slice(1).filter(s => s.n >= LOT && s.cost < 0.9995).slice(0, depthN) : [];
    const span = deep.length ? ` rowspan="${deep.length + 1}"` : '';
    const cls = [priced && w.tot >= D.min_tot && w.ann >= D.min_ann ? 'clear' : '', !priced || w.cost >= 1 ? 'dim' : '',
                 d ? 'moved' : '', deep.length ? 'deep' : ''].join(' ').trim();
    let prev = w && w.steps && w.steps[0];
    const more = deep.map((s, j) => {
      const r = `<tr class="depth${j === deep.length - 1 ? ' last' : ''}">
<td><span class="${prev && s.ka === prev.ka ? 'same' : ''}">${px(s.ka)}</span><div class="sub">${f3(s.kc)} with fee</div></td>
<td><span class="${prev && s.pa === prev.pa ? 'same' : ''}">${px(s.pa)}</span><div class="sub">${f3(s.pc)} with fee</div></td>
<td><b>${f3(s.cost)}</b><div class="sub" title="The average cost of every pair down to this row">avg ${f3(s.avg)}</div></td>
<td><b>${pct1(s.tot)}</b><div class="sub" title="What every pair down to this row makes, all together">avg ${pct1(1 / s.avg - 1)}</div></td>
<td class="${tone(s.ann)}"><b>${pct0(s.ann)}</b></td>
<td title="This row adds ${qty(s.n)}"><b>${qty(s.all)}</b><div class="sub" title="What every pair down to this row costs, fees in">$${Math.round(s.all * s.avg).toLocaleString('en-US')}</div></td>
</tr>`;
      prev = s;
      return r;
    }).join('');
    return `<tr class="${cls}">
<td class="n"${span}>${i}</td>
<td class="mkt"${span}><a href="${esc(e.kurl)}">${esc(e.kname)}</a> <span class="v">Kalshi</span><br>
<a href="${esc(e.purl)}">${esc(e.pname)}</a> <span class="v">Polymarket</span>
<div class="meta">${tags.join('')}</div>${e.why ? `<p class="why" title="${esc(e.why)}">${esc(e.why)}</p>` : ''}</td>
<td>${w ? leg(w.ks, w.ka, w.kc, w.kz, 'contracts') : '–'}</td>
<td>${w ? leg(w.ps, w.pa, w.pc, w.pz, 'shares') : '–'}</td>
<td>${cost}</td>
<td>${priced ? `<b>${pct1(w.tot)}</b>` : '–'}</td>
<td class="${priced ? tone(w.ann) : ''}">${priced ? `<b>${pct0(w.ann)}</b>` : '–'}</td>
<td>${priced && w.size != null ? `<b>${qty(w.size)}</b><div class="sub" title="What they cost, fees in">$${Math.round(w.size * w.cost).toLocaleString('en-US')}</div>` : '–'}</td>
</tr>${more}`;
  };
  const render = () => {
    for (const e of D.pairs) e.x = econ(e);
    const val = e => { const w = e.x.best; return w && w.cost != null ? w[sortKey] : null; };
    const rows = D.pairs.filter(e => !only.checked || (e.x.best && e.x.best.cost < 1));
    rows.sort((a, b) => {
      const x = val(a), y = val(b);
      if (x == null || y == null) return (x == null) - (y == null) || key(a).localeCompare(key(b));
      return (x - y) * sortDir || key(a).localeCompare(key(b));
    });
    tbody.innerHTML = rows.map((e, i) => row(e, i + 1)).join('') ||
      '<tr><td class="mkt" colspan="8">No pair costs under $1 at these prices.</td></tr>';
    const priced = D.pairs.filter(e => e.x.best && e.x.best.cost != null);
    const under = priced.filter(e => e.x.best.cost < 1).length;
    const clear = priced.filter(e => e.x.best.tot >= D.min_tot && e.x.best.ann >= D.min_ann).length;
    counts.innerHTML = `<b>${D.pairs.length}</b> pairs · <b>${under}</b> under $1 · <b>${clear}</b> make ${Math.round(D.min_tot * 100)}% and ${Math.round(D.min_ann * 100)}% a year`;
  };
  document.querySelectorAll('#pairs th[data-sort]').forEach(th => th.addEventListener('click', () => {
    const k = th.dataset.sort;
    sortDir = k === sortKey ? -sortDir : th.dataset.first === 'asc' ? 1 : -1;
    sortKey = k;
    document.querySelectorAll('#pairs th[data-sort]').forEach(h => {
      h.removeAttribute('aria-sort'); h.textContent = h.textContent.replace(/ [▾▴]$/, '');
    });
    th.setAttribute('aria-sort', sortDir > 0 ? 'ascending' : 'descending');
    th.textContent += sortDir > 0 ? ' ▴' : ' ▾';
    render();
  }));
  only.addEventListener('change', render);
  const depthSel = $('#pairs-depth');
  try { const v = localStorage.getItem('pairs-depth'); if (v != null && [...depthSel.options].some(o => o.value === v)) depthSel.value = v; } catch (_) {}
  depthN = +depthSel.value;
  depthSel.addEventListener('change', () => {
    depthN = +depthSel.value;
    try { localStorage.setItem('pairs-depth', depthSel.value); } catch (_) {}
    render();
  });
  const chunks = (a, n) => { const o = []; for (let i = 0; i < a.length; i += n) o.push(a.slice(i, i + n)); return o; };
  // Kalshi's /markets gives only each market's best level, so every market's order book (bids on each side, best
  // last) is read too: its best levels that hold LOT, and its asks a side (an ask is 1 − the other side's bid).
  const ktop = b => {
    const lv = l => (l || []).map(([p, s]) => [+p, +s]).filter(([p, s]) => p > 0 && s >= LOT).sort((x, z) => z[0] - x[0]);
    const y = lv(b.yes_dollars), n = lv(b.no_dollars), one = x => x ? +(1 - x[0]).toFixed(4) : null;
    const asks = l => l.slice(0, DEPTH).map(([p, s]) => [+(1 - p).toFixed(4), s]);
    return { yes_bid: y[0] ? y[0][0] : null, no_bid: n[0] ? n[0][0] : null, yes_ask: one(n[0]), no_ask: one(y[0]),
             yes_bid_size: y[0] ? y[0][1] : null, yes_ask_size: n[0] ? n[0][1] : null, ya: asks(n), na: asks(y) };
  };
  const kalshi = async () => {
    const held = Object.keys((D.book || {}).legs || {});  // the pairs you hold, for their P/L (PNL_JS)
    const parts = await Promise.all(chunks([...new Set(D.pairs.map(e => e.ticker).concat(held))], 50).map(async c => {
      const r = await fetch(`${D.proxy}?limit=100&tickers=${c.map(encodeURIComponent).join(',')}`, { cache: 'no-store' });
      if (!r.ok) throw new Error(`Kalshi answered ${r.status}`);
      return (await r.json()).markets || [];
    }));
    const out = new Map(parts.flat().map(m => [m.ticker, {
      yes_bid: num(m.yes_bid_dollars), yes_ask: num(m.yes_ask_dollars), no_bid: num(m.no_bid_dollars), no_ask: num(m.no_ask_dollars),
      yes_bid_size: num(m.yes_bid_size_fp), yes_ask_size: num(m.yes_ask_size_fp), status: m.status, result: m.result || '' }]));
    await Promise.all(chunks([...out.keys()], 50).map(async c => {
      try {
        const r = await fetch(`${D.proxy}/orderbooks?${c.map(t => 'tickers=' + encodeURIComponent(t)).join('&')}`, { cache: 'no-store' });
        if (!r.ok) return;
        for (const b of (await r.json()).orderbooks || []) if (out.has(b.ticker)) Object.assign(out.get(b.ticker), ktop(b.orderbook_fp || {}));
      } catch (_) { /* those keep Kalshi's own best level */ }
    }));
    return out;
  };
  const poly = async () => {
    const mine = Object.values((D.book || {}).legs || {}).flat().filter(l => l.v === 'p').map(l => l.id);  // your legs' own books
    const toks = [...new Set(D.pairs.map(e => e.tok).filter(Boolean).concat(mine))];
    const parts = await Promise.all(chunks(toks, 100).map(async c => {
      const r = await fetch('https://clob.polymarket.com/books', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                                                  body: JSON.stringify(c.map(t => ({ token_id: t }))) });
      if (!r.ok) throw new Error(`Polymarket answered ${r.status}`);
      return r.json();
    }));
    return new Map(parts.flat().map(b => {
      const bids = (b.bids || []).map(o => [+o.price, +o.size]).filter(o => o[1] >= LOT).sort((x, y) => y[0] - x[0]);
      const asks = (b.asks || []).map(o => [+o.price, +o.size]).filter(o => o[1] >= LOT).sort((x, y) => x[0] - y[0]);
      return [b.asset_id, { bid: bids.length ? bids[0][0] : null, bid_size: bids.length ? bids[0][1] : null,
                            ask: asks.length ? asks[0][0] : null, ask_size: asks.length ? asks[0][1] : null,
                            ya: asks.slice(0, DEPTH), na: bids.slice(0, DEPTH).map(([q, z]) => [+(1 - q).toFixed(4), z]) }];
    }));
  };
  const refresh = async () => {
    btn.disabled = true; btn.classList.add('busy'); btn.classList.remove('err'); lbl.textContent = 'Refreshing…';
    const before = new Map(D.pairs.map(e => [key(e), e.x && e.x.best && e.x.best.cost]));
    const [k, p] = await Promise.allSettled([kalshi(), poly()]);
    let nk = 0, np = 0;
    if (k.status === 'fulfilled') for (const e of D.pairs) { const q = k.value.get(e.ticker); if (q) { e.kq = q; nk++; } }
    if (p.status === 'fulfilled') for (const e of D.pairs) { const q = e.tok && p.value.get(e.tok); if (q) { e.pq = q; np++; } }
    if (window.pairsLive) window.pairsLive(k.status === 'fulfilled' ? k.value : null, p.status === 'fulfilled' ? p.value : null);
    moved = new Map();
    for (const e of D.pairs) {
      const a = before.get(key(e)), w = econ(e).best, b = w && w.cost;
      if (a != null && b != null && Math.abs(b - a) >= 5e-4) moved.set(key(e), b - a);
    }
    render();
    const t = new Date().toLocaleTimeString('en-GB', { timeZone: 'Europe/Copenhagen', hour: '2-digit', minute: '2-digit', second: '2-digit' });
    const errs = [k, p].filter(r => r.status === 'rejected').map(r => r.reason && r.reason.message || 'no answer');
    const ntok = D.pairs.filter(e => e.tok).length;
    stamp.textContent = `Live at ${t}: Kalshi ${nk}/${D.pairs.length}, Polymarket ${np}/${ntok} pairs` +
      (moved.size ? `, ${moved.size} moved` : '') + (errs.length ? ` (${errs.join('; ')}: those as before)` : '') + ` · built __BUILT__`;
    btn.disabled = false; btn.classList.remove('busy');
    if (errs.length === 2) { btn.classList.add('err'); lbl.textContent = 'Retry'; when.textContent = ''; }
    else { lbl.textContent = 'Refresh'; when.textContent = t.slice(0, 5); }
  };
  btn.addEventListener('click', refresh);
  render();
  refresh();
})();
</script>
</body></html>
'''


REFRESH_JS = r"""
(() => {
  const btn = document.getElementById('hunt-refresh');
  if (!btn) return;
  const APR = +btn.dataset.apr, MIN_DAYS = +btn.dataset.minDays, MAIN = +btn.dataset.main;
  const MIN_EDGE = +btn.dataset.minEdge, SELL_DEPTH = +btn.dataset.sellDepth;
  const px = x => x == null ? '–' : String(+x.toPrecision(3));
  const fv = x => x >= 0.95 || x <= 0.05 ? x.toFixed(3) : x.toFixed(2);
  const pct = x => (x < 0 ? '-' : '+') + Math.abs(Math.round(x * 100)).toLocaleString('en-US') + '%';
  const usd = x => '$' + Math.round(Math.abs(x)).toLocaleString('en-US');
  const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Copenhagen' }).format(new Date());
  const span = end => { const d = Math.max(Math.round((Date.parse(end) - Date.parse(today())) / 864e5), 1); return [d, d / 365]; };
  const perYear = (tot, days) => tot * 365 / Math.max(days, MIN_DAYS);
  const econ = (ask, fair, end, hold) => {
    const [days, yrs] = span(end), ret = fair / ask - 1;
    const bonus = hold ? APR * yrs * ((ask + fair) / 2) / ask : 0, tot = ret + bonus;
    return { bonus, tot, ann: perYear(tot, days) };
  };
  const holdEcon = (bid, fair, end, hold, size) => {
    const [days, yrs] = span(end), reward = hold ? APR * yrs * (bid + fair) / 2 : 0, tot = (fair + reward) / bid - 1;
    return { tot, bonus: reward / bid, ann: perYear(tot, days), edge: size * (fair + reward - bid), value: size * bid };
  };
  // a row's cell by its name; a position's hunt figures sit in the details row under it (tr.more)
  const cell = (tr, k) => {
    const c = tr.querySelector(`[data-k="${k}"]`), w = tr.nextElementSibling;
    return c || (w && w.classList.contains('more') ? w.querySelector(`[data-k="${k}"]`) : null);
  };
  const put = (td, html) => {  // flash the cell only when its number changed, not just its "was" line
    if (!td) return;
    const lead = () => (td.firstElementChild || td).textContent, old = lead();
    td.innerHTML = html;
    if (lead() !== old) { td.classList.remove('flash'); void td.offsetWidth; td.classList.add('flash'); }
  };
  const top = book => {
    const asks = (book.asks || []).map(o => [+o.price, +o.size]).sort((a, b) => a[0] - b[0]);
    const bids = (book.bids || []).map(o => [+o.price, +o.size]).sort((a, b) => b[0] - a[0]);
    const ask = asks.length ? asks[0][0] : null;
    const depth = ask == null ? 0 : Math.round(asks.filter(([p]) => p <= ask + 0.02 + 1e-9).reduce((s, [p, z]) => s + p * z, 0));
    return { ask, bid: bids.length ? bids[0][0] : null, bids, depth };
  };
  // Selling a held position, as sell_fill() and hold_econ() in hunt.py: the bids from the best one down to SELL_DEPTH
  // below it take what they can; { price: their average, sold: shares taken }, or null when none would.
  const sellAt = (b, size) => {
    if (!b.bid) return null;
    if (!(size > 0)) return { price: b.bid, sold: 0 };
    const floor = b.bids[0][0] - SELL_DEPTH - 1e-9;
    let left = size, cash = 0;
    for (const [p, s] of b.bids) {
      if (p < floor || left <= 1e-9) break;
      const t = Math.min(left, s); cash += t * p; left -= t;
    }
    return size - left > 1e-6 ? { price: cash / (size - left), sold: size - left } : null;
  };
  const was = (now, then, better) => {  // better(now, then) colours the line; null leaves it grey
    if (now == null || isNaN(then)) return '';
    if (Math.abs(now - then) < 1e-9) return '<div class="sub">unchanged</div>';
    return `<div class="sub${better ? (better(now, then) ? ' up' : ' down') : ''}">was ${px(then)}</div>`;
  };
  // a row's price, the other side of the book under it ("bid 0.86" under an ask), then its "was" line
  const quoteCell = (tr, k, now, then, better, none, other, name) => put(cell(tr, k), `<b>${px(now)}</b>` +
    `<div class="sub">${other ? `${name} ${px(other)}` : `no ${name}s`}</div>` +
    (now == null ? `<div class="sub down">${none}</div>` : was(now, then, better)));
  // The Rec column, as advice() in hunt.py: the positions' call for a held market, else the edge against the build.
  const pct1 = x => (x < 0 ? '-' : '+') + Math.abs(x * 100).toFixed(1) + '%';
  const holdCall = (bid, ask, fair, end, hold, built) => {  // built: the bid when the page was built, for the edge move
    const h = bid ? holdEcon(bid, fair, end, hold, 0) : null, e = ask ? econ(ask, fair, end, hold) : null;
    if (h && h.tot < -MIN_EDGE) return ['Edge reversed, sell', 'down', `${pct1(h.tot)} left`];
    if (h && h.tot <= 0) return ['Edge gone, reduce', 'warn', `${pct1(h.tot)} left`];
    const c = e && e.ann >= MAIN && e.tot >= MIN_EDGE ? ['Expand', 'up', `${pct(e.ann)}/yr at ask`]
      : ['Keep', 'ink', h ? `${pct1(h.tot)} left` : 'no bids'];
    const then = h && built ? holdEcon(built, fair, end, hold, 0) : null;
    if (then && Math.abs(h.tot - then.tot) >= 0.001) c[0] = `${h.tot > then.tot ? 'Bigger' : 'Smaller'} edge, ${c[0].toLowerCase()}`;
    return c;
  };
  const edgeCall = (then, now) => {
    if (now == null) return ['No sellers', 'down', ''];
    let a = pct(then), b = pct(now);
    if (a === b) { a = pct1(then); b = pct1(now); }
    const same = Math.abs(now - then) < 0.001;
    if (now <= 0) return ['Edge gone', 'warn', same ? '' : `${a} → ${b}`];
    if (same) return ['Same edge', 'flat', ''];
    return [now > then ? 'Bigger edge' : 'Smaller edge', now > then ? 'up' : 'down', `${a} → ${b}`];
  };
  // a position cell's sort value for SORT_JS (null sorts last); only cells built with one (the positions') get it
  const setV = (td, v) => { if (td && 'v' in td.dataset) td.dataset.v = v == null || !isFinite(v) ? '' : v; };
  const REC_RANK = { down: 0, warn: 1, ink: 2, up: 3 };  // REC_RANK in hunt.py: sell, reduce, keep, expand
  const putRec = (tr, call) => {
    put(cell(tr, 'Rec'), call
      ? `<b class="${call[1]}">${call[0]}</b>` + (call[2] ? `<div class="sub">${call[2]}</div>` : '')
      : '<span class="faint">–</span>');
    setV(cell(tr, 'Rec'), call ? REC_RANK[call[1]] : null);
  };
  // A position hedged on Kalshi (data-pair; pair_econ() in hunt.py): its Rec and hold-vs-sell figures are the pair's,
  // both legs sold now against the $1 a pair is sure to pay. The Kalshi leg keeps the build's sell price (Kalshi's API
  // refuses browser requests); this leg sells into the live bids. A Kalshi position hedging several Polymarket
  // positions is shared among them pro rata (x.pt: their shares in all, x.nl: how many). pairCall is pair_advice().
  const PAIR_ANN = +btn.dataset.pairAnn, PAIR_TOL = +btn.dataset.pairTol;
  const pairNow = (tr, b) => {
    const x = JSON.parse(tr.dataset.pair), size = +tr.dataset.size, pt = x.pt ?? size;
    const n = size * Math.min(1, x.kc / pt);  // the Kalshi contracts are shared among the Polymarket legs pro rata
    const unb = Math.abs(x.kc - pt) >= Math.max(1, PAIR_TOL * Math.max(x.kc, pt));
    const s = n > 0 ? sellAt(b, n) : null, sell = s && x.ks != null ? x.ks + s.price : null;
    const tot = sell ? 1 / sell - 1 : null, ann = sell ? perYear(tot, span(x.end)[0]) : null;
    return { x, size, pt, unb, sell, tot, ann, sold: s ? s.sold : 0 };
  };
  const pairCall = q => {
    const n = v => Math.round(v).toLocaleString('en-US');
    if (q.unb) return ['Pair unbalanced', 'down', `${n(q.x.kc)} on Kalshi, ${n(q.pt)} ` + (q.x.nl > 1 ? `on Polymarket (${q.x.nl} markets)` : 'here')];
    if (!q.sell) return ['Pair, hold', 'ink', `${pct1(q.x.lt)} locked`];
    if (q.tot <= 0 || q.ann < PAIR_ANN) return ['Pair converged, unwind', 'warn', `${pct1(q.tot)} left`];
    return ['Pair, hold', 'ink', `${pct1(q.tot)} left`];
  };
  const rec = (tr, b) => {
    const d = tr.dataset, fair = +d.fair, hold = d.hold === '1';
    if (d.pair && d.held === '1') return putRec(tr, pairCall(pairNow(tr, b)));
    if (d.fair === '') return putRec(tr, null);
    if (d.held === '1') {
      const s = sellAt(b, +d.size);  // a pick row has no data-size: it sells at its best bid
      return putRec(tr, holdCall(s && s.price, b.ask, fair, d.end, hold, parseFloat(d.sell || d.bid)));
    }
    const built = parseFloat(d.ask);
    if (isNaN(built)) return putRec(tr, null);
    putRec(tr, edgeCall(econ(built, fair, d.end, hold).tot, b.ask == null ? null : econ(b.ask, fair, d.end, hold).tot));
  };
  // A Picks or Slower picks row (row_html() in hunt.py) at the book now: Ask in cents with its "was" line, my fair value
  // under it (green above the ask) and the bid; Per yr with the return to resolution; Edge/σ (edge_sigma()); Depth; Rec.
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const byDate = end => {  // by_date() in hunt.py: "31 Dec", with the year when it is 300 days or more away
    const [y, m, d] = end.split('-').map(Number);
    return `${d} ${MON[m - 1]}` + ((Date.parse(end) - Date.parse(today())) / 864e5 >= 300 ? ` ${y}` : '');
  };
  const edgeSigma = (ask, fair) => {
    if (!ask || !(fair > 0 && fair < 1)) return null;
    const sd = Math.sqrt(fair * (1 - fair));
    return { z: (fair - ask) / sd, sd: sd / ask };
  };
  const pick = (tr, b) => {
    const fair = +tr.dataset.fair, hold = tr.dataset.hold === '1', then = parseFloat(tr.dataset.ask);
    const dash = '<span class="faint">–</span>', ask = cell(tr, 'Ask'), f = ask && ask.querySelector('.pm-fair');
    if (f && b.ask != null) {
      const d = fair - b.ask, w = tr.querySelector('.pmb .side');
      f.className = 'pm-fair ' + (Math.abs(d) < 5e-4 ? 'flat' : d > 0 ? 'up' : 'down');
      f.title = `My fair value for ${w ? w.textContent : 'our side'}: ${pmCents(fair)}, ${d >= 0 ? '+' : '−'}${Math.abs(d * 100).toFixed(1)}¢ against the ask`;
    }
    const moved = b.ask == null || isNaN(then) || Math.abs(b.ask - then) < 5e-4 ? ''
      : ` <span class="pm-was ${b.ask < then ? 'up' : 'down'}">was ${pmCents(then)}</span>`;
    put(ask, (b.ask == null ? '<b>–</b> <span class="pm-was down">no sellers now</span>' : `<b>${pmCents(b.ask)}</b>${moved}`) +
      (f ? f.outerHTML : '') + `<div class="pm-q">${b.bid ? `Bid ${pmCents(b.bid)}` : 'No bids'}</div>`);
    put(cell(tr, 'Depth'), '$' + b.depth.toLocaleString('en-US')); setV(cell(tr, 'Depth'), b.depth);
    rec(tr, b);
    const ret = cell(tr, 'Per yr'), es = cell(tr, 'Edge/σ');
    if (b.ask == null) {
      put(ret, '<b>–</b>'); ret.className = 'num ret r0'; setV(ret, null); put(es, dash); setV(es, null);
      return;
    }
    const e = econ(b.ask, fair, tr.dataset.end, hold);
    put(ret, `<b>${pct(e.ann)}</b><div class="sub">${pct(e.tot)} by <span class="by">${byDate(tr.dataset.end)}</span></div>` +
      (hold ? `<div class="sub gold">incl. +${(e.bonus * 100).toFixed(1)}% reward</div>` : ''));
    ret.className = 'num ret ' + (e.ann >= 1 ? 'r3' : e.ann >= 0.5 ? 'r2' : e.ann >= MAIN ? 'r1' : 'r0');
    setV(ret, e.ann);
    const q = edgeSigma(b.ask, fair);
    put(es, q ? `<b class="${q.z >= 0.4 ? 'up' : q.z < 0.2 ? 'down' : ''}">${q.z.toFixed(2)}</b>` +
                `<div class="sub">σ ${Math.round(q.sd * 100).toLocaleString('en-US')}% per $</div>` : dash);
    setV(es, q && q.z);
  };
  const held = (tr, b) => {  // an open position: what selling into the bids gives up
    const size = +tr.dataset.size, s = sellAt(b, size);
    pmBid(tr, b);
    quoteCell(tr, 'Bid', b.bid, parseFloat(tr.dataset.bid), (n, t) => n > t, 'no buyers now', b.ask, 'ask');
    if (s && size > 0 && (b.bid - s.price >= 0.005 || s.sold < size - 0.5)) {  // as held_row_html(): half a cent under the bid, or shares left
      const short = size - s.sold;
      cell(tr, 'Bid').insertAdjacentHTML('beforeend', `<div class="sub">sells at ${px(s.price)}</div>` +
        (short >= 0.5 ? `<div class="sub down">${Math.round(short).toLocaleString('en-US')} sh find no bid</div>` : ''));
    }
    rec(tr, b);
    const dash = '<span class="faint">–</span>';
    if (tr.dataset.pair) {  // the pair's figures, as held_row_html() writes them
      const q = pairNow(tr, b);
      if (!q.sell) {
        ['Hold vs sell', 'Per yr', '$ edge'].forEach(k => { put(cell(tr, k), dash); setV(cell(tr, k), null); });
        return;
      }
      const tone = q.tot < 0 ? 'down' : q.tot < 0.02 ? 'flat' : 'up', edge = q.sold * (1 - q.sell);
      put(cell(tr, 'Hold vs sell'), `<b class="${tone}">${q.tot < 0 ? '-' : '+'}${Math.abs(q.tot * 100).toFixed(1)}%</b><div class="sub">the pair</div>`);
      put(cell(tr, 'Per yr'), `<b class="${tone}">${pct(q.ann)}</b>`);
      put(cell(tr, '$ edge'), `<b class="${tone}">${edge >= 0 ? '+' : '−'}${usd(edge)}</b><div class="sub">on ${usd(q.sold * q.sell)}</div>`);
      setV(cell(tr, 'Hold vs sell'), q.tot); setV(cell(tr, 'Per yr'), q.ann); setV(cell(tr, '$ edge'), edge);
      return;
    }
    if (tr.dataset.fair === '' || !s) {
      ['Hold vs sell', 'Per yr', '$ edge'].forEach(k => { put(cell(tr, k), dash); setV(cell(tr, k), null); });
      return;
    }
    const h = holdEcon(s.price, +tr.dataset.fair, tr.dataset.end, tr.dataset.hold === '1', s.sold);
    const tone = h.tot < 0 ? 'down' : h.tot < 0.02 ? 'flat' : 'up';
    put(cell(tr, 'Hold vs sell'), `<b class="${tone}">${h.tot < 0 ? '-' : '+'}${Math.abs(h.tot * 100).toFixed(1)}%</b>` +
      (tr.dataset.hold === '1' ? `<div class="sub gold">incl. +${(h.bonus * 100).toFixed(1)}% reward</div>` : ''));
    put(cell(tr, 'Per yr'), `<b class="${tone}">${pct(h.ann)}</b>`);
    put(cell(tr, '$ edge'), +tr.dataset.size ? `<b class="${tone}">${h.edge >= 0 ? '+' : '−'}${usd(h.edge)}</b><div class="sub">on ${usd(h.value)}</div>` : dash);
    setV(cell(tr, 'Hold vs sell'), h.tot); setV(cell(tr, 'Per yr'), h.ann); setV(cell(tr, '$ edge'), +tr.dataset.size ? h.edge : null);
  };
  // The wallet's open positions now (token → shares and average price), or null when Polymarket doesn't answer.
  // The same filter as sync_positions() in hunt.py: not yet redeemable, priced strictly between 0 and 1.
  // Its .settled holds the ones whose market has settled (redeemable), with what a share pays: 1 won, 0 lost.
  const positions = async () => {
    if (!btn.dataset.wallet) return null;
    try {
      const r = await fetch(`https://data-api.polymarket.com/v2/positions?user=${btn.dataset.wallet}&limit=500&filter_amount=0.1`);
      if (!r.ok) return null;
      const data = (await r.json()).data || [];
      const own = x => ({ size: Math.round(x.current_size * 100) / 100, avg: +x.avg_price, cur: +x.current_price, value: +x.current_value });
      const open = new Map(data.filter(x => !x.redeemable && +x.current_price > 0 && +x.current_price < 1).map(x => [x.token_id, own(x)]));
      open.settled = new Map(data.filter(x => x.redeemable).map(x => [x.token_id, { ...own(x), paid: +x.current_price >= 0.5 ? 1 : 0 }]));
      return open;
    } catch (err) {
      return null;
    }
  };
  // The Positions list's face, as hunt.py's pm_cents()/pm_now() and refresh.py's value_cell() write it: the shares and
  // average under the name, Avg → Now with my fair value (green above the price now, red below), Traded, To win, and
  // Value with its P/L against shares × average, all from the wallet's positions now (Polymarket's own figures).
  const pmCents = x => { let c = Math.floor(x * 1000 + 0.5) / 10; if (x < 1 && c >= 100) c = 99.9; else if (x > 0 && c <= 0) c = 0.1;
    return (Number.isInteger(c) ? String(c) : c.toFixed(1)) + '¢'; };
  const pmUsd = x => '$' + Math.abs(x).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const face = (tr, p) => {
    const sh = cell(tr, 'Held');
    if (sh) sh.textContent = p ? `${p.size.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} shares` : 'sold';
    if (!p || !(p.avg > 0) || isNaN(p.cur)) return;
    const avg = tr.querySelector('.pmb-avg');
    if (avg) avg.textContent = pmCents(p.avg);
    const base = p.size * p.avg, value = isNaN(p.value) ? p.size * p.cur : p.value, pl = value - base;
    const f = tr.querySelector('.pm-fair'), fair = tr.dataset.fair;
    if (f && fair !== '' && !tr.dataset.pair) {
      const d = +fair - p.cur;
      f.className = 'pm-fair ' + (Math.abs(d) < 5e-4 ? 'flat' : d > 0 ? 'up' : 'down');
      f.title = `My fair value for ${tr.dataset.word || 'your side'}: ${pmCents(+fair)}, ${d >= 0 ? '+' : '−'}${Math.abs(d * 100).toFixed(1)}¢ against the price now`;
    }
    const now = cell(tr, 'Now'), bid = now && now.querySelector('.pm-bid');
    if (now) now.innerHTML = `${pmCents(p.avg)} <span class="to">→</span> <b>${pmCents(p.cur)}</b>${f ? f.outerHTML : ''}${bid ? bid.outerHTML : ''}`;
    put(cell(tr, 'Traded'), pmUsd(base)); setV(cell(tr, 'Traded'), base);
    put(cell(tr, 'To win'), pmUsd(p.size)); setV(cell(tr, 'To win'), p.size);
    const tone = Math.round(pl * 100) > 0 ? 'up' : Math.round(pl * 100) < 0 ? 'down' : 'flat';
    put(cell(tr, 'Value'), `<b>${pmUsd(value)}</b><div class="sub ${tone}">${pl >= -0.005 ? '+' : '-'}${pmUsd(pl)} ` +
                           `(${base ? Math.abs(pl / base * 100).toFixed(2) : '0.00'}%)</div>`);
    setV(cell(tr, 'Value'), value);
  };
  // under a red fair value (the price now above it), the best bid for your side, from the book now; none otherwise
  const pmBid = (tr, b) => {
    const now = cell(tr, 'Now'), f = now && now.querySelector('.pm-fair');
    if (!f) return;
    let el = now.querySelector('.pm-bid');
    if (!f.classList.contains('down') || b.bid == null) { if (el) el.remove(); return; }
    if (!el) {
      el = Object.assign(document.createElement('div'), { className: 'pm-bid', title: 'The best bid for your side now: what your first shares would sell at' });
      f.after(el);
    }
    el.innerHTML = `<span class="k">Bid</span> ${pmCents(b.bid)}`;
  };
  const markHeld = (tr, p) => {  // a row as the wallet holds it now: the "$36 @ 0.30" badge on a pick, the shares on a position
    tr.dataset.held = p ? '1' : '0';
    if (tr.dataset.size) {
      tr.dataset.size = p ? p.size : 0;
      face(tr, p);
      return;
    }
    const meta = tr.querySelector('.meta');
    let b = meta && meta.querySelector('.held');
    if (!p && b) b.remove();
    if (p && meta) {
      if (!b) {
        b = document.createElement('span');
        b.className = 'held';
        const at = meta.querySelector('.apr') || meta.querySelector('.pmb') || meta.querySelector('.side');
        if (at) at.after(b); else meta.prepend(b);
      }
      // what the shares cost and their average entry, as held_badge() writes it
      const ok = p.size > 0 && p.avg > 0;
      b.textContent = ok ? `$${Math.round(p.size * p.avg).toLocaleString('en-US')} @ ${fv(p.avg)}` : 'Held';
      b.title = ok ? `${Math.round(p.size).toLocaleString('en-US')} shares at an average ${p.avg.toFixed(3)}` : '';
    }
  };
  const noSeller = (li, b) => {
    const out = li.querySelector('.live');
    const bid = b.bid == null ? 'no bids' : `bid ${px(b.bid)}`;
    if (b.ask == null) { out.textContent = ` · still no sellers (${bid})`; return; }
    const e = econ(b.ask, +li.dataset.fair, li.dataset.end, li.dataset.hold === '1');
    out.textContent = ` · ask now ${px(b.ask)} (${bid}), ${pct(e.tot)} to resolution, ${pct(e.ann)} a year`;
  };
  // The card after a refresh: the prices that moved most since the morning build. Every refresh compares with the
  // build's quotes, not the refresh before, so a move adds up over the day.
  // It ships hidden in this section and belongs under the Profit/Loss card (under the summary if there is none).
  const box = document.getElementById('hunt-moves'), TOP = 10, T0 = +btn.dataset.builtTs || 0;
  const spot = document.getElementById('pnl') || document.getElementById('summary');
  if (box && spot) spot.after(box);
  // While the card shows, the top menu has a tab for it, after the tab of the card it sits under (NAV_JS lights it)
  const after = box && spot && document.querySelector(`.topnav .tabs a[href="#${spot.id}"]`);
  const tab = Object.assign(document.createElement('a'), { href: '#hunt-moves', textContent: 'Recent moves' });
  const showTab = on => { if (!after) return; if (!on) tab.remove(); else if (!tab.isConnected) after.after(tab); };
  const cph = o => new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Copenhagen', ...o });
  const sinceText = () => {  // "this morning's build at 07:15"; the day too when the page is older than today
    if (!T0) return `the page was built at ${btn.dataset.built}`;
    const day = cph({ dateStyle: 'short' });
    if (day.format(T0 * 1000) !== day.format(Date.now()))
      return `the build on ${cph({ weekday: 'short', day: 'numeric', month: 'short' }).format(T0 * 1000)} at ${btn.dataset.built}`;
    return +cph({ hour: '2-digit', hourCycle: 'h23' }).format(T0 * 1000) < 12
      ? `this morning's build at ${btn.dataset.built}` : `the page was built at ${btn.dataset.built}`;
  };
  const esc = s => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const num = s => s === '' || s == null || isNaN(+s) ? null : +s;
  const quote = el => {  // which price a row tracks (the bid on anything you hold), and what the build showed (none on a no-sellers line)
    const kind = el.tagName === 'TR' && el.dataset.held === '1' ? 'bid' : 'ask';
    return { kind, prev: el.tagName === 'LI' ? null : num(el.dataset[kind]) };
  };
  // A move's mini chart, drawn as the positions table's (spark() in refresh.py, whose HOVER_JS gives it the readout):
  // Polymarket's price from the build to now, the dashed line at its level at the build. It is green when that move
  // is good for you, as the change beside it: up on a position, down on a pick you'd buy.
  const SW = 112, SH = 30, SPAD = 3;
  const cents = p => (p * 100).toFixed(1).replace(/\.0$/, '') + '¢';
  const sparkSvg = (pts, kind) => {
    const ps = pts.map(p => p[1]), t0 = pts[0][0], t1 = pts[pts.length - 1][0], end = pts[pts.length - 1];
    let lo = Math.min(...ps), hi = Math.max(...ps);
    if (hi - lo < 0.01) { const mid = (hi + lo) / 2; lo = mid - 0.005; hi = mid + 0.005; }  // keep a flat line from filling the box
    const x = t => t1 > t0 ? (t - t0) / (t1 - t0) * SW : SW, y = p => SPAD + (hi - p) / (hi - lo) * (SH - 2 * SPAD);
    const dir = Math.round((end[1] - ps[0]) * 100), b = y(ps[0]).toFixed(1);
    const tone = !dir ? 'flat' : (kind === 'bid') === (dir > 0) ? 'up' : 'down';
    return `<svg class="spark ${tone}" viewBox="0 0 ${SW} ${SH}" width="${SW}" height="${SH}" role="img" ` +
           `aria-label="Price since the build, ${cents(lo)} to ${cents(hi)}" data-t="${pts.map(p => p[0]).join(' ')}" data-p="${ps.join(' ')}">` +
           `<line x1="0" x2="${SW}" y1="${b}" y2="${b}" class="base"/>` +
           `<polyline points="${pts.map(([t, p]) => `${x(t).toFixed(1)},${y(p).toFixed(1)}`).join(' ')}"/>` +
           `<circle cx="${x(end[0]).toFixed(1)}" cy="${y(end[1]).toFixed(1)}" r="2"/>` +
           `<g class="hover"><line y1="0" y2="${SH}"/><circle r="2.5"/></g></svg>`;
  };
  // [[t, price]] from the build to t1, as price_24h_ago() in refresh.py: the first point is the price at the build
  const history = async (token, t1) => {
    const fid = Math.max(1, Math.round((t1 - T0) / 6000));  // minutes per point: about 100 points however long since the build
    const r = await fetch(`https://clob.polymarket.com/prices-history?market=${token}&startTs=${T0 - 7200}&endTs=${t1}&fidelity=${fid}`);
    const h = r.ok ? (await r.json()).history || [] : [];
    if (!h.length) return null;
    const before = h.filter(p => p.t <= T0), start = before.length ? before[before.length - 1] : h[0];
    return [[T0, start.p], ...h.filter(p => p.t > T0).map(p => [p.t, p.p])];
  };
  let drawn = 0;  // the refresh whose charts may still land: a later one's list replaces the slots
  const drawCharts = shown => {
    if (!T0) return;
    const run = ++drawn, t1 = Math.floor(Date.now() / 1000);
    shown.forEach(async (m, i) => {
      let pts = null;
      try { pts = await history(m.token, t1); } catch (err) { /* the slot stays empty */ }
      const slot = box.querySelector(`#moves-list .mchart[data-i="${i}"]`);
      if (run !== drawn || !slot || !pts) return;
      if (m.mid != null) pts.push([t1, m.mid]);  // the book's midpoint now, as Polymarket prices it
      slot.innerHTML = sparkSvg(pts, m.kind);
      if (window.sparkHover) window.sparkHover(slot.firstChild);
    });
  };
  // Whether a market is decided, from its book alone: no buyers left and sellers at 0.1–0.2¢ (lost), or the reverse (won)
  const bookCall = b => b.bid == null && b.ask != null && b.ask <= 0.002 ? 0 : b.ask == null && b.bid != null && b.bid >= 0.998 ? 1 : null;
  // A move whose quote vanished or whose book reads as decided: did it settle, at 0 or 100? Polymarket's Gamma API says
  // whether a result is proposed to the oracle (UMA) or resolved; the price then says which side. Sets m.paid (1 won,
  // 0 lost) and m.state; a market with neither keeps "gone" unless its book reads as decided.
  const settle = async moves => {
    const ask = moves.filter(m => m.paid == null && (m.now == null || m.call != null));
    const info = new Map();
    for (let i = 0; i < ask.length; i += 20) {
      try {
        const q = ask.slice(i, i + 20).map(m => `clob_token_ids=${m.token}`).join('&');
        const r = await fetch(`https://gamma-api.polymarket.com/markets?${q}`);
        if (!r.ok) continue;
        for (const mk of await r.json()) {
          const ids = JSON.parse(mk.clobTokenIds || '[]'), ps = JSON.parse(mk.outcomePrices || '[]');
          const st = { resolved: 'settled', proposed: 'result proposed' }[mk.umaResolutionStatus] || null;
          ids.forEach((t, k) => info.set(t, { st, p: +ps[k] }));
        }
      } catch (err) { /* those moves fall back to their book */ }
    }
    for (const m of ask) {
      const g = info.get(m.token);
      if (g && g.st && !isNaN(g.p)) { m.paid = g.p >= 0.5 ? 1 : 0; m.state = g.st; }
      else if (m.call != null) { m.paid = m.call; m.state = 'no result yet'; }
    }
  };
  const showMoves = (moves, total) => {
    if (!box) return;
    const list = box.querySelector('#moves-list');
    // a settled or decided market first, then a quote that appeared or vanished, then the bigger move in cents
    moves.sort((a, b) => (b.paid != null) - (a.paid != null) || (b.d == null) - (a.d == null) || Math.abs(b.d || 0) - Math.abs(a.d || 0));
    const seenTok = new Set(), uniq = moves.filter(m => !seenTok.has(m.token) && seenTok.add(m.token));
    box.querySelector('#moves-since').textContent = `Since ${sinceText()}`;
    list.innerHTML = uniq.slice(0, TOP).map((m, i) => {
      // a decided market says how it ends for the pick's side: lost 0¢ or won 100¢, whether or not you hold it
      const tone = m.paid != null ? (m.paid ? 'up' : 'down') : m.good ? 'up' : 'down';
      const d = m.paid != null ? (m.paid ? 'won 100¢' : 'lost 0¢') : m.d == null ? (m.now == null ? 'gone' : 'new')
        : `${m.d > 0 ? '+' : '−'}${Math.abs(m.d * 100).toFixed(1).replace(/\.0$/, '')}¢`;
      // a position: what it cost and its average entry, e.g. "$309 @ 0.42"
      const held = m.own && m.own.size > 0 && m.own.avg > 0 ? `$${Math.round(m.own.size * m.own.avg).toLocaleString('en-US')} @ ${px(m.own.avg)}` : 'held';
      // which quote the change tracks shows in the prices line (in ink), so the line doesn't name it; a decided market
      // says whether it has settled instead of the Rec call
      const sub = [m.side, m.kind === 'bid' ? held : '', m.paid != null ? m.state : m.rec].filter(Boolean).join(' · ');
      // the market on Polymarket, in a new tab so the refreshed prices stay on screen
      return `<li><a href="${esc(m.href)}" target="_blank" rel="noopener">${esc(m.name)}</a>` +
             `<span class="chg">${px(m.prev)} → ${m.paid != null ? m.paid : px(m.now)}</span>` +
             `<span class="d ${tone}">${d}</span><div class="sub">${esc(sub)}</div><span class="mchart" data-i="${i}"></span>` +
             `<span class="prices">${['bid', 'ask'].map(k => k === m.kind ? `<b>${k} ${px(m[k])}</b>` : `${k} ${px(m[k])}`).join(' · ')} · ` +
             `${m.fair == null ? 'no fair value yet' : 'fair ' + fv(m.fair)}</span></li>`;  // fair as built, never recomputed
    }).join('');
    list.hidden = !uniq.length;
    let empty = box.querySelector('.moves-empty');
    if (!uniq.length && !empty) { empty = document.createElement('p'); empty.className = 'moves-empty'; list.after(empty); }
    if (empty) { empty.hidden = !!uniq.length; empty.textContent = 'No price has moved since the build.'; }
    box.querySelector('#moves-foot').textContent = uniq.length
      ? `${uniq.length} of ${total} prices moved since the build${uniq.length > TOP ? `; the ${TOP} biggest are shown` : ''}. ` +
        'Green is good for you: a cheaper ask, or a higher bid on a position. The chart is Polymarket\'s price since the build, ' +
        'the dashed line its level then. Bid and ask are the book now; fair is my estimate from the build, not redone.' +
        (uniq.slice(0, TOP).some(m => m.paid != null)
          ? ' Lost 0¢ or won 100¢: the market is decided for that side. Settled means Polymarket pays out (redeem it); ' +
            'result proposed means the result waits out its challenge window at Polymarket\'s oracle; no result yet means ' +
            'only the book says so (no buyers left and sellers at 0.1¢, or the reverse).' : '')
      : '';
    box.hidden = false; showTab(true);
    drawCharts(uniq.slice(0, TOP));
  };
  if (box) box.querySelector('#moves-close').addEventListener('click', () => { box.hidden = true; showTab(false); });
  const when = btn.querySelector('.when'), lbl = btn.querySelector('.lbl'), stamp = document.getElementById('hunt-asks-at');
  btn.addEventListener('click', async () => {
    const rows = [...document.querySelectorAll('#hunt-scope [data-token]')];
    const tokens = [...new Set(rows.map(r => r.dataset.token))];
    btn.disabled = true; btn.classList.add('busy'); btn.classList.remove('err'); lbl.textContent = 'Refreshing…';
    try {
      const chunks = [];
      for (let i = 0; i < tokens.length; i += 100) chunks.push(tokens.slice(i, i + 100));
      const [books, pos] = await Promise.all([Promise.all(chunks.map(async c => {
        const r = await fetch('https://clob.polymarket.com/books', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                                                    body: JSON.stringify(c.map(t => ({ token_id: t }))) });
        if (!r.ok) throw new Error(`Polymarket answered ${r.status}`);
        return r.json();
      })).then(x => x.flat()), positions()]);
      const by = new Map(books.map(b => [b.asset_id, top(b)]));
      const moves = [];
      for (const el of rows) {
        // a settled market you hold (redeemable, its book closed) stays held until you redeem it
        const done = pos && pos.settled.get(el.dataset.token);
        if (pos && el.tagName === 'TR') markHeld(el, pos.get(el.dataset.token) || done);  // bought or sold since the build
        const b = by.get(el.dataset.token) || (done ? { bid: null, ask: null } : null);
        if (!b) continue;
        const { kind, prev } = quote(el), now = b[kind] || null;
        if (!done) { if (el.tagName === 'LI') noSeller(el, b); else if (el.dataset.size) held(el, b); else pick(el, b); }
        if (prev == null && now == null && !done) continue;
        const d = prev == null || now == null ? null : now - prev;
        if (d != null && Math.abs(d) < 5e-4) continue;
        const up = d == null ? now != null : d > 0;  // the quote rose, or one appeared
        const a = el.querySelector('a'), side = el.querySelector('.side'), tr = el.tagName === 'TR';
        const call = tr && cell(el, 'Rec') && cell(el, 'Rec').querySelector('b');
        const fair = num(el.dataset.fair);
        // shares and average entry: the wallet now, else the build's (a position row's data-size/data-avg)
        const own = kind !== 'bid' ? null : (pos && pos.get(el.dataset.token)) || done || { size: num(el.dataset.size), avg: num(el.dataset.avg) };
        // the chart's last point: the book's midpoint, which Polymarket shows as the price while the spread is 10¢ or less
        const mid = b.bid && b.ask && b.ask - b.bid <= 0.1 + 1e-9 ? (b.bid + b.ask) / 2 : null;
        moves.push({ token: el.dataset.token, kind, prev, now, d, good: kind === 'bid' ? up : d == null ? up : !up,
                     fair, own, mid, bid: b.bid || null, ask: b.ask || null, href: a ? a.getAttribute('href') : '#',
                     name: a ? a.textContent : '', side: side ? side.textContent : '',
                     rec: call ? call.textContent : '', call: bookCall(b),
                     ...(done ? { paid: done.paid, state: 'settled' } : {}) });
      }
      const t = new Date().toLocaleTimeString('en-GB', { timeZone: 'Europe/Copenhagen', hour: '2-digit', minute: '2-digit', second: '2-digit' });
      await settle(moves);
      showMoves(moves, by.size);
      document.dispatchEvent(new CustomEvent('hunt:refreshed'));  // SORT_JS re-sorts the positions at the new figures
      when.textContent = t.slice(0, 5);
      // a pair's Polymarket legs (data-paired) are on the pairs page, not in the hunt
      const known = new Set(tokens), paired = new Set((btn.dataset.paired || '').split(',').filter(Boolean));
      const inPairs = pos ? [...pos.keys()].filter(k => paired.has(k)).length : 0;
      const outside = pos ? [...pos.keys()].filter(k => !known.has(k) && !paired.has(k)).length : 0;
      const posNote = !pos ? 'positions unavailable' : `${pos.size - inPairs} positions` + (inPairs ? ` and ${inPairs} pair legs` : '') +
        (outside ? `, ${outside} not in the hunt until the next build` : '');
      stamp.textContent = `Live prices at ${t} (page built ${btn.dataset.built}, ${by.size} of ${tokens.length} books, ${posNote})`;
      lbl.textContent = 'Refresh';
    } catch (err) {
      btn.classList.add('err'); lbl.textContent = 'Retry'; when.textContent = '';
      stamp.textContent = `Couldn't refresh the prices: ${err.message}`;
    } finally {
      btn.disabled = false; btn.classList.remove('busy');
    }
  });
})();
"""


# The positions table's sortable heads: a click sorts by that column's cells' data-v (first click in the head's
# data-first direction, the next one reversed), cells without a value last and ties in the build's order (data-i).
# The # column counts the rows as shown. A refresh (REFRESH_JS's 'hunt:refreshed') re-sorts at the new figures.
# The Resolved cards' price charts: a crosshair on the nearest point under the pointer, with its time, price and my fair
# value then. The page is static; nothing is fetched.
GRAVE_JS = r"""
document.querySelectorAll('#hunt-resolved .spark').forEach(el => {
  const pts = el.dataset.pts.split(' ').map(s => s.split(',').map(Number));
  const fair = el.dataset.fair.split(' ').filter(Boolean).map(s => { const [t, f] = s.split(','); return [+t, f === '' ? null : +f]; });
  const x0 = +el.dataset.x0, x1 = +el.dataset.x1, lo = +el.dataset.lo, hi = +el.dataset.hi;
  const [cx, cd, tip] = ['cx', 'cd', 'tip'].map(c => { const s = document.createElement('span'); s.className = c; el.append(s); return s; });
  const fmt = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Copenhagen' });
  const show = e => {
    const r = el.getBoundingClientRect(), t = x0 + (x1 - x0) * Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1);
    let best = pts[0], f = null;
    for (const p of pts) if (Math.abs(p[0] - t) < Math.abs(best[0] - t)) best = p;
    for (const [ft, fv] of fair) if (ft <= best[0]) f = fv;
    const x = (best[0] - x0) / (x1 - x0) * 100;
    cx.style.left = cd.style.left = x + '%';
    cd.style.top = (hi - best[1]) / (hi - lo) * 100 + '%';
    tip.textContent = fmt.format(best[0] * 1000) + ' · ' + best[1].toFixed(3) + (f == null ? '' : ' · fair ' + f.toFixed(f >= 0.95 || f <= 0.05 ? 3 : 2));
    tip.style.left = Math.min(Math.max(x, 18), 82) + '%';
    el.classList.add('on');
  };
  el.addEventListener('pointermove', show);
  el.addEventListener('pointerdown', show);
  el.addEventListener('pointerleave', () => el.classList.remove('on'));
});
"""


SORT_JS = r"""
(() => {
  // Every Polymarket-style list (table.pm): Positions, Picks and Slower picks. A sortable head sorts its rows by the
  // cells' data-v; a click on a row opens the details row under it (tr.more). The Rec filter is the Positions list's.
  const setup = table => {
    const body = table.tBodies[0], heads = [...table.querySelectorAll('th[data-sort]')];
    const start = heads.find(th => th.getAttribute('aria-sort') !== 'none');
    let by = start ? start.dataset.sort : null, dir = start && start.getAttribute('aria-sort') === 'descending' ? -1 : 1;
    const val = (tr, k) => {
      const td = tr.querySelector(`td[data-k="${k}"]`), v = td ? td.dataset.v : '';
      return v === '' || v == null || isNaN(+v) ? null : +v;
    };
    // the Rec filter: the calls shown, as the Rec cells' data-v (REC_RANK) or 'none' for a position not valued yet
    const chips = table.id === 'hunt-held-table' ? [...document.querySelectorAll('#hunt-rec-filter button[data-rec]')] : [];
    const show = new Set();
    const rec = tr => { const v = val(tr, 'Rec'); return v == null ? 'none' : String(v); };
    // the row under a position or pick (tr.more: my reasoning, "Why it moved") goes and hides with it
    const moved = new Map();
    body.querySelectorAll('tr.more').forEach(w => { if (w.previousElementSibling) moved.set(w.previousElementSibling, w); });
    const positions = () => [...body.rows].filter(tr => !tr.classList.contains('more'));
    const apply = () => {
      if (by) {
        const rows = positions().map(tr => [tr, val(tr, by), +tr.dataset.i]);
        rows.sort((a, b) => (a[1] == null) - (b[1] == null) || (a[1] == null ? 0 : (a[1] - b[1]) * dir) || a[2] - b[2]);
        rows.forEach(([tr]) => { body.append(tr); if (moved.has(tr)) body.append(moved.get(tr)); });
        heads.forEach(th => th.setAttribute('aria-sort', th.dataset.sort !== by ? 'none' : dir > 0 ? 'ascending' : 'descending'));
      }
      // a refresh can change a call, so the counts and the rows shown are redone every time
      const counts = {}, all = positions();
      let n = 0, last = null;
      for (const tr of all) {
        const k = rec(tr), on = !show.size || show.has(k), w = moved.get(tr);
        counts[k] = (counts[k] || 0) + 1;
        tr.hidden = !on;
        if (w) { w.hidden = !on || !tr.classList.contains('open'); w.classList.remove('end'); }
        tr.classList.remove('end');
        if (on) { const c = tr.querySelector('td.n'); ++n; if (c) c.textContent = n; last = w && !w.hidden ? w : tr; }
        // every other row shown sits in a filled pill, as on Polymarket's list; its details row with it
        tr.classList.toggle('alt', on && n % 2 === 1);
        if (w) w.classList.toggle('alt', on && n % 2 === 1);
      }
      if (last) last.classList.add('end');
      chips.forEach(b => {
        const k = b.dataset.rec, c = k ? counts[k] || 0 : all.length;
        b.querySelector('.c').textContent = c;
        b.setAttribute('aria-pressed', k ? show.has(k) : !show.size);
        b.disabled = !!k && !c && !show.has(k);
      });
    };
    heads.forEach(th => th.querySelector('button').addEventListener('click', () => {
      const k = th.dataset.sort;
      dir = k === by ? -dir : th.dataset.first === 'asc' ? 1 : -1;
      by = k;
      apply();
    }));
    // a chip toggles its call (pressing several shows them together); All shows every row again
    chips.forEach(b => b.addEventListener('click', () => {
      const k = b.dataset.rec;
      if (!k) show.clear(); else if (!show.delete(k)) show.add(k);
      apply();
    }));
    // a click on a row (not on its link) opens its details row: the hunt's figures, my reasoning, why it moved
    const open = (tr, on) => {
      const w = moved.get(tr);
      if (!w) return;
      tr.classList.toggle('open', on);
      w.hidden = !on || tr.hidden;
      const x = tr.querySelector('.pm-x');
      if (x) x.setAttribute('aria-expanded', on);
    };
    body.addEventListener('click', e => {
      const tr = e.target.closest('tr[data-token]');
      if (!tr || !moved.has(tr) || e.target.closest('a, input, label')) return;
      if (!e.target.closest('.pm-x') && String(getSelection()).length) return;  // selecting text, not opening
      open(tr, !tr.classList.contains('open'));
    });
    document.addEventListener('hunt:refreshed', apply);
    apply();  // the opening order: Positions from the cells refresh.py filled in (Value, largest first); Picks as built
  };
  document.querySelectorAll('#hunt-scope table.pm').forEach(setup);
})();
"""


# ---------------------------------------------------------------- cli

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('pull'); s.add_argument('--fresh', action='store_true'); s.set_defaults(f=cmd_pull)
    sub.add_parser('scan').set_defaults(f=cmd_scan)
    sub.add_parser('list').set_defaults(f=cmd_list)
    s = sub.add_parser('show'); s.add_argument('id'); s.set_defaults(f=cmd_show)
    s = sub.add_parser('peek'); s.add_argument('event'); s.set_defaults(f=cmd_peek)
    s = sub.add_parser('set'); s.add_argument('id'); s.add_argument('--fair', type=float); s.add_argument('--why')
    s.add_argument('--name'); s.add_argument('--tag'); s.set_defaults(f=cmd_set)
    s = sub.add_parser('drop'); s.add_argument('id'); s.add_argument('--reason', required=True); s.set_defaults(f=cmd_drop)
    s = sub.add_parser('add'); s.add_argument('event'); s.add_argument('question')
    s.add_argument('--side', choices=['YES', 'NO'], default='NO'); s.add_argument('--fair', type=float, required=True)
    s.add_argument('--why', required=True); s.add_argument('--name'); s.add_argument('--tag'); s.add_argument('--end')
    s.set_defaults(f=cmd_add)
    s = sub.add_parser('note'); s.add_argument('text'); s.set_defaults(f=cmd_note)
    sub.add_parser('ingest').set_defaults(f=cmd_ingest)
    sub.add_parser('verify').set_defaults(f=cmd_verify)
    sub.add_parser('smart').set_defaults(f=cmd_smart)
    s = sub.add_parser('kpeek'); s.add_argument('ticker'); s.add_argument('--pid'); s.set_defaults(f=cmd_kpeek)
    s = sub.add_parser('kset'); s.add_argument('ticker'); s.add_argument('--fair', type=float); s.add_argument('--why')
    s.add_argument('--pid', help="a related Polymarket market's id: check (or --reject) that pair's rules")
    s.add_argument('--twin', '--rel', dest='twin', choices=TWIN_RELS); s.add_argument('--reject'); s.set_defaults(f=cmd_kset)
    s = sub.add_parser('kcheck'); s.add_argument('--gap', type=float, default=PAIR_CHECK_GAP)
    s.add_argument('--max', type=int, default=PAIR_CHECK_MAX); s.set_defaults(f=cmd_kcheck)
    s = sub.add_parser('pair'); s.add_argument('ticker'); s.add_argument('pid', nargs='?')
    s.add_argument('--rel', choices=tuple(PAIR_WAYS)); s.add_argument('--why'); s.add_argument('--drop', action='store_true')
    s.set_defaults(f=cmd_pair)
    sub.add_parser('build').set_defaults(f=cmd_build)
    a = ap.parse_args()
    for k in ('fair',):
        v = getattr(a, k, None)
        if v is not None and not 0 < v < 1:
            sys.exit('--fair must be a probability between 0 and 1')
    a.f(a)


if __name__ == '__main__':
    main()
