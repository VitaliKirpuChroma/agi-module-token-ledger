<p align="center">
  <a href="https://www.sinnon.net"><img src=".github/logo.svg" width="84" height="84" alt="SINNON.NET AGI"></a>
</p>

<h1 align="center">Token Ledger</h1>

<p align="center"><b>Know what your coding agents cost you, where and when: spend by day, model, project and session, burn rate against the 5-hour window, budgets with alerts, savings tips and a shareable Agent Wrapped card. From local logs; nothing leaves your PC.</b></p>

<p align="center">
  <a href="../../actions/workflows/ci.yml"><img src="../../actions/workflows/ci.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <a href="https://www.sinnon.net"><img src="https://img.shields.io/badge/for-SINNON.NET%20AGI-1f5fbf" alt="For SINNON.NET AGI"></a>
</p>

<p align="center">
  <a href="https://www.sinnon.net"><b>sinnon.net</b></a> ·
  <a href="../../issues/new?template=request.yml">Request a module or a feature</a> ·
  <a href="../../issues/new?template=problem.yml">Something does not work</a>
</p>

## What it does for you

- **See the bill before it surprises you.** Every Claude Code and Codex
  request on this PC, priced: today, this week, this month, by model,
  project or session, split into input, output, cache reads and cache writes.
- **Find what drove it.** The most expensive sessions, and inside one, each
  prompt's cost over time and the most tool-heavy prompts.
- **Pace yourself.** The rolling 5-hour window (when it started, when it
  resets, $/hour), today's projected end, this month's projected total.
- **Set limits.** Daily and monthly budgets; your automations hear about it
  at 80% and at 100%, and when an hour costs far more than usual.
- **Spend less.** Cache hit rate, what cache writes cost against what cached
  reads saved, model mix, busiest hours, and suggestions such as "60% of
  spend is opus on short sessions: the same tokens on Sonnet would have cost
  $X".
- **Share it.** Agent Wrapped: a 1080x1350 card with your spend, top model
  and project, longest session, busiest day, streak and a daily chart, as
  SVG or PNG.
- **Keeps history** after the agents clean up their own old logs.

Costs are **API-equivalent**: list API prices per million tokens. A
subscription plan (Pro, Max, Team) bills differently; the ledger shows what
the same work would cost on the API.

## Try it

Ask your AGI:

- "What did my coding agents cost this week, by model?"
- "Which sessions were the most expensive this month, and why?"
- "Make my Agent Wrapped for this month, with my handle @ada."

## Tools

| Tool | What it does |
|---|---|
| `get_usage` | Spend and tokens for a period, by day, model, project, session, source or hour |
| `list_sessions` | Sessions, most expensive first, with project, active time, prompts, top model |
| `show_session` | One session: cost per model, prompts over time with running cost, tool-heavy prompts |
| `get_burn_rate` | The 5-hour window, today's pace and projection, this month's projection |
| `find_insights` | Cache economics, model mix, top projects, busy hours and savings suggestions |
| `create_wrapped` | The Agent Wrapped SVG card for a period, saved to your work folder |
| `set_budget` | Set or remove the daily or monthly budget in USD |
| `get_budgets` | Budgets with spent, share used, projection and state |
| `get_status` | Log folders, what was read, the price table, unpriced models |

## Settings

| Setting | Default | What it is |
|---|---|---|
| `claude_dir` | `~/.claude/projects` | Claude Code's logs (`*.jsonl`, all subfolders). Several: separate with `;` |
| `codex_dir` | `~/.codex/sessions` | Codex's `rollout-*.jsonl` logs |
| `price_file` | built-in | Your own price table, in the format of [`app/prices.json`](app/prices.json) |
| `refresh_minutes` | `3` | How often it reads new log lines and checks budgets |
| `spike_factor` | `3` | An hour this many times your usual active hour is a spike |
| `spike_min_usd` | `2` | The least an hour must cost to be a spike |

### Prices

`app/prices.json` holds list prices in USD per million tokens: `input`,
`output`, `cache_read`, and optionally `long_context` (a higher rate above a
prompt size, as for `claude-haiku-5-5` above 100K tokens). Cache writes are
1.25x input for the 5-minute cache and 2x for the 1-hour cache. Model ids
match by their longest prefix after date suffixes and `[1m]` are taken off.

A model the table does not know (any Codex/OpenAI model, unless you add it)
is counted in tokens and marked **unpriced**; its price is never guessed. To
price one, copy `app/prices.json`, add it (`cache_read` defaults to the input
price) and point `price_file` at your copy. Costs are recomputed when the
table changes.

## Events

| Event | When |
|---|---|
| `budget_warning` | Today's or this month's spend passed 80% of its budget (key `daily` or `monthly`) |
| `budget_exceeded` | It passed the budget (also tells you) |
| `spend_spike` | The last hour cost far more than a usual active hour |

Each is sent once per day, month or hour. Automations start on
`agi.token_ledger.<event>`.

## Privacy

It only reads the agents' log files. It keeps, in its own data folder
(`ledger.db`): per request the time, session, project folder, model and
token counts; the first 90 characters of each prompt (to name sessions and
prompts in `show_session`); tool names; budgets. Wrapped cards go to your
work folder. **Nothing leaves your PC**: it makes no network calls, and the
card shows totals, model and project names only, never prompts.

## Layout

```
main.py              build(cfg): store, service, tools and page wired together
module.json          id, run, ui, settings, events
app/
  prices.json        the price table
  pricing.py         PriceTable: prefix matching, cache tiers, long-prompt tier
  parsers.py         Claude Code and Codex log lines -> requests, prompts, tool calls
  ingest.py          incremental reads (offsets and mtimes in SQLite), dedupe, pricing
  db.py              the SQLite schema
  ledger.py          totals, breakdowns, sessions, burn rate, insights
  budgets.py         budgets, budget and spike events
  wrapped.py         Agent Wrapped stats and the SVG card
  service.py         price reloads, background refresh, catch-up before answers
  periods.py, fmt.py periods in local time; short numbers
  routes.py          the page's JSON routes
  tools/             the tools
ui/                  app.js and app.css: dashboard, sessions, budgets, Wrapped, status
kit/                 the SINNON.NET module kit (a copy)
tests/               unittest with fixture logs of both agents
```

## Tests

```
python -m unittest -v
agi module check .
```

The tests use fixture logs (both formats, repeated lines, an unknown model,
broken lines), a fixed clock and a recording AGI: no network, no real logs.

## License

MIT, see `LICENSE`.
