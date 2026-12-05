// Vercel function /api/kick: starts the pair bot's GitHub Actions workflow. A Vercel cron (deploy.py VERCEL_JSON)
// calls it every 5 minutes, because GitHub's own schedule fires only a few times a day (5 Dec 2026: no scheduled run in
// 4.5 hours). deploy.body() ships this file as api/kick.js with every deploy.
//
// Needs the production environment variable GH_DISPATCH_TOKEN: a fine-grained GitHub token for cpius/morningbrief only,
// with "Actions: read and write" and nothing else. If CRON_SECRET is set too, only Vercel's cron (which sends it) gets in.
// Whoever calls, it starts at most one run per 2 minutes and none while a run is still going, so a stray caller can
// add at most a few harmless paper checks.
const REPO = 'cpius/morningbrief', WORKFLOW = 'pairbot.yml', MIN_GAP = 2 * 60e3, STUCK = 10 * 60e3;

module.exports = async (req, res) => {
  const reply = (code, out) => { res.setHeader('Cache-Control', 'no-store'); return res.status(code).json(out); };
  const secret = process.env.CRON_SECRET;
  if (secret && req.headers.authorization !== `Bearer ${secret}`) return reply(401, { ok: false, why: 'only the cron may start the bot' });
  const token = process.env.GH_DISPATCH_TOKEN;
  if (!token) return reply(503, { ok: false, why: 'GH_DISPATCH_TOKEN is not set on the Vercel project' });
  const headers = { Authorization: `Bearer ${token}`, Accept: 'application/vnd.github+json',
                    'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'morningbrief-pairbot-kick' };
  const api = `https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}`;
  try {
    const r = await fetch(`${api}/runs?per_page=1`, { headers });
    if (!r.ok) return reply(502, { ok: false, why: `GitHub answered ${r.status} for the last run` });
    const last = ((await r.json()).workflow_runs || [])[0];
    if (last) {
      const age = Date.now() - Date.parse(last.run_started_at || last.created_at);
      if (last.status !== 'completed' && age < STUCK) return reply(200, { ok: true, started: false, why: 'a run is still going', last: last.html_url });
      if (age < MIN_GAP) return reply(200, { ok: true, started: false, why: `the last run started ${Math.round(age / 1000)} s ago`, last: last.html_url });
    }
    const d = await fetch(`${api}/dispatches`, { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' },
                                                 body: JSON.stringify({ ref: 'main', inputs: { via: 'vercel-cron' } }) });
    if (d.status !== 204) return reply(502, { ok: false, why: `GitHub answered ${d.status} to the start: ${(await d.text()).slice(0, 200)}` });
    return reply(200, { ok: true, started: true });
  } catch (e) {
    return reply(502, { ok: false, why: `couldn't reach GitHub: ${e.message}` });
  }
};
