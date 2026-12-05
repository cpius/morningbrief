# Morning brief

Daily dashboard for the Polymarket wallet `0x9d4a9ff98bdce01ff8081362f676749db0c85887` (mdorup),
plus a Copenhagen weather line, a Saturn observing forecast for the east balcony, and the mispricing hunt.
Live at https://morningbrief.dorup.dk (Vercel project `nothing-ever-happens-book`, team `oxean-x`).

- `python3 refresh.py` fetches Polymarket positions/activity/prices and Open-Meteo forecasts, then writes
  `portfolio.html` and `site/index.html`. It uses only the standard library. The page is the summary, the
  Profit/Loss card, the Positions table and the Mispricing hunt (if `hunt/hunt.py build` ran today, both from
  `hunt/work/section.html`), the weather and positions closed in the last 24h, with a link to the run log at the foot.
  Since 28 Nov 2026 the hunt's positions table (Hold vs sell until then) is the page's only one: `fill_positions()`
  puts this script's Value (value at the mid, P/L, cost), 24h (change net of trades, chart, move) and "Why it moved"
  notes into it, and the totals in its footer, where `hunt.py` left `data-pos` cells and `<!--pos:...-->` comments.
  The page's own table (`own_table`) shows only on a day the hunt didn't build.
  A menu between the header and the summary (`top_menu()`) has a tab per main section, the hunt's main parts among them
  (from `hunt/work/nav.json`; the main list is "Picks" in its tab and heading), and the page's Refresh button (the hunt's). Slower, Dropped,
  Weather and Closed have no tab. It sticks to the top of the window, and `NAV_JS` lights the tab of the section being
  read: in a part without one, the tab of the part around it (Hunt), or none. Every part of the page shares one column, up to 1304px wide.
  Trades and the biggest movers are printed (`trade:` and `mover:` lines) for the routine's summary, not shown.
- Pairs left out (2026-12-05, Mads's request): a Polymarket position that is or was a leg of a cross-venue pair
  (`st['paired']`, below) is not in the brief's positions, summary totals, 24h change or Profit/Loss line.
  `load_paired()` reads the tokens from `hunt/work/state.json`; `trade:` lines for them end "(pair leg: on the pairs
  page)". The pairs page has them with their Kalshi legs and the pairs' own P/L.
- Sell value (2026-11-20): Value and the P/L follow Polymarket and price positions at the mid, which on a thin book
  can sit far above any buyer. So the summary's **Sell now** and the Positions table's footer (or, without the hunt, the page's own table's Sell now column) show what
  selling each whole position now would bring: `sell_fill()` takes the bids from the best one down to `SELL_DEPTH`
  (5¢) below it, best first. Under the cash: the average price and what it gives up against the mid, then the shares
  no bid that close takes (with their value at the mid). Those shares count as unsold, not as worth the stray low bids
  further down. The order books are fetched once per build (`book_bids()`); the brief's Refresh doesn't redo this column.
- `pnl.py` builds the Profit/Loss card under the summary: the line polymarket.com plots (`trade_pnl` from
  `/v2/user-pnl`) for 1D, 1W, 1M, 1Y, YTD and ALL, with each period's largest swings numbered on the chart and
  listed below with the positions that drove them. A swing ends where the line reverses (`SWING`) or holds flat for a
  while (`QUIET`), so a day that climbs in steps gets a note per step. The drivers are rebuilt from the wallet's fills and `/v2/prices-history`,
  the marks the P/L snapshots use. `python3 pnl.py` prints the swings; if the API fails, the brief builds without the card.
  The top menu's Refresh redoes `build()` in the browser (a JavaScript copy in `pnl.py`'s `JS`, fed the same
  constants, rules and labels through `#pnl-cfg`), so a change to the Python build needs the same change there.
  The pairs' Polymarket legs (`exclude`, also in `#pnl-cfg`) are taken out of the line: `without_pairs()` subtracts
  their rebuilt P/L (`Book.paired()`) at the hour each value was recorded, and `Book.total()` and `drivers()` leave
  them out of the estimate, the filled gaps and the swings. The card's head says "Pairs left out →" (to `/pairs/`), or
  "Pairs included" when the rebuild failed and the line still has them.
  The card has no button of its own; a line in its head shows the redraw's progress. The API records a new P/L value only every few hours
  (often 5–13 h apart). Once the last one is `STALE` (3 h) old, the line carries on as a dashed estimate to now:
  that value, moved hour by hour by what every position has done since (`Book.total()`, the same fills and prices
  as the swings). The headline reads "as of" the last value with "≈ … now" beside it, and a last note lists the
  positions that moved most since, either way (`TAIL_DRIVERS`). Against Polymarket's own steps on 1–15 Nov the
  estimate was off by $8 typically and $32 at most, with no drift. If the positions can't be rebuilt, the tail is
  the last value held flat ("No update from Polymarket since …"). Price histories are fetched `WORKERS` (8) at once.
  Between two recorded values the line is filled in the same way over the last month (`FINE`, as far back as the
  half-hourly prices go): `filled_gaps()` follows `Book.total()` from the earlier value and spreads what it misses at
  the later one evenly across the gap, so the line still meets every value Polymarket recorded. Before this, the line
  held each value flat until the hour before the next, and on 30 Nov a $180 swing between 03:00 and 10:00 showed as a
  flat line. A gap where the rebuild misses by more than `FILL_MISS` ($40, or 25% of its own range) keeps the flat
  line: a snapshot can itself be off (23 Nov 11:00 recorded −$298 against −$63 rebuilt). Filled points come every
  30 min on 1D, hourly on 1W and 6-hourly on 1M (`FILL_STEPS`, `FILL_POINTS`), and the hover says "from prices,
  between updates" inside a filled gap. A period that opens inside a filled gap is measured from the filled value, so
  its headline can differ from polymarket.com's, which counts from the last value recorded before the window opens.
  The chart's callouts use the short names in `labels.json` (market question without its deadline → name, e.g.
  "Supreme Court vacancy"). A market missing from it gets a rule-made name and a `pnl: callout ... was made by rule`
  line in the output; add an entry to fix a clumsy one.
- `research.json` holds "Why it moved" notes, keyed by asset id. The script prints `research MISSING: ...` for
  each position that moved at least 2¢ or $10 without a note for the current 24h window.
- `python3 deploy.py` first brings the live deep dives into `site/deep/` and links them from the brief (see "Deep
  dives"), then posts everything under `site/` to the Vercel API as a production deployment
  (`--preview` for a preview). It sends no token: the cloud environment's "Vercel API Token" credential adds the
  Authorization header for api.vercel.com. To test locally, pipe `python3 deploy.py --preview --body-only` into
  `vercel api "/v13/deployments?teamId=team_45ZNkd6F5HMXNUu6jGjrKr44" -X POST --input -`.
- A daily Claude Code cloud routine (environment `morningbrief`) runs the script, researches the missing movers,
  updates the hunt's book, reruns the script and deploys. It then runs the hunt's full review (below), which takes
  a few hours, and builds and deploys again, so a slow or failed review never holds up the brief.

## Deep dives (`deep.py`, `/deep/`)

An hourly cloud routine ("Hourly deep dives", Fable 5.2 at extra effort, same `morningbrief` environment) looks at the
wallet and writes a deep dive on up to 3 events, each published as a sub-page of the brief at `/deep/<event slug>/`.
Most hours nothing qualifies and the run ends without deploying.

    python3 deep.py candidates          # rank the wallet's events; ELIGIBLE ones may get a deep dive now
    python3 deep.py show <event slug>   # rules, books, the wallet's markets, the last deep dive
    python3 deep.py add <event slug> --title .. --verdict .. --body <html fragment> --fair <asset>=<p> --picked ..
    python3 deep.py publish             # the live site as it is plus this run's deep dives, deployed (--preview)

An event is eligible when all three hold (the constants at the top of `deep.py`):

- **The price changed significantly**: a market the wallet holds in it moved 2¢ in 24h, or 15% of its distance to the
  nearer end (97¢ → 95.5¢ counts; a tick doesn't).
- **It moved the 24h P/L**: the event's trade-adjusted 24h change (the brief's own sum) is at least $20 and 5% of the
  day's gross swing, the sum of every event's |24h change|.
- **No recent deep dive at this price**: none in the last 3 days written with every held market within that same
  distance of where it is now. Within 6 hours of a dive only a 5¢ move since earns another.

`candidates` prints the eligible events, biggest 24h effect first, with each market's book and 24h volume (a midpoint
can move on a wide book without a trade; the routine is told to pass those over). The agent picks, researches and
writes the body; `add` wraps it in the page (headline, verdict, the position with its prices, fair value and hold vs
sell when the dive was written, what it replaces) and strips scripts, images and anything else that loads or runs.

Like the hunt's book and the run log, the deep dives live in the deployment: `site/deep/index.json` holds the latest
dive per event (when, the prices then, verdict, fair values) and `site/deep/<event>/index.html` the page. A new dive of
an event replaces the old one; the others stay until they are replaced too.

- `deep.sync()` brings the live dives into `site/deep/` (the newer dive of an event wins) and `link_brief()` puts a
  "Deep dive 19 Nov 14:05 · at 32.5¢ · fair 30¢" chip on each covered position row (the dive's own fair value, which
  the hunt book takes at its next `pull`), a "Deep dives" list above the page's footer
  and a tab for it at the end of the top menu. It takes out what it put in before, so it can run on its own output.
  The list carries a small script: the page's Refresh button also re-reads the live `deep/index.json` and redraws the
  list, the tab's count and the chips, so a dive published after the page was loaded shows (tagged "new") without a
  reload.
  `deploy.py` runs it before every deploy, so the morning routine's deploys keep the dives and their links without
  refresh.py knowing about them. If the live dives can't be read and there is no local copy, the deploy stops rather
  than wipe them (the next one, minutes later in the morning run, tries again).
- `publish` doesn't rebuild the brief (that would drop the morning's "Why it moved" notes). It makes `site/` the
  production deployment file for file (the Vercel file list, each file checked against its sha1), syncs and links as
  above, checks that nobody deployed meanwhile, and deploys. `DEEP_VERCEL_CLI=1` sends the API calls through the local
  `vercel` CLI for testing; use it with `--preview`.

## Run log (`runlog.py`, `/log/`)

Each routine run is logged and published at https://morningbrief.dorup.dk/log/ (linked at the foot of the brief).
For every stage it records who ran it (a script, the main agent or research subagents), the model and effort level,
start time, time spent, exit code, counts and notes, plus the start and end of a script's output. For every subagent
it records model, effort, time, tokens, tool uses, web searches and the markets it wrote. The account's weekly and
5-hour Claude plan usage is read at the start, at every stage boundary and at the end, so the page shows how much of
the weekly plan was left at each point and what each stage used.

    python3 runlog.py start --model claude-opus-5-5 --effort xhigh
    python3 runlog.py run refresh "Refresh brief" -- python3 refresh.py    # times a script; output passes through
    python3 runlog.py begin research "Why it moved research"             # a stage the agent does itself ...
    python3 runlog.py end research --metric missing=15 --note "..."       # ... and its end
    python3 runlog.py jobs review --model claude-opus-5-5 --effort high < lines   # one line per subagent
    python3 runlog.py note|metric|finish|usage ...

- Data: `site/log/index.json` (one summary per run, last 180) and `site/log/runs/<id>.json` (full log, last 30); the
  page `site/log/index.html` is copied from `runlog.html` and renders them in the browser. Like the hunt's book, the
  history lives in the deployment: `start` pulls the live log back before the run adds to it.
- Plan usage: cloud sessions sign Claude Code in through the platform and have no token a script can use, so the
  `morningbrief` environment keeps one as the secret variable `RUNLOG_OAUTH_TOKEN`, a long-lived token from
  `claude setup-token` (valid for a year; renew it before it runs out). That kind of token may only run the model, so
  each reading makes one tiny Haiku request through Claude Code with it and takes the weekly (and, when reported,
  5-hour) utilization from Claude Code's rate-limit report. Locally, a full sign-in (`CLAUDE_CODE_OAUTH_TOKEN` or
  `~/.claude/.credentials.json`) reads the usage endpoint instead. Without either, each reading records why and the
  page says usage was unavailable. `RUNLOG_USAGE_FILE=<json>` feeds fixed readings for testing. Readings within 30
  seconds of each other are shared.
- The effort level is read from the session's `CLAUDE_EFFORT` variable when it is set, else from `--effort`; the model
  comes from `--model`, so keep those flags in the routine prompt in step with the routine's settings.
- While a run is going, the routine also redeploys after each group of 10 review subagents, and the page re-reads the
  log every minute, so /log/ follows the run with a lag of minutes rather than hours.
- Logging never stops a run: each command catches its own errors and `run` always runs (and exits with) the command.
  Working files go to `.runlog/` (ignored).

## Mispricing hunt (`hunt/`)

A book of Polymarket picks, mostly "nothing ever happens" NO bets on politics and geopolitics, each with a fair
value and a one-line reason. Every morning it is repriced against the live order books and published as the brief's
Mispricing hunt section (https://morningbrief.dorup.dk/#hunt). It was a page of its own at `/hunt/` until 12 Nov 2026;
that address now forwards to the section.
Return is fair ÷ ask − 1 held to resolution, plus Polymarket's 3.25% APR holding reward on markets that pay it
(Gamma flag `holdingRewardsEnabled`; those rows get a gold badge). The book is ranked by that return as a yearly rate,
return × 365 / days (simple, with days counted as at least 14), so a small edge that resolves in weeks beats a big one
that takes years. The main list is 30% a year and up, the appendix 10–30%. Picks added today open the main list
whatever their rate (slower ones included, sorted by rate among themselves) and fall into place the next day.

Since 4 Dec 2026 (Mads's request) Picks and Slower picks are drawn as the Positions table is (below), in the same
Polymarket colours: market image (Gamma's, `icon` on each pick: `reprice()` keeps it and `fill_icons()` in `build`
fetches the missing ones, the event's when the market has none), name, side and badges; Ask in cents with its "was"
line, my fair value under it (green above the ask) and the best bid; Per yr with the return to resolution and the
date; **Edge/σ**; Smart $; Depth; Rec. Edge/σ is the bet's edge per unit of risk held to resolution,
(fair − ask) ÷ √(fair × (1 − fair)), its Sharpe ratio, which the stake doesn't change (`edge_sigma()`): green from 0.4,
red under 0.2, with σ (the return's standard deviation per dollar, √(fair × (1 − fair)) ÷ ask) under it. A 0.07 ask on a
0.12 fair is 0.15 with σ 464%; a 0.65 ask on a 0.84 fair is 0.52 with σ 57%. Per yr, Edge/σ, Smart $ and Depth sort a
list (`SORT_JS`); it opens in the build's order. A click on a row opens its details row: the fair value and its change,
the resolution date, the chance of losing the stake at my fair value, and my reasoning. A Refresh redraws Ask, Per yr,
Edge/σ, Depth and Rec from the books (`REFRESH_JS`'s `pick()`).

    python3 hunt/hunt.py pull     # book from the live site's /hunt/state.json, else hunt/seed.json
    python3 hunt/hunt.py scan     # reprice, sweep ~64 tags; prints RESOLVED/REVIEW lines, writes hunt/work/candidates.txt
                                  # (every candidate event, new ones marked) and the full review's batches
    python3 hunt/hunt.py peek <event>   # a candidate event: markets, prices, rules
    python3 hunt/hunt.py set|drop|add|note ...   # judgement: fair values, reasons, new picks, "what changed" lines
    python3 hunt/hunt.py ingest   # full review: read the research subagents' fair values, print MISSING/FLAG/BOOK DIFF,
                                  # write the deep checks
    python3 hunt/hunt.py verify   # deep checks: read their fair values, print ADD/NO EDGE/BOOK SET/BOOK KEEP/UNCHECKED
    python3 hunt/hunt.py smart    # smart-money share (top-20 holders scored by leaderboard PnL)
    python3 hunt/hunt.py kpeek|kset ...   # Kalshi: a market's rules, prices, twin and related markets; confirm or reject its review
    python3 hunt/hunt.py kcheck   # Kalshi: the pairs whose rules the routine should check today, closest to paying first
    python3 hunt/hunt.py pair <ticker> <market id> --rel ... --why ...   # a Kalshi position hedges a held one, one leg (--drop forgets it)
    python3 hunt/hunt.py build    # hunt/work/section.html (refresh.py puts it on the brief), site/hunt/*.json

### Full review

Every candidate market is researched every day, not only new events: about 3,300 markets in about 1,380 events,
Kalshi's included (5 Dec 2026). A candidate is a live market with a spread of 15¢ or less, a YES price of 5–95¢ and 4–900 days to go,
in an event under one of the swept tags that isn't sports, crypto or noise (`candidate_markets`, `NOISE`). Count
words ("how many", "number of") are noise in a market's question but not in its event's title, so a ladder like "How
many Starship launches reach space in 2026?" stays in: its "less than 5" rung is a nothing-ever-happens bet.

The searches go where they can change the book. Until 5 Dec 2026 every batch got the same quick pass (15 events, about
9 searches, 90 seconds), so the markets that mattered got a third of a search each, and the FLAG lines it produced
(about 200 a day) were checked by the main agent with almost no searching: about 50 a day, 5 or so added. Now:

1. `scan` splits the candidates into `hunt/work/batches/bNNN.json` and lists them in `hunt/work/batches/index.json`,
   **focus** batches first, then **light** ones, each nearest end first. An event is in focus when one of its markets
   is in the book or held, has no review yet, is decided within 14 days (its review's `settles` date, else its end),
   or its mid moved 5¢ since its last review or in the last day on a market that traded (`review_focus`, `FOCUS_*`);
   its row says why (`"focus": ["held", "moved +9¢ in a day", "ends in 5d"]`). Focus batches are small (6 events or
   16 markets), light ones large (20 events or 40 markets): on 5 Dec, 375 events (1,250 markets) in 87 focus batches
   and 1,000 events (2,060 markets) in 58 light ones. Each market carries its rules, prices, its last review and, if it
   is in the book, the book's side and fair value. Events tagged `recurring` also carry `history`: how the last 4
   resolved events in their Gamma series went (Starship flights 11–14, past RBNZ decisions, last year's "before 2026"
   question), as the reviewer's base rate.
2. The routine gives each batch to a research subagent (Opus 5.5 at high effort, 10 at a time). It researches focus
   events properly (2–4 searches each, the primary source for anything decided within a month) and gives light events
   a search for news since their last review, and writes `hunt/work/reviews/bNNN.json`:
   `[{"market": "<id>", "fair": <probability of YES>, "why": "<dated reason>", "settles": "<YYYY-MM-DD>"}, ...]`.
   `settles` is optional: the day the market will most likely be decided when that is well before its end date (a
   Starship flight's booster market ends 1 Jul 2027 but is decided at launch).
3. `ingest` reads them into the book's `reviews` (kept 30 days, with the scan's mid, so the next scan sees what moved
   since) and prints `MISSING` batches to rerun, `FLAG` lines for markets outside the book where either side clears
   the main list's bars at today's prices (30% a year and +3% to resolution, and at least 5¢ off the mid), and
   `BOOK DIFF` where a review disagrees with a pick's fair value by 5¢ or more. A FLAG with a `settles` date is
   annualized to that date and its `add` command carries `--end <date>`, so the pick is ranked the same way.
4. `ingest` also writes the **deep checks**, `hunt/work/checks/cNNN.json` (index `hunt/work/checks/index.json`): the
   events behind the BOOK DIFF lines, then behind the FLAG lines by their best yearly rate, at most 60 events
   (`CHECK_MAX`), 3 to a file, each with all its markets and today's review, the ones to check marked `"check": "book"`
   or `"flag"`. A FLAG market checked in the last 7 days whose mid hasn't moved 5¢ since stands on that check and isn't
   checked again, so the FLAGs past the cap get their turn on the next days. Each FLAG line says which: `check c004`,
   `checked 2026-12-04, stands` or `not checked (over the cap)`.
5. The routine gives each check to a research subagent that looks again, carefully: the rules word by word, the
   primary source, the latest dated news, and the claim the quick pass made. It writes `hunt/work/checked/cNNN.json`
   (the review's shape plus `"sources": ["<url>", ...]`).
6. `verify` reads them into `st['checks']` (kept 7 days) and the day's reviews (`"checked": <day>`, so tomorrow's
   review starts from the checked value) and prints `ADD` for FLAG markets whose checked fair value still clears the
   bars at the scan's prices (with the `add` arguments), `NO EDGE` for those that don't, `BOOK SET` or `BOOK KEEP` for
   BOOK DIFF picks and `UNCHECKED` for checks to rerun. Standing checks from earlier days are judged again at today's
   prices. The routine looks at each ADD's live prices with `peek` before it `add`s it.

Expected load (5 Dec 2026 prices): about 145 review batches and 20 checks, about 1,100 searches in focus batches,
500 in light ones and 300 in checks, about 1,900 a run, against 1,100 before; Claude Code's cap is 4,000 (below).

The hunt section's stamp shows how many candidate markets were researched that day, and how many were checked in depth.

### Kalshi (`hunt/kalshi.py`)

Since 22 Nov 2026 the hunt also looks at Kalshi, the CFTC-regulated US exchange. Its market data needs no account
(`api.elections.kalshi.com/trade-api/v2`, all of Kalshi's markets despite the name). Nothing is bought there: the wallet
is on Polymarket, so Kalshi picks stay out of the book (no positions, smart money or history) and get a part of their own.

1. `scan` sweeps every open Kalshi event (about 20,000, a minute) in the non-sports, non-crypto categories
   (`kalshi.CATEGORIES`) and keeps candidates by the Polymarket bars plus open interest: at least 5,000 contracts
   (`MIN_OI`), or 1,000 for a market with a Polymarket twin. That was 719 markets in 342 events on 22 Nov, a quarter
   more than the Polymarket review. Their ids are `K:<ticker>`.
2. `kalshi.match()` proposes a twin for each: the Polymarket candidate that ends within 7 days of it and shares its
   words, weighted by rarity. The outcome's own words (a name, "Hike 25bps") must appear on the other side, and the rest
   must overlap by half, which keeps "Kentucky Democratic primary: Newsom" off "Newsom wins the nomination" (98 twins on
   22 Nov). A Kalshi event goes into the batch right after its twins' Polymarket event; a twin that lands in another
   batch travels as `twin_question`/`twin_rules`.
   Since 5 Dec 2026 `kalshi.related()` also proposes up to three related Polymarket markets for each Kalshi market:
   the same subject in a different shape, such as one bucket of a Polymarket count ladder against a Kalshi threshold
   (Mads's Starship pair: Kalshi "another Starship launch before Jan 1, 2027" YES against Polymarket's "less than 5
   Starship launches reach space in 2026" YES, an either pair, and its "5–6" NO, a wider one). Their event titles must share at least `RELATED_TOPIC` (70%) of the shorter one's topic words
   weighted by rarity (numbers left out), every named subject of one must be on the other, the ends must be within 7
   days, and some way round must cost under $1 with both fees at the scan's prices. About 50 Kalshi markets get about
   60 related markets a night. They travel in the Kalshi row's `related` list.
3. The reviewer prices Kalshi markets like the rest and adds `"twin": "same" | "wider" | "narrower" | "either" |
   "exclusive" | "different"`: whether the two resolve alike, the Kalshi YES covers more cases (wider) or fewer
   (narrower), one of the two YES always comes true (either), or the two YES can't both come true (exclusive). For the
   related markets it adds `"related": {"<Polymarket id>": "<relation>"}` the same way.
4. `ingest` prints `KFLAG` (a Kalshi side clears 30% a year and +3% at Kalshi's ask plus its fee, the fair value 5¢ or
   more off Kalshi's mid), `PAIR` (a Kalshi leg plus the opposite Polymarket leg that together pay at least $1 whatever
   happens, for 1% or more under $1 after both fees and 10% a year: same rules either way round, a wider YES with the
   narrower one's NO, either with YES + YES, exclusive with NO + NO; a related market's PAIR line names it with
   `--pid`) and `CHEAPER` (a book pick whose same-rules twin costs less on Kalshi). The routine checks them
   with `kpeek` and records `kset K:<ticker> --fair <YES> --twin <rel> --why ...` or `kset ... --reject <why>`
   (a related market's pair: `kset K:<ticker> --pid <id> --rel <rel> --why ...`, or `--pid <id> --reject <why>`).
   Then `kcheck` lists the other pairs worth a rules check (below), which the routine confirms with
   `kset K:<ticker> --twin <rel> --why ...` (no `--fair`: the rules only) or the `--pid` form.
5. `build` fetches live Kalshi and Polymarket prices for those and renders the Kalshi part (tab "Kalshi"): pairs,
   Kalshi picks (at most 40), and book picks that are cheaper on Kalshi, each marked Checked or Reviewer only.

Fees: Kalshi's taker fee is 0.07 × fee_multiplier × p × (1 − p) a contract (`kalshi.fee()`; the multiplier comes from
`/series`, 1 for nearly all). Polymarket's, on the Polymarket leg of a pair, is the market's `feeSchedule.rate` × p ×
(1 − p) a share (`poly_cost()`). The book's own returns still leave Polymarket's fee out.

### Pairs you hold (`sync_kalshi`, `pair_econ`)

Since 3 Dec 2026 the brief knows when an open Polymarket position is one leg of a cross-venue pair (Mads's first: 150
Kalshi NO on `KXLUTNICKOUT-26SEP-27APR01` against 150 Polymarket YES on "Lutnick out by March 31, 2027").

- **Reading the account.** `scan` and `build` read Mads's open Kalshi positions with a **read-only** API key (Kalshi
  lists its scope as `read`; it can't trade). `kalshi.credentials()` takes `KALSHI_KEY_ID` and `KALSHI_PRIVATE_KEY`
  (the PEM, or just the base64 line between its markers) from the environment, which is how the cloud environment
  `morningbrief` gets them, else `~/.config/kalshi/private-key.pem` on Mads's Mac (line 1 `KALSHI_KEY_ID=...`, then the
  PEM). The key is Ed25519; requests are signed with the `cryptography` package when it is installed and with the RFC
  8032 code in kalshi.py otherwise (checked equal). Without a key, or if Kalshi doesn't answer, the run prints
  `KALSHI ACCOUNT no key` / `unavailable` and the pairs show as of the last read (`st['kpos']`).
- **Pairing.** `st['pairs']` maps a Kalshi ticker to its legs (`held_legs()`): the held Polymarket markets it hedges,
  each with how the Kalshi YES compares with that Polymarket YES (`same`, `wider`, `narrower`, `either`, `exclusive`).
  Since 5 Dec 2026 one Kalshi position can hedge several Polymarket positions (the Starship pair: 1,195 Kalshi YES
  against Polymarket "<5" YES and "5–6" NO); a record from before then becomes a one-leg pair. A held market joins a
  Kalshi position by itself (`PAIR NEW`) when it is the scan's twin or a related market for it and the review's
  relation makes the held sides pay at least $1 together (`pair_ok`, by `PAIR_WAYS`). Anything else prints
  `KALSHI UNPAIRED`; the routine checks the rules and records each leg with `pair`, or an entry in
  `hunt/updates.json` does (`{"id": "<Polymarket market id>", "at": ..., "why": ..., "pair": {"kalshi": "<ticker>",
  "rel": "narrower"}}`). `pair <ticker> <id> --drop` drops one leg and `pair <ticker> --drop` the pair; neither comes
  back by itself (`st['pair_drops']`). `PAIR BROKEN` means only one venue's side is still held, `PAIR LEG CLOSED` that
  one Polymarket leg was sold while the others stand, `PAIR WRONG WAY` that a held side doesn't hedge under the
  recorded rules, `PAIR OVER` that the Polymarket legs hold more than the Kalshi contracts.
- **Judging it as one position.** `pair_econ` shares the Kalshi contracts among the Polymarket legs pro rata (a leg's
  matched count n = its size × min(1, Kalshi count ÷ all the legs' shares)) and counts this leg's share of the cost
  (both sides with their fees; Polymarket's position cost has no fee in it, so its taker fee is added), the n dollars
  it is sure to pay at the later end ("locked"), and what both sides sell for now: the Kalshi leg into its bids (all
  the matched contracts at once) less Kalshi's taker fee, the Polymarket leg into its bids, both within `SELL_DEPTH`.
  Rec (`pair_advice`): **Pair, hold** while holding on still earns `PAIR_ANN` (10%) a year over selling both; **Pair
  converged, unwind** below that; **Pair unbalanced** when Kalshi's count and the Polymarket legs' total differ by a
  contract and more than 1%. A paired leg's own fair value plays no part, so the brief never calls one leg of a hedge
  a sell.
- **Once paired, always.** `note_paired()` (end of `sync_kalshi`, and `pair`) records every leg in `st['paired']`:
  `poly` by the held side's token (pid, condition id, Kalshi ticker, name, side, since), `kalshi` by ticker. Entries
  stay when the pair closes or loses a leg, so its whole history stays with the pairs; only `pair --drop` takes a leg
  out (`unpair()`). A market's whole history goes with it, its weeks held alone before the Kalshi leg included.
- **On the page.** Since 5 Dec 2026 (Mads's request) the paired legs are out of the brief's Positions table, its
  totals and Profit/Loss (`cmd_build` splits `held` from `pheld`; the Positions note links `/pairs/#pairs-mine`), and
  `build` prints them as `pair` lines before the `held` ones. The Refresh stamp counts them as pair legs. The Kalshi tab opens with
  "Your pairs" (one row per Kalshi position with every Polymarket leg it hedges: cost, pays at least, locked, sell
  now, left, Rec), and a candidate pair you hold is tagged Held. `summary.json` has `pairs` and `kalshi_account`.

### All pairs (`pair_list`, `pairs_page`, `/pairs/`)

Since 3 Dec 2026 (Mads's request) every pair the scan finds has a page of its own, https://morningbrief.dorup.dk/pairs/,
whether it pays or not, so the morning finds them and Refresh re-prices them during the day. The brief's top menu links
it ("All pairs ↗"), and so does the Kalshi part.

- **Which pairs.** `pair_list()` keeps `st['twinpairs']` by pair key (`pair_key()`: the Kalshi ticker for a market
  and its twin, `<ticker>|<Polymarket id>` for a market and a related one): every scan twin or related market whose
  review found the rules `same`, `wider`, `narrower`, `either` or `exclusive` (`different` is no pair, and one not
  reviewed yet waits; related ones are tagged "Related market"), plus the pairs you hold. An entry keeps its first day and the last scan that matched it (`seen`), so a pair that drops out of one
  morning's scan (its spread left the bars) stays, tagged "Last seen". It goes once the later of its two ends has
  passed, `PAIRS_KEEP_DAYS` (30) after it was last seen, or when a review calls the rules different.
- **Your pairs, first.** A Profit/Loss card (`#pairs-pnl`) and a row per pair (`#pairs-mine`, `pair_rows()`), open or
  closed. `pair_book()` rebuilds each pair from both venues' fills: Polymarket's `/v2/activity?condition=` (cash with
  the fee, `usdc_size`; a redemption as a sale at its payout) priced by `/v2/prices-history`, and Kalshi's
  `/portfolio/fills` (read-only key; in YES terms, as Kalshi nets NO against YES, less each fill's `fee_cost`) priced
  by the hourly candlesticks' bid/ask midpoint, the payout once settled. P/L at a moment = cash so far + holdings ×
  price then, hourly over the last month and 6-hourly before. Without the Kalshi key there is no card. The rows have
  Cost (what both legs' fills paid, fees in), Value (at the midpoints), P/L, Locked (`pair_whole()`, with the card's
  total), Sell now, Left and Rec. Refresh prices the held legs at live midpoints (Kalshi's quotes, each leg's own
  Polymarket book; a leg without a quote keeps the build's price), redoes the rows and adds that as the chart's last
  point. Hover shows each pair's part. `pairs P/L:` lines print each pair and the total, now and over 24 h.
- **The page.** `build` writes `site/pairs/index.html` with the pairs as a JSON block, at prices fetched during the build
  (Kalshi's quotes, Polymarket's books, and each twin's YES token from Gamma). Its script works out, for each pair, every
  way round its relation allows, at the best asks: each leg with its fee, the cost, return, yearly rate to the later
  end and size (the smaller of the two best asks' sizes); the row shows the cheaper way and the other way's cost under it.
  Sorted by Per yr; the heads sort, "Under $1 only" filters, a green edge marks the pairs that make `PAIR_MIN` and
  `PAIR_ANN`, dim rows cost $1 or more.
- **Depth rows.** Since 5 Dec 2026 (Mads's request: "more depth at a worse ROI") each pair under $1 has rows under its
  best asks, going further down both books: the build keeps `PAIR_DEPTH` (12) ask levels a side of every leg
  (`kalshi.quotes(.., depth)` reads every market's order book, `kalshi.ladder()`; `poly_books(.., depth)`; as `ya`/`na`
  in each pair's `kq`/`pq` on the page only, never in `st['twinpairs']`), and the script walks the two ladders
  together, each step taking as many pairs as the smaller of its two levels has left. A row shows both levels with
  fees (grey: a level carried on from the row above), that step's cost, return and yearly rate, the average cost and
  return of every pair down to it, and in Size how many pairs that is and what they cost. Rows stop below $1 (to three
  decimals); steps of less than `PAIR_MIN_LOT` are passed over but counted. A Depth menu sets 0/3/5/10 rows (5 by
  default, kept in localStorage). Refresh reads every Kalshi market's book through `/kalshi-api/markets/orderbooks`.
- **Refresh.** The page fetches both venues once on opening and again on each click: Polymarket's books from its CLOB,
  Kalshi's quotes from the site's own `/kalshi-api/markets`. Kalshi's API sends browsers no CORS headers, so the
  deployment's `vercel.json` (`deploy.VERCEL_JSON`, added to every deploy by `deploy.body()`; it isn't a file under
  `site/` and `deep.pull_site()` skips it) rewrites that path to `https://api.elections.kalshi.com/trade-api/v2/markets`.
  A deploy built some other way than `deploy.body()` must carry the same `vercel.json`, or the page falls back to the
  build's Kalshi prices. Moved costs flash and show the change in cents.
- **Checked.** A pair is Checked when the routine itself read both rule texts that morning and confirmed the relation:
  a full `kset` (with `--fair`) or a rules-only one (`kset K:<ticker> --twin same|wider|narrower|either|exclusive|different --why ...`,
  which leaves the reviewer's fair value unconfirmed, so it adds no Kalshi pick; `--pid <id>` for a related market's pair). Otherwise it is Reviewer only. A check
  lasts a day: `ingest` replaces each Kalshi review with the night's new one, so the routine checks again each morning.
  The pair bot trades only checked pairs, so since 5 Dec 2026 step 6c2 of the routine works through `kcheck` after the
  PAIR lines: every pair not checked or rejected that Mads holds (`st['pairs']`), that the paper bot holds (its
  `state.json` on `bot-log`, since it halts when an open pair loses its check), or that costs at most
  `PAIR_CHECK_GAP` (3¢) over what would make it a PAIR line (`pair_bar()`: `PAIR_MIN` and `PAIR_ANN` to the later
  end) at the scan's prices, closest first, at most `PAIR_CHECK_MAX` (40). Long-dated pairs never come close to 10% a
  year, so most of the 100 or so pairs are left out (33 listed on 5 Dec). `twin different` drops a pair from the page.

### Pair bot, paper trading (`bot/pairbot.py`, branch `bot-log`)

Since 5 Dec 2026 (Mads's request) a bot checks the pairs on `/pairs/` every 5 minutes and logs the pair trades it would
make. It places no orders and holds no trading key: the log is for judging the rules before any real trading. It runs
on GitHub Actions (`.github/workflows/pairbot.yml`, free on this public repo), started every 5 minutes by a Vercel cron
(see **Start** below), and keeps its log on the `bot-log` branch: `LOG.md` to read, `log.jsonl` (every event) and `state.json` (paper
pairs, halt). It commits only when something happens, plus about once an hour so `LOG.md` shows the last check.

- **Rules** (the docstring of `bot/pairbot.py` has them all): buy only, never sell; only pairs the routine checked and
  didn't reject, the way round their rules allow (since 5 Dec also either YES + YES and exclusive NO + NO, for related
  markets); one buy per pair, at most one pair on any one Kalshi or Polymarket market, the best yearly rate first, and
  nothing in a market you already hold (no top-ups);
  every pair bought makes 2% to resolution after both fees and 30% a year at the last pair's price; full order books,
  levels under five shares or contracts passed over; only free cash (Polymarket pUSD in the wallet, Kalshi cash, less open
  paper pairs), no other cap; no new pair within 2 days of an end. New pairs need Mads's approval (`bot/approved.json`, by pair key);
  on paper, a pair without it is logged "awaiting approval".
- **Halts** (no new pairs until `halt` is deleted from `state.json` on `bot-log`): 3 checks in a row without prices or
  cash, or the nightly review changing an open paper pair's relation, check or rejection.
- **Pages.** https://morningbrief.dorup.dk/bot/ (the paper log: status, cash, closest pair, paper pairs, events) and
  `/bot/runs/` (the last 100 runs with result, duration, the gap since the run before, the log commit each saved, and a
  link to its console). They are static files in `bot/www/` that `deploy.body()` adds to every deploy (whatever `site/`
  holds under `bot/`), and read the log in the browser from raw.githubusercontent.com (`?t=` skips its 5-minute cache)
  and the runs from GitHub's API, unauthenticated: 60 reads an hour per network, one for the log page and two for the
  runs page. The brief's top menu has a "Pair bot ↗" tab (`hunt.py` nav).
- **Start.** GitHub's own schedule fires only a few times a day (no scheduled run at all in the first 4.5 hours on 5 Dec
  2026, after disable/enable and a cron edit), so Vercel's cron calls `/api/kick` every 5 minutes (`crons` in
  `deploy.py`'s `VERCEL_JSON`, production deployments only). That function (`bot/api/kick.js`, shipped as `api/kick.js`
  by `deploy.body()`) starts the workflow through GitHub's API with `inputs.via=vercel-cron` (run name
  "Pair bot (paper) · Vercel cron"). It needs the Vercel production variable `GH_DISPATCH_TOKEN`: a fine-grained token for
  this repo only with "Actions: read and write", which Mads creates and adds himself; a new value takes effect at the next
  deploy. Whoever calls it, it starts at most one run per 2 minutes and none while one is going; setting `CRON_SECRET`
  too limits it to Vercel's cron. GitHub's schedule (`2-57/5`) stays as a backup. `deep.pull_site()` never fetches `api/`.
- **Cash.** Polymarket's from chain (pUSD `0xc011a7e1…` on Polygon, public nodes); Kalshi's from `/portfolio/balance` with
  the read-only key in the repo secrets `KALSHI_KEY_ID` and `KALSHI_PRIVATE_KEY` (same format as the routine's). Without
  them the bot sizes on Polymarket cash alone and says so. `LOG.md` gives Polymarket cash (public on chain anyway), never
  Kalshi's amount.

### Polymarket view (`positions_page`, `/positions/`)

Since 3 Dec 2026 (Mads's request) https://morningbrief.dorup.dk/positions/ lists the open positions the way
Polymarket's own Positions list does, in its dark colours: market image, side at the average price and shares,
Avg → Now, Traded (shares × average), To win, Value with P/L, largest Value first (Traded, To win and Value sort). Under
each Avg → Now sits the book's fair value for the side held (`pick['fair']`, green above the price, red below), with
its reasoning and date on hover. No Sell or share buttons. `build` writes `site/positions/index.html` with the build's
positions and the fair value of every pick; the page fetches the positions again from the Data API (it allows any
origin) on opening and on Refresh, so the fair values are the morning's and the prices live. The brief's top menu links
it as "Polymarket view ↗" until 4 Dec 2026, when Mads had the tab removed: the brief's own Positions table is drawn
the same way since 3 Dec (below), so this page is the stand-alone copy, still built at /positions/.

Claude Code caps WebSearch at 200 calls by default, shared by the main agent and every subagent. A cloud routine runs
non-interactively, where the cap counts per turn (from a message until Claude finishes answering) and doesn't refill
(`CLAUDE_CODE_WEB_SEARCH_REFILLS_PER_HOUR` defaults to 0 there); the routine's whole run is one turn. The review
outgrew it (on 9 Nov 2026 the subagents ran out partway and later batches kept the previous day's values).
`.claude/settings.json` raises the cap to 4,000 with `CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION`; runs since use about
1,100 (focus batches and deep checks about 1,900). The run log shows each subagent's searches, so check there whether
the cap still binds.

State lives in the deployment, not in git: `build` writes `site/hunt/state.json` (picks, fair values, notes, seen
event ids, the full review's last fair value per market) and `site/hunt/wallets.json` (leaderboard PnL cache), `deploy.py` publishes them, and the next `pull`
reads them back. A failed run therefore leaves the last good book in place. `hunt/seed.json` is the 30 Oct 2026
book, used only when the live copy is missing. Working files go to `hunt/work/` (ignored).

To change fair values outside the routine (for example after a deep dive), add entries to `hunt/updates.json`
(`id`, `at` timestamp, `fair`, `why`). The next `pull` applies each one once, to the pick whose last review is older.

The hourly deep dives (below) feed the book the same way, with nothing to commit: `pull` reads the live
`/deep/index.json` and `apply_dives()` gives each market's fair value to its pick (a pick on the other side of the
market gets 1 minus it) when the dive is newer than the pick's last review. The pick's reason becomes "Deep dive
19 Nov 20:41: <the dive's verdict>". A date-only review from the same day counts as older than the dive; a `set` on a
later day stands. So a dive's fair value reaches the book, the hold-vs-sell figures and the Rec column at the next
morning's build, and the morning review can still revise it on newer news.

The wallet's open positions are part of the book. `scan` marks picks the wallet holds and adds any held market that
is missing, without a fair value (`FAIR NEEDED` lines; value them with `set`). The page's "Your open positions" table
shows each one's "hold vs sell": fair ÷ sell price − 1 plus the reward, i.e. what holding to resolution should earn over
selling now, and the $ edge (shares the bids take × (fair + reward − sell price)). The sell price is the same rule as
the brief's Sell now column (`sell_fill()`, `SELL_DEPTH`): the average over the bids from the best one down to 5¢ below
it, for as many held shares as they take. `book()` keeps those bids with each pick (`bids`, and `prev_bids` for the
last run's call); a pick from before them sells at its best bid. The Bid cell shows "sells at" when that is half a
cent or more under the bid, or when some shares find no bid. Held positions are never auto-dropped and
leave the book once sold, unless they are also hunt picks. This table is the page's Positions table (its tab in the
brief's group of the menu): it opens the section, above the hunt, inside `#hunt-scope`, and refresh.py fills in its
Value and 24h columns, the "Why it moved" notes and the footer's totals (see refresh.py above). Since 3 Dec 2026 (Mads's
request) it is drawn as Polymarket's own positions list, in Polymarket's colours (its dark theme; a light one of ours in
the brief's light theme): market image, side at the average price and shares, Avg → Now with my fair value under it
(green above the price, red below; under a red one the best bid for your side), Traded (shares × average), To win, Value with P/L against shares × average; then
24H (refresh.py's chart and the day's change) and Rec, with the Rec filter above it. Every position has a details row
under it (`tr.more`, hidden until the row or its ▾ is clicked) with its badges, the hunt's figures (Bid, Fair, Hold vs
sell, Per yr, $ edge, Smart $), my reasoning and any "Why it moved" note (the 24H cell says "Why it moved ▾" when there
is one). Traded, To win, Value, 24H and Rec sort the table (`SORT_JS`, which keeps each `tr.more` under its position and
shades every other row shown). It opens sorted by Value, largest first, and a Refresh redraws each position's face
from the wallet's positions (Polymarket's price, value and P/L), its Rec and hold-vs-sell figures, and re-sorts
(`REFRESH_JS`; 24H stays as built). On phones each position is a card. deep.py's "Deep dive" chips go at the end of the
details row's badges, found by its token and event (`HELD_MORE`; `HELD_ROW` still matches the old table).

Every row has a Rec column (`advice()`). A held market (in the positions table, or a held hunt pick) is called by where
its sell price sits against fair plus the reward (hold vs sell):

| Bid against fair | Bid fell since last run | No change | Bid rose since last run |
|---|---|---|---|
| Below fair, and buying more at the ask makes the main list | Bigger edge, expand | Expand | Smaller edge, expand |
| Below fair, any amount | Bigger edge, keep | Keep | Smaller edge, keep |
| At fair up to 3% over (hold vs sell 0 to −3%) | Edge gone, reduce | Edge gone, reduce | Edge gone, reduce |
| More than 3% over (hold vs sell under −3%) | Edge reversed, sell | Edge reversed, sell | Edge reversed, sell |
| No bids | Keep | Keep | Keep |

The 3% is `MIN_EDGE`, a fair value's own error. A thin edge below fair stays a Keep: the bars a pick needs to enter
the book (+3% to resolution, 10% a year) don't apply to selling. Any other pick gets **Bigger/Smaller/Same edge**: its
return to resolution against the last run, or **Edge gone** once its ask is at or above fair plus the reward.
The top menu's **Refresh** button (the hunt's) refetches every order book, updates both the best bid and the best ask on each
row (the other side sits under the row's price) and redoes the returns and Rec at those prices, with Bigger/Smaller
edge then measured against the build. It also redraws the Profit/Loss card. The prices that moved most
(since the build, then since the last refresh) show in a "Recent moves" card under the Profit/Loss card: it ships
hidden in the hunt section (`#hunt-moves`, with its own rules outside `#hunt-scope`), and `REFRESH_JS` moves it up there and
shows it after the first refresh, with a "Recent moves" tab after Profit/Loss in the top menu (`NAV_JS` rescans its
tabs when one is added); × hides the card and its tab until the next one. The button's JavaScript (`REFRESH_JS`) repeats `econ()`, `hold_econ()` and
`advice()`, so a rule change needs the same change there.

Build drops picks that fell below 10% a year or +3% to resolution and moves resolved markets to "Resolved".

The section's styles are nested under `#hunt-scope` (CSS nesting), which holds the Positions table and `#hunt`, so they
stay out of the rest of the brief, and its first rules undo the brief's own table and list rules inside it. Its anchors
are `hunt-` prefixed (`#hunt-positions`, `#hunt-main`, ...); the page's own table's "fair · hold vs sell" chips link to
`#hunt-positions`. `build` also writes
`hunt/work/nav.json`: the section's tabs (label, anchor, count) and its Refresh button, which refresh.py puts in
the page's top menu, which also holds the button's styles (its script stays in the section). The brief's column
(up to 1304px) is wide enough for the hunt's tables; below 1040px they
turn into one card per row, and in between they scroll inside their boxes.
