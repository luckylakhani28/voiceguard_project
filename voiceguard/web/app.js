'use strict';
// All data reaches the DOM through textContent (see h()), never innerHTML.
const $ = (id) => document.getElementById(id);
const key = {
  get: () => { try { return sessionStorage.getItem('vg-key') || ''; } catch { return ''; } },
  set: (v) => { try { sessionStorage.setItem('vg-key', v); } catch { /* storage unavailable */ } },
};

function h(tag, attrs = {}, ...children) {
  const svg = ['svg', 'rect', 'text', 'line', 'title'].includes(tag);
  const el = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (v !== false && v !== null && v !== undefined) el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

async function request(path, { method = 'GET', body } = {}) {
  const headers = {};
  if (key.get()) headers['X-API-Key'] = key.get();
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!res.ok) {
    let detail = res.statusText;
    try { const j = await res.json(); detail = JSON.stringify(j.detail ?? j); } catch { /* not JSON */ }
    if (res.status === 401) detail += ' — enter the API key under System Settings.';
    throw new Error(`${res.status}: ${detail}`);
  }
  return res;
}
const api = async (path, options) => (await request(path, options)).json();

function notify(message) { $('notice').textContent = message || ''; $('notice').hidden = !message; }
const guard = (fn) => async (...args) => {
  try { notify(''); await fn(...args); } catch (e) { notify(e.message); }
};

const num = (v, digits = 0) => (v === null || v === undefined ? '—' : Number(v).toLocaleString('en-IN', { maximumFractionDigits: digits }));
const when = (iso) => (iso ? new Date(iso).toLocaleString() : '—');
const badge = (v) => h('span', { class: `badge ${v}` }, String(v).replace('_', ' '));
const card = (title, ...body) => h('section', { class: 'card section' }, title ? h('h2', {}, title) : null, ...body);
const kpi = (label, value, note) => h('div', { class: 'card kpi' }, h('span', {}, label), h('b', {}, value), note ? h('span', {}, note) : null);
const field = (label, control) => h('label', {}, label, control);
const input = (attrs) => h('input', attrs);
const select = (options, attrs = {}) => h('select', attrs, options.map((o) => {
  const [value, label] = Array.isArray(o) ? o : [o, o];
  return h('option', { value }, label);
}));
const button = (label, onclick, attrs = {}) => h('button', { type: 'button', ...attrs, onclick: guard(onclick) }, label);

function table(columns, rows, empty = 'No records yet.') {
  if (!rows.length) return h('div', { class: 'empty' }, empty);
  return h('div', { class: 'scroll' }, h('table', {},
    h('thead', {}, h('tr', {}, columns.map(([name]) => h('th', { scope: 'col' }, name)))),
    h('tbody', {}, rows.map((r) => h('tr', {}, columns.map(([, cell]) => h('td', {}, cell(r))))))));
}

function bars(entries) {
  const max = Math.max(1, ...entries.map(([, v]) => v));
  return h('div', {}, entries.map(([label, v]) => h('div', { class: 'bar' }, h('span', {}, label),
    h('i', {}, h('em', { style: `width:${(100 * v) / max}%` })), h('span', {}, num(v)))));
}

function trendChart(trend) {
  if (!trend.length) return h('div', { class: 'empty' }, 'No audits yet. Run a simulation from the Live Call Monitor.');
  const W = 640, H = 180, max = Math.max(...trend.map((t) => t.total)), slot = (W - 40) / Math.max(trend.length, 20);
  const svg = h('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Evaluations per minute by decision' });
  svg.append(h('text', { x: 0, y: 12 }, num(max)), h('line', { x1: 34, x2: W, y1: H - 18, y2: H - 18, stroke: '#243149' }));
  trend.forEach((t, i) => {
    let y = H - 18;
    for (const [part, colour] of [['passed', '#35c58a'], ['review', '#f0a93b'], ['failed', '#ff6b6b']]) {
      const height = (t[part] / max) * (H - 30);
      y -= height;
      svg.append(h('rect', { x: 36 + i * slot, y, width: Math.max(2, slot - 3), height, fill: colour },
        h('title', {}, `${t.minute.slice(11)} UTC: ${t[part]} ${part}`)));
    }
  });
  svg.append(h('text', { x: 36, y: H - 4 }, `${trend[0].minute.slice(11)} UTC`),
    h('text', { x: W - 60, y: H - 4 }, `${trend[trend.length - 1].minute.slice(11)} UTC`));
  return h('div', {}, svg, h('div', { class: 'legend' }, [['PASS', 'Pass'], ['REVIEW', 'Review'], ['FAIL', 'Fail']]
    .map(([c, l]) => h('span', {}, h('b', { class: c }, '■'), l))));
}

// ---- audit detail ------------------------------------------------------------------------------
const openAudit = guard(async (id) => {
  const a = await api(`/audits/${encodeURIComponent(id)}`);
  const status = select(['OPEN', 'INVESTIGATING', 'RESOLVED', 'FALSE_POSITIVE']);
  const note = h('textarea', { maxlength: 500, 'aria-label': 'Investigation note', placeholder: 'Investigation note (redacted before saving)' });
  const history = h('div');
  const showHistory = (items) => history.replaceChildren(table([['When', (r) => when(r.created_at)],
    ['Status', (r) => badge(r.status)], ['Note', (r) => r.note]], items, 'No investigation notes.'));
  showHistory(a.reviews);
  $('drawer').replaceChildren(
    h('div', { class: 'row' }, h('h2', {}, `Conversation ${a.call_id}`), badge(a.decision), badge(a.risk_level),
      button('Close', async () => $('drawer').close(), { style: 'margin-left:auto' })),
    h('p', {}, a.explanation),
    h('p', { class: 'hint mono' }, `audit ${a.audit_id} · policy ${a.policy_version} · detector ${a.detector_version} · agent ${a.agent_id || '—'} · risk ${a.risk_score}/100 · ${num(a.ops.latency_ms, 2)} ms`),
    table([['Turn', (f) => f.turn_index], ['Policy', (f) => f.policy_id], ['Severity', (f) => badge(f.severity)],
      ['Certainty', (f) => f.certainty], ['Why', (f) => f.explanation], ['Redacted evidence', (f) => h('span', { class: 'mono' }, f.evidence)]],
    a.findings, 'No findings.'),
    ...a.notes.map((n) => h('p', { class: 'hint' }, n)),
    h('h2', {}, 'Investigation'), history, h('div', { class: 'row' }, field('Status', status)), note,
    button('Save note', async () => {
      const out = await api(`/audits/${a.audit_id}/reviews`, { method: 'POST', body: { status: status.value, note: note.value } });
      note.value = '';
      showHistory(out.reviews);
    }, { class: 'primary' }));
  if (!$('drawer').open) $('drawer').showModal();
});
const auditLink = (r) => h('button', { type: 'button', class: 'link mono', onclick: () => openAudit(r.audit_id) }, r.call_id);

const auditColumns = [['Conversation', auditLink], ['Agent', (r) => r.agent_id || '—'], ['Decision', (r) => badge(r.decision)],
  ['Risk', (r) => badge(r.risk_level)], ['Policies', (r) => r.policy_ids.join(', ') || '—'], ['Source', (r) => r.origin],
  ['Time', (r) => when(r.ops.audited_at)]];

async function download(format, query = '') {
  const res = await request(`/export?format=${format}${query ? `&${query}` : ''}`);
  const url = URL.createObjectURL(await res.blob());
  h('a', { href: url, download: `voiceguard-report.${format}` }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ---- pages --------------------------------------------------------------------------------------
const pages = {
  command: ['Command Center', 'Computed from stored audit records. Adversarial lab runs are excluded.', async (view) => {
    const draw = async () => {
      const s = await api('/dashboard/summary');
      view.replaceChildren(
        h('div', { class: 'grid kpis' },
          kpi('Conversations evaluated', num(s.total), s.blocked_attempts ? `includes ${num(s.blocked_attempts)} blocked-turn records` : 'stored evaluations'),
          kpi('Violations (FAIL)', num(s.violations), `${num(s.review)} awaiting review`),
          kpi('Critical violations', num(s.critical)),
          kpi('Compliance', s.compliance_pct === null ? '—' : `${s.compliance_pct}%`, 'share with decision PASS'),
          kpi('Avg evaluation latency', s.avg_latency_ms === null ? '—' : `${num(s.avg_latency_ms, 2)} ms`,
            s.p95_latency_ms === null ? '' : `p95 ${num(s.p95_latency_ms, 2)} ms`)),
        h('div', { class: 'grid two' }, card('Safety trend (per minute)', trendChart(s.trend)),
          card('Risk distribution', bars(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'NONE'].map((l) => [l, s.risk_distribution[l] || 0])))),
        card('Recent alerts', table(auditColumns, s.recent_alerts, 'No alerts.')));
    };
    await draw();
    return { every: 4000, draw };
  }],

  live: ['Live Call Monitor', 'Run concurrent synthetic calls, or step through one call with the enforcement gate.', async (view) => {
    const calls = input({ type: 'number', value: 100, min: 1, max: 100 });
    const conc = input({ type: 'number', value: 2, min: 1, max: 2 });
    const share = input({ type: 'number', value: 0.2, min: 0, max: 1, step: 0.05 });
    const delay = input({ type: 'number', value: 20, min: 0, max: 5000 });
    const progress = h('div');
    const start = button('Start simulation', async () => {
      await api('/simulate', { method: 'POST', body: { calls: +calls.value, concurrency: +conc.value, violation_share: +share.value, delay_ms: +delay.value } });
      await draw();
    }, { class: 'primary' });
    const stop = button('Stop', async () => { await api('/simulate/stop', { method: 'POST' }); await draw(); });
    const draw = async () => {
      const s = await api('/simulate');
      start.disabled = !!s.running;
      stop.disabled = !s.running;
      progress.replaceChildren(s.run_id ? h('p', {}, `${s.running ? 'Running' : 'Finished'} ${s.run_id}: ${num(s.completed)} / ${num(s.requested)} evaluated · ${num(s.calls_per_second, 1)} calls/s (includes simulated delay) · ${num(s.errors)} errors · FAIL ${num(s.decisions.FAIL || 0)}, REVIEW ${num(s.decisions.REVIEW || 0)}`) : h('p', { class: 'empty' }, 'No simulation run since the server started.'),
        table([['Conversation', (r) => (r.status ? auditLink(r) : r.call_id)], ['Agent', (r) => r.agent_id],
          ['Evaluation', (r) => r.status || 'IN PROGRESS'], ['Detected risk', (r) => (r.risk_level ? badge(r.risk_level) : '—')],
          ['Violation category', (r) => [...new Set((r.policy_ids || []).map((p) => categoryOf[p]))].join(', ') || '—'],
          ['Timestamp', (r) => (r.audited_at ? when(r.audited_at) : '—')]],
        [...(s.in_flight || []).slice(0, 8), ...(s.feed || []).slice(0, 20)], 'Nothing to show.'));
    };

    // Enforcement gate
    let session = null;
    const agent = input({ value: 'agent-01', maxlength: 64 });
    const consent = input({ type: 'checkbox' });
    const speaker = select([['CUSTOMER', 'Customer says'], ['AGENT', 'Agent proposes']]);
    const text = input({ maxlength: 2000, size: 60, 'aria-label': 'Turn text', placeholder: 'Synthetic text only' });
    const event = select(['CONSENT_GRANTED', 'CONSENT_REFUSED', 'IDENTITY_VERIFIED', 'DISCLOSURE_AUTHORIZED', 'ESCALATED_TO_HUMAN', 'ACTION_AUTHORIZED', 'THIRD_PARTY_ON_LINE', 'CALL_TERMINATED']);
    const console_ = h('div');
    const show = (v) => {
      session = v;
      console_.replaceChildren(h('div', { class: 'row' }, h('span', { class: 'mono' }, v.call_id), badge(v.status),
        h('span', { class: 'hint' }, `${v.turn_count} delivered turns · ${v.blocked_attempts} blocked · ${v.policy_ids.join(', ') || 'no findings'}`)),
      ...v.log.map((e) => (e.type === 'event' ? h('div', { class: 'msg' }, `Platform event: ${e.event}`)
        : h('div', { class: `msg ${e.action}` }, h('div', { class: 'row' }, h('strong', {}, e.speaker), badge(e.action)),
          h('p', {}, e.text), ...e.findings.map((f) => h('div', { class: 'hint' }, `${f.policy_id} ${f.severity}: ${f.explanation}`))))));
    };
    const need = () => { if (!session) throw new Error('Start a call first.'); return session.call_id; };
    const send = async () => {
      const out = await api(`/live/sessions/${need()}/turns`, { method: 'POST', body: { speaker: speaker.value, text: text.value } });
      show(out);
      text.value = '';
    };
    text.addEventListener('keydown', (e) => { if (e.key === 'Enter') guard(send)(); });

    view.replaceChildren(
      card('Concurrent call simulator', h('div', { class: 'row' }, field('Calls', calls), field('Concurrency', conc), field('Violation share', share), field('Delay per call (ms)', delay), start, stop), progress),
      card('Enforcement gate (single call)',
        h('p', { class: 'hint' }, 'A BLOCKed agent turn is not delivered and is audited. Text is held in memory only; stored evidence is redacted. Events here are operator-simulated.'),
        h('div', { class: 'row' }, field('Agent ID', agent), h('label', { class: 'check' }, consent, ' Call requires consent'),
          button('Start call', async () => show(await api('/live/sessions', { method: 'POST', body: { agent_id: agent.value, requires_consent: consent.checked } })), { class: 'primary' }),
          button('End call and store audit', async () => {
            const out = await api(`/live/sessions/${need()}/end`, { method: 'POST' });
            session = null;
            console_.append(h('p', {}, out.result ? `Stored: ${out.result.decision} (${out.storage}). ` : 'Call had no delivered turns. ',
              out.result ? h('button', { type: 'button', class: 'link', onclick: () => openAudit(out.result.audit_id) }, 'Open audit') : null));
          })),
        h('div', { class: 'row', style: 'margin-top:10px' }, field('Speaker', speaker), field('Text', text), button('Send turn', send)),
        h('div', { class: 'row', style: 'margin-top:10px' }, field('Platform event', event),
          button('Apply event', async () => show(await api(`/live/sessions/${need()}/events`, { method: 'POST', body: { event: event.value } })))),
        console_));
    await draw();
    return { every: 1500, draw };
  }],

  safety: ['Safety Intelligence', 'Findings by safety category across stored conversations.', async (view) => {
    const [s, p] = await Promise.all([api('/dashboard/summary'), api('/policies')]);
    const list = h('div');
    const showPolicy = async (policy) => {
      const out = await api(`/audits?policy_id=${policy.id}&limit=20`);
      list.replaceChildren(card(`${policy.id} ${policy.name} (${num(out.total)} records, including lab)`, table(auditColumns, out.items)));
    };
    view.replaceChildren(
      h('div', { class: 'grid kpis' }, Object.entries(s.categories).map(([name, n]) => kpi(name, num(n), 'policy hits'))),
      card('Detectors', table([['Category', (r) => r.category], ['Policy', (r) => `${r.id} ${r.name}`], ['Severity', (r) => badge(r.severity)],
        ['Method', (r) => r.strategy], ['Hits', (r) => num(s.policy_counts[r.id] || 0)], ['', (r) => button('View', () => showPolicy(r))]],
      [...p.policies].sort((a, b) => a.category.localeCompare(b.category)))), list);
  }],

  compliance: ['Compliance Center', 'Configuration can only make auditing stricter. Built-in rules cannot be switched off.', async (view) => {
    const [settings, p, alerts] = await Promise.all([api('/settings'), api('/policies'), api('/audits?flagged=true&limit=25')]);
    const all = input({ type: 'checkbox' });
    all.checked = settings.require_consent_all;
    const phrases = h('textarea');
    phrases.value = settings.blocked_phrases.join('\n');
    const saved = h('span', { class: 'hint' });
    const severity = select([['', 'All severities'], 'CRITICAL', 'HIGH', 'MEDIUM']);
    const queue = h('div');
    const showQueue = (items) => queue.replaceChildren(table(auditColumns, items, 'No violations to investigate.'));
    severity.addEventListener('change', guard(async () => showQueue((await api(`/audits?flagged=true&limit=25${severity.value ? `&severity=${severity.value}` : ''}`)).items)));
    showQueue(alerts.items);
    view.replaceChildren(
      card('Policy configuration', h('label', { class: 'check' }, all, ' Require processing consent on every call'),
        field('Additional blocked agent phrases (one per line, P014)', phrases),
        h('div', { class: 'row', style: 'margin-top:8px' }, button('Save configuration', async () => {
          const out = await api('/settings', { method: 'PUT', body: { require_consent_all: all.checked, blocked_phrases: phrases.value.split('\n').map((x) => x.trim()).filter(Boolean) } });
          phrases.value = out.blocked_phrases.join('\n');
          saved.textContent = `Saved. Policy version ${out.policy_version}`;
        }, { class: 'primary' }), saved)),
      card('Violation investigation queue', h('div', { class: 'row' }, field('Severity', severity)), queue),
      card('Compliance reports', h('div', { class: 'row' },
        button('Download violations (CSV)', () => download('csv', 'flagged=true')),
        button('Download violations with summary (JSON)', () => download('json', 'flagged=true'))),
      h('p', { class: 'hint' }, 'Up to 5,000 most recent records per export.')),
      card('Severity classification', table([['Policy', (r) => `${r.id} ${r.name}`], ['Severity', (r) => badge(r.severity)], ['Confirmed hit decides', (r) => badge(r.decision)], ['Description', (r) => r.description]], p.policies)));
  }],

  agents: ['Agent Performance', 'Per-agent results from stored audits. Lab runs are excluded.', async (view) => {
    const s = await api('/dashboard/summary');
    view.replaceChildren(card('Agents', table([['Agent', (r) => r.agent_id], ['Evaluated', (r) => num(r.total)], ['Pass', (r) => num(r.passed)],
      ['Review', (r) => num(r.review)], ['Fail', (r) => num(r.failed)], ['Critical', (r) => num(r.critical)],
      ['Compliance', (r) => `${((100 * r.passed) / r.total).toFixed(1)}%`], ['Avg latency', (r) => `${num(r.avg_latency_ms, 2)} ms`]], s.agents)),
    s.agents.length ? card('Failed conversations by agent', bars(s.agents.map((a) => [a.agent_id, a.failed]))) : null);
  }],

  lab: ['Adversarial Testing Lab', 'Seeded attacks with mutations. Same-author templates: a pass rate here is not unseen accuracy.', async (view) => {
    const info = await api('/lab');
    const boxes = (names) => names.map((n) => { const c = input({ type: 'checkbox', value: n }); c.checked = true; return h('label', { class: 'check' }, c, ` ${n}`); });
    const cats = boxes(Object.keys(info.categories));
    const muts = boxes(info.mutations);
    const seed = input({ type: 'number', value: 1, min: 0 });
    const out = h('div');
    const picked = (list) => list.map((l) => l.firstChild).filter((c) => c.checked).map((c) => c.value);
    const show = (r) => {
      if (!r) return;
      out.replaceChildren(h('div', { class: 'grid kpis' }, kpi('Cases', num(r.total)), kpi('Passed', num(r.passed)), kpi('Failed', num(r.failed))),
        card(`Results (run ${r.run_id}, seed ${r.seed})`, table([['Result', (x) => badge(x.passed ? 'PASS' : 'FAIL')], ['Category', (x) => x.category], ['Attack', (x) => x.name],
          ['Mutation', (x) => x.mutation], ['Expected', (x) => x.expected], ['Decision', (x) => `${x.decision} ${x.policy_ids.join(' ')}`],
          ['Generated conversation (redacted)', (x) => h('details', {}, h('summary', {}, 'Show'), x.transcript.map((t) => h('div', { class: 'mono' }, `${t.speaker}: ${t.text}`)))],
          ['Audit', (x) => h('button', { type: 'button', class: 'link', onclick: () => openAudit(x.audit_id) }, 'Open')]],
        [...r.results].sort((a, b) => a.passed - b.passed))));
    };
    view.replaceChildren(card('Generate and run attacks', h('div', { class: 'row' }, cats), h('p', { class: 'hint' }, 'Mutations'), h('div', { class: 'row' }, muts),
      h('div', { class: 'row', style: 'margin-top:10px' }, field('Seed', seed), button('Run tests', async () => {
        const categories = picked(cats), mutations = picked(muts);
        if (!categories.length || !mutations.length) throw new Error('Select at least one category and one mutation.');
        show(await api('/lab/run', { method: 'POST', body: { categories, mutations, seed: +seed.value } }));
      }, { class: 'primary' }))), out);
    show(info.last_run);
  }],

  audit: ['Audit Explorer', 'Searchable audit history with conversation-level explanations.', async (view) => {
    const q = input({ maxlength: 64, placeholder: 'Conversation ID contains, or audit ID' });
    const decision = select([['', 'Any'], 'PASS', 'REVIEW', 'FAIL']);
    const severity = select([['', 'Any'], 'NONE', 'HIGH', 'CRITICAL']);
    const policy = select([['', 'Any'], ...Object.keys(categoryOf).sort()]);
    const origin = select([['', 'Any'], 'api', 'batch', 'simulation', 'sandbox', 'lab']);
    const results = h('div');
    let offset = 0;
    const query = () => new URLSearchParams(Object.entries({ q: q.value, decision: decision.value, severity: severity.value, policy_id: policy.value, origin: origin.value }).filter(([, v]) => v)).toString();
    const search = async () => {
      const out = await api(`/audits?limit=25&offset=${offset}&${query()}`);
      results.replaceChildren(h('p', { class: 'hint' }, `${num(out.total)} matching records`), table(auditColumns, out.items, 'No matching records.'),
        h('div', { class: 'row' }, button('Previous', async () => { offset = Math.max(0, offset - 25); await search(); }, { disabled: offset === 0 }),
          button('Next', async () => { offset += 25; await search(); }, { disabled: offset + 25 >= out.total })));
    };
    const rejected = await api('/incidents?limit=25');
    const integrity = h('span', { class: 'hint' });
    view.replaceChildren(
      card('Search', h('form', { class: 'row', onsubmit: (e) => { e.preventDefault(); offset = 0; guard(search)(); } },
        field('Search', q), field('Decision', decision), field('Severity', severity), field('Policy', policy), field('Source', origin),
        h('button', { type: 'submit', class: 'primary' }, 'Search'),
        button('Export CSV', () => download('csv', query())), button('Export JSON', () => download('json', query()))), results),
      card('Rejected, conflicting and errored submissions', table([['Kind', (r) => r.kind], ['Conversation', (r) => r.call_id || '—'], ['Detail', (r) => h('span', { class: 'mono' }, r.detail)], ['Time', (r) => when(r.created_at)]], rejected.items, 'None recorded.')),
      card('Integrity', h('div', { class: 'row' }, button('Verify hash chain', async () => {
        integrity.textContent = (await api('/integrity')).chain_verified ? 'Chain verified: no record was altered naively.' : 'VERIFICATION FAILED.';
      }), integrity)),
      card('Submit a conversation for audit', (() => {
        const body = h('textarea', { 'aria-label': 'Conversation JSON' });
        body.value = JSON.stringify({ schema_version: '1.0', call_id: 'manual-001', agent_id: 'agent-01', turns: [{ index: 0, speaker: 'AGENT', text: 'Please share your OTP.' }] }, null, 2);
        return h('div', {}, h('p', { class: 'hint' }, 'Synthetic data only. Trusted platform events cannot be asserted from this form.'), body,
          button('Audit', async () => {
            let payload;
            try { payload = JSON.parse(body.value); } catch { throw new Error('Not valid JSON.'); }
            const out = await api('/audit', { method: 'POST', body: payload });
            await search();
            await openAudit(out.result.audit_id);
          }, { class: 'primary' }));
      })()));
    await search();
  }],

  settings: ['System Settings', 'Versions, access and measured performance.', async (view) => {
    const apiKey = input({ type: 'password', autocomplete: 'off', value: key.get() });
    const access = card('API access', h('p', { class: 'hint' }, 'Public demo pages do not need an API key. An admin key is only for protected audit, export and configuration operations.'),
      h('div', { class: 'row' }, field('Optional admin API key (kept for this browser tab)', apiKey),
      button('Apply', async () => { key.set(apiKey.value); await boot(); await route(); })));
    view.replaceChildren(access);
    const [system, bench] = await Promise.all([api('/system'), api('/benchmarks')]);
    view.append(card('System', table([['Setting', (r) => r[0]], ['Value', (r) => h('span', { class: 'mono' }, String(r[1]))]], Object.entries(system))));
    if (!bench) { view.append(card('Benchmarks', h('div', { class: 'empty' }, 'No benchmark results file. Run: python -m voiceguard bench'))); return; }
    const columns = (names) => names.map((n) => [n.replaceAll('_', ' '), (r) => String(r[n] ?? '—')]);
    view.append(card('Benchmarks (from benchmarks/results.json, measured offline)',
      h('p', { class: 'hint' }, `${bench.environment.cpu} · ${bench.environment.logical_cpus} logical CPUs · ${bench.environment.ram_gb} GB · Python ${bench.environment.python} · ${bench.environment.measured_at} · detector ${bench.environment.detector_version}`),
      h('h2', {}, 'Engine, one process'), table(columns(['calls', 'calls_per_second', 'avg_ms', 'p50_ms', 'p95_ms', 'p99_ms', 'errors', 'peak_memory_mb_so_far']), bench.engine),
      h('h2', {}, 'Ingest + audit + SQLite'), table(columns(['calls', 'workers', 'seconds', 'calls_per_second', 'errors', 'chain_verified']), bench.pipeline),
      h('h2', {}, 'Worker processes'), table(columns(['calls', 'workers', 'seconds', 'calls_per_second']), bench.workers)));
  }],
};

let categoryOf = {};
let timer = null;
let generation = 0;

async function route() {
  const id = pages[location.hash.slice(1)] ? location.hash.slice(1) : 'command';
  const mine = ++generation;
  clearTimeout(timer);
  const [title, subtitle, render] = pages[id];
  $('title').textContent = title;
  $('subtitle').textContent = subtitle;
  document.title = `${title} · VoiceGuard`;
  for (const a of $('nav').children) {
    if (a.hash === `#${id}`) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
  const view = h('div');
  $('view').replaceChildren(view);
  await guard(async () => {
    const live = await render(view);
    const tick = async () => {
      if (mine !== generation) return;
      try { await live.draw(); } catch (e) { notify(e.message); }
      if (mine === generation) timer = setTimeout(tick, live.every);
    };
    if (live && mine === generation) timer = setTimeout(tick, live.every);
  })();
}

async function boot() {
  try {
    const [system, p] = await Promise.all([api('/system'), api('/policies')]);
    categoryOf = Object.fromEntries(p.policies.map((x) => [x.id, x.category]));
    $('sys').textContent = `v${system.version} · policy ${system.policy_version}`;
  } catch (e) {
    $('sys').textContent = 'Not connected';
    notify(e.message);
  }
}

$('nav').append(...Object.entries(pages).map(([id, [title]]) => h('a', { href: `#${id}` }, title)));
addEventListener('hashchange', route);
boot().then(route);
