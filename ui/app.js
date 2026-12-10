// Token Ledger's page: the spend dashboard (daily chart, 5-hour window gauge, model mix, projects), sessions, budgets, the Agent Wrapped card with PNG/SVG export, and status.
(function () {
  'use strict';
  const { h, api, toast, guard } = window.kit;
  const app = document.getElementById('app');
  const SERIES = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'];
  const PERIODS = [['today', 'Today'], ['week', 'Last 7 days'], ['month', 'This month'], ['last_month', 'Last month'], ['year', 'This year'], ['all', 'All time']];
  const state = { period: localStorage.getItem('tl-period') || 'month', tab: 'dash', svg: '', cardPeriod: 'month' };
  const NS = 'http://www.w3.org/2000/svg';
  const deep = /^#(\w+):(\w+)$/.exec(location.hash); // #dash:all or #wrapped:week opens a tab on a period
  if (deep && PERIODS.some(([v]) => v === deep[2])) { state.period = state.cardPeriod = deep[2]; history.replaceState(null, '', '#' + deep[1]); }

  const usd = (v) => { v = Number(v || 0); if (v > 0 && v < 0.01) return '<$0.01'; return '$' + v.toLocaleString(undefined, { minimumFractionDigits: v >= 10000 ? 0 : 2, maximumFractionDigits: v >= 10000 ? 0 : 2 }); };
  const tok = (n) => { n = Number(n || 0); for (const [s, u] of [[1e9, 'B'], [1e6, 'M'], [1e3, 'K']]) if (n >= s) { const v = n / s; return (v < 100 ? v.toFixed(1).replace(/\.0$/, '') : v.toFixed(0)) + u; } return String(Math.round(n)); };
  const dur = (s) => { s = Math.round(s || 0); if (s < 60) return s + 's'; const m = Math.floor(s / 60); if (m < 60) return m + 'm'; return Math.floor(m / 60) + 'h ' + String(m % 60).padStart(2, '0') + 'm'; };
  const pct = (a, b) => (b ? Math.round((100 * a) / b) : 0) + '%';
  const hm = (ts) => (ts ? new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '');
  const dt = (ts) => (ts ? new Date(ts * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '');
  const dayLabel = (d) => new Date(d + 'T00:00:00').toLocaleDateString([], { month: 'short', day: 'numeric' });
  const short = (s, n) => (s && s.length > n ? s.slice(0, n - 1) + '…' : s || '');
  const priced = (r) => r.unpriced_tokens < r.tokens;
  const spin = (text) => h('div', { class: 'tl-loading' }, h('span', { class: 'k-spin' }), h('span', { text: text || 'Loading…' }));

  function svg(tag, attrs, ...kids) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, v);
    for (const kid of kids.flat()) if (kid) el.append(kid);
    return el;
  }

  function tip(wrap) {
    const box = h('div', { class: 'tl-tip', hidden: true });
    wrap.append(box);
    return {
      show(x, y, lines) { box.replaceChildren(...lines.map((l, i) => h(i ? 'div' : 'b', { text: l }))); box.hidden = false; const w = wrap.clientWidth; box.style.left = Math.min(Math.max(0, x + 12), w - box.offsetWidth - 4) + 'px'; box.style.top = Math.max(0, y - 48) + 'px'; },
      hide() { box.hidden = true; },
    };
  }

  function dailyChart(days, valueKey) {
    const wrap = h('div', { class: 'tl-chart' });
    const W = 900, H = 240, L = 56, R = 12, T = 14, B = 28;
    const vals = days.map((d) => Number(d[valueKey] || 0));
    const max = Math.max(...vals, 0) || 1;
    const nice = (() => { const p = Math.pow(10, Math.floor(Math.log10(max))); for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= max) return m * p; return 10 * p; })();
    const pw = W - L - R, ph = H - T - B;
    const step = pw / Math.max(1, days.length);
    const bw = Math.max(2, Math.min(28, step - 2));
    const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, class: 'tl-svg', role: 'img', 'aria-label': 'Spend per day' });
    for (let i = 0; i <= 4; i++) {
      const y = T + ph - (ph * i) / 4;
      root.append(svg('line', { x1: L, x2: W - R, y1: y, y2: y, class: 'tl-grid' }));
      const t = svg('text', { x: L - 8, y: y + 4, 'text-anchor': 'end', class: 'tl-axis' }); t.textContent = valueKey === 'cost' ? usd((nice * i) / 4).replace('.00', '') : tok((nice * i) / 4); root.append(t);
    }
    const every = Math.ceil(days.length / 8);
    days.forEach((d, i) => {
      const v = vals[i], bh = (v / nice) * ph, x = L + i * step + (step - bw) / 2, y = T + ph - bh;
      if (bh > 0) root.append(svg('path', { d: `M${x},${T + ph} V${y + Math.min(4, bh)} Q${x},${y} ${x + Math.min(4, bw / 2)},${y} H${x + bw - Math.min(4, bw / 2)} Q${x + bw},${y} ${x + bw},${y + Math.min(4, bh)} V${T + ph} Z`, class: 'tl-bar' }));
      if (i % every === 0 || i === days.length - 1) { const t = svg('text', { x: L + i * step + step / 2, y: H - 8, 'text-anchor': 'middle', class: 'tl-axis' }); t.textContent = dayLabel(d.day); root.append(t); }
      root.append(svg('rect', { x: L + i * step, y: T, width: step, height: ph, fill: 'transparent', 'data-i': i }));
    });
    root.append(svg('line', { x1: L, x2: W - R, y1: T + ph, y2: T + ph, class: 'tl-base' }));
    wrap.append(root);
    const t = tip(wrap);
    root.addEventListener('mousemove', (e) => {
      const i = e.target.getAttribute && e.target.getAttribute('data-i');
      if (i == null) return t.hide();
      const d = days[+i];
      const r = wrap.getBoundingClientRect();
      t.show(e.clientX - r.left, e.clientY - r.top, [dayLabel(d.day), usd(d.cost), tok(d.tokens) + ' tokens · ' + d.requests + ' requests']);
    });
    root.addEventListener('mouseleave', () => t.hide());
    return wrap;
  }

  function gauge(burn, budgets) {
    const b = burn.block;
    const W = 260, H = 160, cx = 130, cy = 136, r = 104;
    const frac = b ? Math.min(1, 1 - b.minutes_left / 300) : 0;
    const arc = (f) => { const a = Math.PI * (1 - f); return `${cx + r * Math.cos(a)},${cy - r * Math.sin(a)}`; };
    const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, class: 'tl-gauge', role: 'img', 'aria-label': '5-hour window' });
    root.append(svg('path', { d: `M${arc(0)} A${r},${r} 0 0 1 ${arc(1)}`, class: 'tl-gauge__track' }));
    if (frac > 0) root.append(svg('path', { d: `M${arc(0)} A${r},${r} 0 0 1 ${arc(frac)}`, class: 'tl-gauge__fill' }));
    const big = svg('text', { x: cx, y: cy - 30, 'text-anchor': 'middle', class: 'tl-gauge__big' }); big.textContent = b ? usd(b.cost) : '—';
    const sub = svg('text', { x: cx, y: cy - 6, 'text-anchor': 'middle', class: 'tl-gauge__sub' }); sub.textContent = b ? `resets ${hm(b.resets)} · ${dur(b.minutes_left * 60)} left` : 'no active window';
    root.append(big, sub);
    const daily = budgets.find((x) => x.period === 'daily');
    return h('div', { class: 'k-card tl-burn' },
      h('h2', { text: '5-hour window' }),
      h('div', { class: 'tl-gauge-wrap' }, root),
      h('div', { class: 'tl-kv' },
        kv('Pace', b ? usd(b.rate) + '/h' : '—'),
        kv('By reset', b ? usd(b.projected) : '—'),
        kv('Last hour', usd(burn.last_hour)),
        kv('Today → EOD', usd(burn.today) + ' → ' + usd(burn.today_projected)),
        kv('Month → end', usd(burn.month) + ' → ' + usd(burn.month_projected)),
        daily && daily.amount ? kv('Daily budget', pct(daily.spent, daily.amount) + ' of ' + usd(daily.amount)) : null));
  }

  function kv(k, v) { return h('div', null, h('span', { text: k }), h('b', { text: v })); }

  function modelMix(models, total) {
    const card = h('div', { class: 'k-card' }, h('h2', { text: 'Model mix' }));
    if (!models.length) return card.append(kit.empty('No models yet.')), card;
    const useCost = total > 0;
    const val = (m) => (useCost ? m.cost : m.tokens);
    const sum = models.reduce((a, m) => a + val(m), 0) || 1;
    const bar = h('div', { class: 'tl-stack' });
    const t = tip(card);
    models.forEach((m, i) => {
      const w = (100 * val(m)) / sum;
      if (w < 0.3) return;
      const seg = h('i', { style: { width: w + '%', background: SERIES[i % SERIES.length] } });
      seg.addEventListener('mousemove', (e) => { const r = card.getBoundingClientRect(); t.show(e.clientX - r.left, e.clientY - r.top, [m.key || '(none)', priced(m) ? usd(m.cost) : 'unpriced', tok(m.tokens) + ' tokens']); });
      seg.addEventListener('mouseleave', () => t.hide());
      bar.append(seg);
    });
    const legend = h('div', { class: 'tl-legend' }, models.map((m, i) => h('div', null,
      h('i', { style: { background: SERIES[i % SERIES.length] } }), h('span', { class: 'k-grow', text: m.key || '(none)' }),
      h('b', { text: priced(m) ? usd(m.cost) : 'unpriced' }), h('span', { class: 'k-muted', text: pct(val(m), sum) }))));
    card.append(bar, legend);
    return card;
  }

  async function dashboard(box) {
    box.replaceChildren(spin('Reading your agent logs…'));
    const s = await guard(() => api('api/summary', { query: { period: state.period } }));
    if (!s) return box.replaceChildren(kit.empty('Could not load the summary.'));
    if (s.empty) return box.replaceChildren(emptyState(s));
    const t = s.totals;
    const prompt = t.input + t.cache_read + t.cache_write;
    box.replaceChildren(...[
      s.note ? h('div', { class: 'tl-note', text: s.note }) : null,
      h('div', { class: 'k-card tl-hero' },
        h('div', { class: 'tl-hero__main' }, h('span', { text: s.label + ' · API-equivalent' }), h('b', { text: usd(t.cost) }),
          h('small', { text: tok(t.tokens) + ' tokens · ' + t.requests.toLocaleString() + ' requests · ' + t.sessions.toLocaleString() + ' sessions' })),
        h('div', { class: 'tl-hero__stats' },
          kit.stat(tok(t.input), 'input'), kit.stat(tok(t.output), 'output'), kit.stat(tok(t.cache_read), 'cache read'),
          kit.stat(tok(t.cache_write), 'cache write'), kit.stat(pct(t.cache_read, prompt), 'cache hit rate'))),
      t.unpriced_models.length ? h('div', { class: 'tl-note', text: `${tok(t.unpriced_tokens)} tokens of ${t.unpriced_models.join(', ')} are unpriced (not in the price table), so not in the cost.` }) : null,
      h('div', { class: 'k-card' }, h('h2', { text: t.cost > 0 ? 'Spend per day' : 'Tokens per day' }), dailyChart(s.daily, t.cost > 0 ? 'cost' : 'tokens')),
      h('div', { class: 'tl-two' }, gauge(s.burn, s.budgets), modelMix(s.models, t.cost)),
      h('div', { class: 'k-card' }, h('h2', { text: 'Projects' }),
        kit.table(s.projects, [
          { label: 'Project', render: (r) => h('span', { title: r.key, text: r.name }) },
          { label: 'Cost', num: true, render: (r) => (priced(r) ? usd(r.cost) : 'unpriced') },
          { label: 'Share', num: true, render: (r) => h('div', { class: 'tl-share' }, kit.bar(r.cost || r.tokens, t.cost || t.tokens), h('span', { text: pct(r.cost || r.tokens, t.cost || t.tokens) })) },
          { label: 'Tokens', num: true, render: (r) => tok(r.tokens) },
          { label: 'Requests', num: true, render: (r) => r.requests.toLocaleString() },
          { label: 'Last used', render: (r) => dt(r.last) },
        ], { height: '360px', onclick: (r) => { state.project = r.key; show('sessions'); } }))].filter(Boolean));
  }

  function emptyState(s) {
    const st = s.status || {};
    const dirs = [...(st.claude_dirs || []), ...(st.codex_dirs || [])];
    return kit.empty(s.note ? 'Reading your agent logs…' : 'No coding-agent usage found yet',
      s.note || 'Token Ledger reads Claude Code logs (~/.claude/projects) and Codex logs (~/.codex/sessions). Use an agent once, or point the claude_dir / codex_dir settings at your log folders.',
      h('div', { class: 'k-row' }, h('button', { class: 'k-btn k-btn--primary', text: 'Read logs now', onclick: refresh }),
        h('span', { class: 'k-muted k-small', text: dirs.map((d) => (d.exists ? '✓ ' : '✗ ') + d.path).join('   ') })));
  }

  async function sessions(box) {
    box.replaceChildren(spin());
    const project = state.project || '';
    const got = await guard(() => api('api/sessions', { query: { period: state.period, project, limit: 200 } }));
    if (!got) return;
    const filter = h('input', { class: 'k-input', placeholder: 'Filter by project…', value: project, onchange: (e) => { state.project = e.target.value.trim(); sessions(box); } });
    box.replaceChildren(h('div', { class: 'k-card' },
      h('h2', null, 'Sessions, most expensive first', h('span', { class: 'k-grow' }), filter),
      h('p', { class: 'k-muted k-small', text: `${got.total} sessions${got.total > got.sessions.length ? `, showing the top ${got.sessions.length}` : ''}. Click one for its prompts over time.` }),
      kit.table(got.sessions, [
        { label: 'Started', render: (r) => dt(r.first) },
        { label: 'Project', render: (r) => h('span', { title: r.project, text: r.name }) },
        { label: 'First prompt', render: (r) => h('span', { class: 'k-muted', text: short(r.title, 60) }) },
        { label: 'Model', render: (r) => r.model },
        { label: 'Active', num: true, render: (r) => dur(r.active) },
        { label: 'Prompts', num: true, key: 'turns' },
        { label: 'Tokens', num: true, render: (r) => tok(r.tokens) },
        { label: 'Cost', num: true, render: (r) => h('b', { text: priced(r) ? usd(r.cost) : 'unpriced' }) },
      ], { height: '70vh', empty: 'No sessions in this period.', onclick: (r) => openSession(r.session) })));
  }

  async function openSession(id) {
    const s = await guard(() => api('api/session/' + encodeURIComponent(id)));
    if (!s) return;
    const turns = s.turns;
    const W = 600, H = 120, P = 8;
    const max = Math.max(...turns.map((t) => t.cumulative), 0) || 1;
    const t0 = turns.length ? turns[0].ts : 0, t1 = turns.length ? Math.max(turns[turns.length - 1].ts, t0 + 1) : 1;
    const pts = turns.map((t) => [P + ((t.ts - t0) / (t1 - t0)) * (W - 2 * P), H - P - (t.cumulative / max) * (H - 2 * P)]);
    const line = svg('svg', { viewBox: `0 0 ${W} ${H}`, class: 'tl-svg' },
      svg('path', { d: pts.length ? 'M' + pts.map((p) => p.join(',')).join(' L') : '', class: 'tl-line' }),
      ...pts.map((p) => svg('circle', { cx: p[0], cy: p[1], r: 3, class: 'tl-dot' })));
    const body = h('div', { class: 'tl-session' },
      h('div', { class: 'k-row' }, kit.stat(usd(s.cost), 'cost'), kit.stat(tok(s.tokens), 'tokens'), kit.stat(dur(s.active), 'active'), kit.stat(String(s.turn_count), 'prompts')),
      h('p', { class: 'k-muted k-small', text: `${s.project || ''} · ${dt(s.first)} → ${dt(s.last)} · ${s.models.map((m) => m.model).join(', ')}` }),
      h('h3', { text: 'Running cost' }), line,
      h('h3', { text: 'Prompts' }),
      kit.table(turns, [
        { label: 'Time', render: (r) => hm(r.ts) },
        { label: 'Prompt', render: (r) => short(r.prompt, 70) },
        { label: 'Tools', num: true, key: 'tools' },
        { label: 'Cost', num: true, render: (r) => usd(r.cost) },
        { label: 'Running', num: true, render: (r) => usd(r.cumulative) },
      ], { height: '40vh' }),
      s.tools.length ? h('p', { class: 'k-small k-muted', text: 'Tools: ' + s.tools.map((t) => `${t.name} ${t.n}`).join(' · ') }) : null);
    kit.sheet('Session ' + s.session.slice(0, 8), body);
  }

  async function budgets(box) {
    box.replaceChildren(spin());
    const got = await guard(() => api('api/budgets'));
    if (!got) return;
    const inputs = {};
    const rows = got.budgets.map((b) => {
      inputs[b.period] = h('input', { class: 'k-input', type: 'number', min: '0', step: '1', placeholder: 'none', value: b.amount || '' });
      const cls = b.state === 'exceeded' ? 'bad' : b.state === 'warning' ? 'warn' : b.state === 'ok' ? 'ok' : '';
      return h('div', { class: 'k-card tl-budget' },
        h('h2', null, b.period === 'daily' ? 'Daily budget' : 'Monthly budget', b.amount ? kit.badge(b.state, cls) : kit.badge('not set')),
        h('div', { class: 'tl-budget__nums' }, h('b', { text: usd(b.spent) }), h('span', { class: 'k-muted', text: b.amount ? ' of ' + usd(b.amount) + ' · ' + pct(b.spent, b.amount) : ' spent so far' })),
        h('div', { class: 'tl-meter ' + (cls ? 'is-' + cls : '') }, h('i', { style: { width: Math.min(100, b.amount ? (100 * b.spent) / b.amount : 0) + '%' } }), b.amount ? h('u', { style: { left: '80%' }, title: 'warning at 80%' }) : null),
        h('p', { class: 'k-muted k-small', text: `Projected ${usd(b.projected)} by the end of the ${b.period === 'daily' ? 'day' : 'month'}.` }),
        h('label', { class: 'k-field' }, h('span', { text: 'Budget in USD (empty or 0 for none)' }), inputs[b.period]));
    });
    const save = h('button', { class: 'k-btn k-btn--primary', text: 'Save budgets', onclick: async () => {
      const body = {}; for (const [k, el] of Object.entries(inputs)) body[k] = Number(el.value || 0);
      if (await guard(() => api('api/budgets', { body }), 'Budgets saved')) budgets(box);
    } });
    box.replaceChildren(h('div', { class: 'tl-two' }, rows),
      h('div', { class: 'k-card' }, h('div', { class: 'k-row' }, save, h('span', { class: 'k-muted k-small', text: 'Checked every few minutes: budget_warning at 80%, budget_exceeded at 100% (events your automations can start on).' }))));
  }

  async function wrapped(box) {
    const period = h('select', { class: 'k-select' }, PERIODS.map(([v, l]) => h('option', { value: v, text: l, selected: v === state.cardPeriod })));
    const name = h('input', { class: 'k-input', placeholder: 'Name or @handle (optional)', maxlength: '40', value: localStorage.getItem('tl-name') || '' });
    const stage = h('div', { class: 'tl-card-stage' }, spin('Wrapping it up…'));
    const fileName = () => 'agent-wrapped-' + period.value + '.';
    const draw = async () => {
      state.cardPeriod = period.value; localStorage.setItem('tl-name', name.value);
      stage.replaceChildren(spin('Wrapping it up…'));
      const got = await guard(() => api('api/wrapped', { query: { period: period.value, name: name.value } }));
      if (!got) return stage.replaceChildren(kit.empty('Nothing to wrap for this period.', 'Try a longer period.'));
      state.svg = got.svg;
      const holder = h('div', { class: 'tl-card' });
      holder.innerHTML = got.svg;
      stage.replaceChildren(holder);
    };
    period.addEventListener('change', draw);
    name.addEventListener('change', draw);
    box.replaceChildren(h('div', { class: 'k-card' },
      h('div', { class: 'k-row' }, h('h2', { class: 'k-grow', text: 'Agent Wrapped' }), period, name,
        h('button', { class: 'k-btn k-btn--primary', text: 'Save PNG', title: 'Saved to your work folder', onclick: () => state.svg && guard(() => kit.pngDownload(state.svg, fileName() + 'png', 1)) }),
        h('button', { class: 'k-btn', text: 'Save SVG', title: 'Saved to your work folder', onclick: async () => { const r = await guard(() => api('api/wrapped/save', { body: { period: period.value, name: name.value } })); if (r) toast('Saved ' + r.path, 'ok', 6000); } })),
      stage));
    draw();
  }

  async function status(box) {
    box.replaceChildren(spin());
    const s = await guard(() => api('api/status'));
    if (!s) return;
    const dirs = [...s.claude_dirs.map((d) => ({ ...d, agent: 'Claude Code' })), ...s.codex_dirs.map((d) => ({ ...d, agent: 'Codex' }))];
    const lp = s.last_pass || {};
    box.replaceChildren(h('div', { class: 'k-grid' },
      h('div', { class: 'k-card' }, kit.stat((s.requests || 0).toLocaleString(), 'requests')),
      h('div', { class: 'k-card' }, kit.stat((s.sessions || 0).toLocaleString(), 'sessions')),
      h('div', { class: 'k-card' }, kit.stat((s.files || 0).toLocaleString(), 'log files')),
      h('div', { class: 'k-card' }, kit.stat(s.last_ingest ? dt(s.last_ingest) : 'never', 'last read'))),
    h('div', { class: 'k-card' }, h('h2', { text: 'Log folders' }), kit.table(dirs, [
      { label: 'Agent', key: 'agent' }, { label: 'Folder', key: 'path' },
      { label: 'Found', render: (r) => kit.badge(r.exists ? 'found' : 'missing', r.exists ? 'ok' : 'warn') }])),
    h('div', { class: 'k-card' }, h('h2', { text: 'Prices' }),
      h('p', { text: `${s.price_models} models from ${s.price_file}. List API prices in USD per million tokens; subscription plans bill differently.` }),
      s.price_error ? h('p', { class: 'tl-note', text: s.price_error }) : null,
      s.unpriced_models.length ? h('p', { class: 'k-muted', text: 'Unpriced (tokens counted, no cost): ' + s.unpriced_models.join(', ') }) : null),
    h('div', { class: 'k-card' }, h('h2', { text: 'Last read' }),
      h('p', { class: 'k-muted', text: `${lp.files_read || 0} of ${lp.files_seen || 0} files read, ${(lp.lines || 0).toLocaleString()} lines, ${lp.malformed || 0} unreadable lines skipped. Re-reads every ${s.refresh_minutes} minutes. Nothing leaves this PC.` })));
  }

  async function refresh() {
    const btn = document.getElementById('tl-refresh');
    if (btn) btn.disabled = true;
    const r = await guard(() => api('api/refresh', { method: 'POST' }));
    if (btn) btn.disabled = false;
    if (r) toast(r.note || 'Up to date', r.note ? 'info' : 'ok');
    render();
  }

  const views = { dash: dashboard, sessions, budgets, wrapped, status };
  let show;
  function render() { const box = h('div', { class: 'tl-view' }); app.replaceChildren(box); views[state.tab](box); }

  const periodSel = h('select', { class: 'k-select', 'aria-label': 'Period' }, PERIODS.map(([v, l]) => h('option', { value: v, text: l, selected: v === state.period })));
  periodSel.addEventListener('change', () => { state.period = periodSel.value; localStorage.setItem('tl-period', state.period); render(); });
  kit.actions(periodSel, h('button', { class: 'k-btn', id: 'tl-refresh', text: '↻ Refresh', onclick: refresh }));
  show = kit.tabs([['dash', 'Dashboard'], ['sessions', 'Sessions'], ['budgets', 'Budgets'], ['wrapped', 'Wrapped'], ['status', 'Status']], (id) => {
    state.tab = id; periodSel.hidden = id === 'wrapped' || id === 'budgets' || id === 'status'; render();
  });
})();
