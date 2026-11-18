// Run offline: node --experimental-vm-modules --test tests/test_ui_resume.mjs
// Evaluate the shipped component with minimal hook/SDK adapters. No browser,
// account, package install, network request, or production source rewrite is used.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { createContext, SourceTextModule, SyntheticModule } from 'node:vm';

const source = await readFile(new URL('../ui/index.mjs', import.meta.url), 'utf8');
const BASE = '/api/apps/virtual-working-engineer';
const deferred = () => {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
};
const job = (id, status = 'completed', kind = 'brief', answer = id) => ({
  id, status, kind, phase: 'reading_sources', created_at: '2026-10-15T08:00:00Z',
  result: { answer },
});
const summary = ({ result, ...value }) => value;
const children = node => node && typeof node === 'object'
  ? [node.props?.children].flat(Infinity).filter(value => value != null && value !== false)
  : [];
const walk = function* (node) {
  if (Array.isArray(node)) { for (const child of node) yield* walk(child); return; }
  if (node == null || node === false) return;
  yield node;
  for (const child of children(node)) yield* walk(child);
};
const text = node => {
  if (node == null || node === false) return '';
  if (Array.isArray(node)) return node.map(text).join('');
  if (typeof node !== 'object') return String(node);
  // Markdown is a presentation child; inspect its actual supplied answer.
  if (node.type?.name === 'Markdown') return node.props.text || '';
  return children(node).map(text).join('');
};
const sameDeps = (a, b) => Array.isArray(a) && Array.isArray(b)
  && a.length === b.length && a.every((value, index) => Object.is(value, b[index]));
// Expand the actual stateless presentation children so selector tests exercise
// their real handlers and labels. Dictation owns hooks and stays isolated here.
const expand = node => {
  if (Array.isArray(node)) return node.map(expand);
  if (!node || typeof node !== 'object') return node;
  if (typeof node.type === 'function' && ['Button','Icon','SettingsSaveStatus','TeamsCoverage','ChatsCoverage','ChatLeaveReview','ChatReceipt','CoverageSelect','EmailTriage','EmailCleanup','EmailActions','EmailChoices','EmailActionReceipt','MeetingsReview','MeetingResponseReceipt','MeetingBatchStatus','DataView','Item'].includes(node.type.name)) return expand(node.type(node.props));
  return { ...node, props: { ...node.props, children: expand(node.props.children) } };
};

async function mount({ overview, details = {}, get, post } = {}) {
  let cursor = 0, dirty = false, tree, alive = true, now = 0, timerId = 0, updatesAfterUnmount = 0;
  const slots = [], effects = [], timers = new Map(), reads = [], writes = [], copies = [];
  const api = {
    async get(path) {
      reads.push(path);
      if (get) return get(path);
      if (path === BASE + '/overview') return typeof overview === 'function' ? overview() : overview;
      const id = decodeURIComponent(path.slice((BASE + '/runs/').length));
      assert.ok(details[id], 'Unexpected detail read: ' + path);
      return { job: details[id] };
    },
    async post(path, payload) {
      writes.push({ path, payload });
      assert.ok(post, 'Restoration must not create a new run');
      return post(path, payload);
    },
  };
  const hooks = {
    useState(initial) {
      const index = cursor++;
      if (!slots[index]) slots[index] = { value: typeof initial === 'function' ? initial() : initial };
      const set = next => {
        if (!alive) updatesAfterUnmount++;
        const value = typeof next === 'function' ? next(slots[index].value) : next;
        if (!Object.is(value, slots[index].value)) { slots[index].value = value; dirty = true; }
      };
      return [slots[index].value, set];
    },
    useRef(initial) {
      const index = cursor++;
      if (!slots[index]) slots[index] = { current: initial };
      return slots[index];
    },
    useCallback(callback, deps) {
      const index = cursor++;
      if (!slots[index] || !sameDeps(slots[index].deps, deps)) slots[index] = { callback, deps };
      return slots[index].callback;
    },
    useEffect(effect, deps) {
      const index = cursor++;
      if (!slots[index] || !sameDeps(slots[index].deps, deps)) {
        effects.push(() => {
          slots[index]?.cleanup?.();
          slots[index] = { deps, cleanup: effect() };
        });
      }
    },
  };
  const schedule = (callback, delay = 0, interval = false) => {
    const id = ++timerId;
    timers.set(id, { callback, due: now + delay, delay, interval });
    return id;
  };
  const context = createContext({
    window: {}, navigator: { clipboard: { writeText: async value => { copies.push(value); } } }, URL, Date, console,
    setTimeout: (callback, delay) => schedule(callback, delay),
    clearTimeout: id => timers.delete(id),
    setInterval: (callback, delay) => schedule(callback, delay, true),
    clearInterval: id => timers.delete(id),
  });
  const React = { createElement: (type, props, ...values) => ({
    type, props: { ...(props || {}), children: values },
  }) };
  const reactModule = new SyntheticModule(['default', ...Object.keys(hooks)], function () {
    this.setExport('default', React);
    for (const [name, value] of Object.entries(hooks)) this.setExport(name, value);
  }, { context });
  const sdkModule = new SyntheticModule(['useAppApi', 'useAppInfo', 'useNavigate'], function () {
    this.setExport('useAppApi', () => api);
    this.setExport('useAppInfo', () => ({ version: 'test' }));
    this.setExport('useNavigate', () => () => {});
  }, { context });
  const componentModule = new SourceTextModule(source, { context, identifier: 'ui/index.mjs' });
  await componentModule.link(specifier => {
    if (specifier === 'react') return reactModule;
    if (specifier === '@kirocrew/app-sdk') return sdkModule;
    throw new Error('Unexpected dependency: ' + specifier);
  });
  await componentModule.evaluate();
  const render = () => {
    if (!alive) return;
    cursor = 0;
    dirty = false;
    tree = expand(componentModule.namespace.default());
    for (const effect of effects.splice(0)) effect();
  };
  // Drain promise continuations and batched renders without waiting on deferred
  // requests. This permits deliberate out-of-order API completion in tests.
  const flush = async () => {
    for (let i = 0; i < 30; i++) {
      await Promise.resolve();
      if (dirty) render();
    }
  };
  render();
  return {
    api, reads, writes, copies, flush,
    get tree() { return tree; },
    get text() { return text(tree); },
    get timers() { return timers.size; },
    get updatesAfterUnmount() { return updatesAfterUnmount; },
    find(predicate) { return [...walk(tree)].filter(node => node && typeof node === 'object' && predicate(node)); },
    button(label) {
      const found = this.find(node => (node.type === 'button' || node.type?.name === 'Button') && text(node) === label);
      assert.ok(found.length, 'Button not found: ' + label);
      return found[0];
    },
    select(label) {
      const found = this.find(node => node.type === 'select' && node.props['aria-label'] === label);
      assert.ok(found.length, 'Select not found: ' + label);
      return found[0];
    },
    async change(node, value) {
      assert.ok(!node.props.disabled, 'Cannot change a disabled choice');
      const result = node.props.onChange({ target: { value } });
      await flush();
      return result;
    },
    async click(node) {
      assert.ok(!node.props.disabled, 'Cannot click a disabled action');
      const result = node.props.onClick();
      await flush();
      return result;
    },
    async advance(milliseconds) {
      const target = now + milliseconds;
      for (;;) {
        const next = [...timers.entries()].filter(([, timer]) => timer.due <= target)
          .sort((a, b) => a[1].due - b[1].due)[0];
        if (!next) break;
        const [id, timer] = next;
        now = timer.due;
        timers.delete(id);
        if (timer.interval) timers.set(id, { ...timer, due: now + timer.delay });
        timer.callback();
        await flush();
      }
      now = target;
      await flush();
    },
    unmount() {
      alive = false;
      for (const slot of slots) slot?.cleanup?.();
    },
  };
}

test('returning to the app resumes active work and later shows its completed answer without POST', async () => {
  const active = job('active', 'running', 'brief', '');
  const older = job('older', 'completed', 'brief', 'Older answer');
  const newer = job('newer', 'completed', 'request', 'A newer completed answer');
  const rewrite = job('rewrite', 'running', 'rewrite', 'Dictation text');
  const state = { ok: true, jobs: [rewrite, newer, summary(active), summary(older)] };
  const first = await mount({ overview: state, details: { active, newer, older, rewrite } });
  await first.flush();
  assert.ok(first.reads.includes(BASE + '/runs/active'));
  assert.ok(!first.reads.includes(BASE + '/runs/rewrite'));
  assert.match(first.text, /background/i);
  assert.ok(first.button('Brief in progress').props.disabled);
  assert.equal(first.writes.length, 0);
  first.unmount();
  assert.equal(first.timers, 0, 'Unmount must cancel the next poll');

  const completed = job('active', 'completed', 'brief', 'Your restored daily brief.');
  const second = await mount({
    overview: { ok: true, jobs: [summary(completed), summary(older)] },
    details: { active: completed, older },
  });
  await second.flush();
  assert.match(second.text, /Your restored daily brief\./);
  assert.ok(!second.button('Refresh my brief').props.disabled);
  assert.equal(second.writes.length, 0);
  second.unmount();
});

test('restoration chooses the latest useful result when the newest job is a rewrite', async () => {
  const rewrite = job('rewrite', 'completed', 'rewrite', 'Rewritten prompt');
  const latest = job('latest', 'completed', 'brief', 'Latest saved brief.');
  const older = job('older', 'completed', 'brief', 'Older saved brief.');
  const app = await mount({
    overview: { ok: true, jobs: [summary(rewrite), summary(latest), summary(older)] },
    details: { rewrite, latest, older },
  });
  await app.flush();
  assert.match(app.text, /Latest saved brief\./);
  assert.doesNotMatch(app.text, /Older saved brief\.|Rewritten prompt/);
  assert.deepEqual(app.reads.filter(path => path.includes('/runs/')), [BASE + '/runs/latest']);
  assert.equal(app.writes.length, 0);
  app.unmount();
});

test('the initial overview blocks new runs while restoration is unresolved', async () => {
  const pending = deferred();
  const app = await mount({ get: path => {
    assert.equal(path, BASE + '/overview');
    return pending.promise;
  } });
  assert.ok(app.button('Build my brief').props.disabled);
  assert.match(app.text, /Loading your workspace/);
  assert.equal(app.writes.length, 0);
  pending.resolve({ ok: true, jobs: [] });
  await app.flush();
  assert.ok(!app.button('Build my brief').props.disabled);
  app.unmount();

test('prose voice fields expose a visible Improve wording action wired to the rewrite backend and editing the same field', async () => {
  const app = await mount({ overview: { ok: true, jobs: [] } });
  await app.flush();
  // The hero prompt is a prose field: it has a dictation mic labelled "Dictate"
  // (idle) and an Improve wording control beside it, wired to the rewrite backend.
  const prompt = app.find(node => node.type?.name === 'Dictation' && node.props.placeholder.includes('What do I need to prepare'))[0];
  assert.ok(prompt, 'hero prompt dictation field present');
  const improve = app.find(node => node.type?.name === 'ImproveWording');
  assert.equal(improve.length, 1, 'exactly one Improve wording control (beside the hero prose prompt)');
  assert.equal(typeof improve[0].props.improve, 'function', 'Improve wording reuses the rewrite backend');
  assert.equal(improve[0].props.onChange, prompt.props.onChange, 'Improve wording edits the same prose field');
  app.unmount();
});
});

test('a slow poll completes before another poll is scheduled and its result is retained', async () => {
  const initial = job('brief', 'running', 'brief', '');
  const completed = job('brief', 'completed', 'brief', 'Finished after a slow poll.');
  const slowOverview = deferred(), slowDetail = deferred();
  let overviews = 0, detailReads = 0;
  const app = await mount({ get: path => {
    if (path === BASE + '/overview') {
      overviews++;
      return overviews === 1 ? { ok: true, jobs: [summary(initial)] } : slowOverview.promise;
    }
    assert.equal(path, BASE + '/runs/brief');
    detailReads++;
    return detailReads === 1 ? { job: initial } : slowDetail.promise;
  } });
  await app.flush();
  await app.advance(3500);
  assert.equal(overviews, 2);
  await app.advance(14000);
  assert.equal(overviews, 2, 'A pending overview must not overlap another poll');
  slowOverview.resolve({ ok: true, jobs: [summary(completed)] });
  await app.flush();
  await app.advance(14000);
  assert.equal(overviews, 2, 'A pending detail must also hold the next poll');
  slowDetail.resolve({ job: completed });
  await app.flush();
  assert.match(app.text, /Finished after a slow poll\./);
  assert.equal(app.writes.length, 0);
  app.unmount();
});

test('a late history response cannot replace a more recent selection', async () => {
  const latest = job('latest', 'completed', 'brief', 'Latest initial answer.');
  const first = job('first', 'completed', 'request', 'First history answer.');
  const second = job('second', 'completed', 'request', 'Second history answer.');
  const pendingFirst = deferred(), pendingSecond = deferred();
  const app = await mount({ get: path => {
    if (path === BASE + '/overview') return { ok: true, jobs: [latest, first, second].map(summary) };
    if (path.endsWith('/latest')) return { job: latest };
    if (path.endsWith('/first')) return pendingFirst.promise;
    if (path.endsWith('/second')) return pendingSecond.promise;
    throw new Error('Unexpected read: ' + path);
  } });
  await app.flush();
  await app.click(app.button('History'));
  const history = app.find(node => node.props.className === 'vwe-history');
  assert.equal(history.length, 3);
  // Keep both visible history button closures, then deliberately resolve their
  // requests in reverse order as a user changes selection quickly.
  const firstAction = history.find(node => node.props.key === 'first').props.onClick();
  const secondAction = history.find(node => node.props.key === 'second').props.onClick();
  pendingSecond.resolve({ job: second });
  await secondAction;
  await app.flush();
  assert.match(app.text, /Second history answer\./);
  pendingFirst.resolve({ job: first });
  await firstAction;
  await app.flush();
  assert.match(app.text, /Second history answer\./);
  assert.doesNotMatch(app.text, /First history answer\./);
  await app.advance(3500);
  assert.ok(app.reads.at(-1).endsWith('/second'), 'Polling must keep the explicit history selection');
  assert.equal(app.writes.length, 0);
  app.unmount();
});


test('a busy conflict reconnects to the existing active run without retrying the POST', async () => {
  const active = job('existing', 'running', 'brief', '');
  let overviewReads = 0;
  const conflict = new Error('A run is already active.');
  conflict.status = 409;
  const app = await mount({
    get: path => {
      if (path === BASE + '/overview') return {
        ok: true, jobs: ++overviewReads === 1 ? [] : [summary(active)],
      };
      assert.equal(path, BASE + '/runs/existing');
      return { job: active };
    },
    post: () => { throw conflict; },
  });
  await app.flush();
  await app.click(app.button('Build my brief'));
  assert.equal(app.writes.length, 1);
  assert.ok(app.reads.includes(BASE + '/runs/existing'));
  assert.match(app.text, /background/i);
  assert.ok(app.button('Brief in progress').props.disabled);
  app.unmount();
});

test('late detail completion after leaving the app does not update state or resume polling', async () => {
  const active = job('active', 'running', 'brief', '');
  const pending = deferred();
  const app = await mount({ get: path => {
    if (path === BASE + '/overview') return { ok: true, jobs: [summary(active)] };
    assert.equal(path, BASE + '/runs/active');
    return pending.promise;
  } });
  await app.flush();
  app.unmount();
  pending.resolve({ job: job('active', 'completed', 'brief', 'Completed after leaving.') });
  await app.flush();
  assert.equal(app.updatesAfterUnmount, 0);
  assert.equal(app.timers, 0);
  assert.equal(app.writes.length, 0);
});

const operationJob = (operation, input, data) => ({
  ...job('coverage-read', 'completed', 'operation', ''), operation,
  result: { sources: [{ operation, input, data }] },
});
const plain = value => JSON.parse(JSON.stringify(value));
const mergeSettings=(settings,patch)=>{
  const {team_rule,channel_rule,remove_channel_rule,...rest}=plain(patch),next={...settings,...rest};
  if(team_rule){next.team_rules=[...(settings.team_rules || []).filter(rule=>rule.team_id!==team_rule.team_id),team_rule];next.team_ids=(settings.team_ids || []).filter(id=>id!==team_rule.team_id);}
  if(channel_rule)next.channel_rules=[...(settings.channel_rules || []).filter(rule=>rule.team_id!==channel_rule.team_id || rule.channel_id!==channel_rule.channel_id),channel_rule];
  if(remove_channel_rule)next.channel_rules=(settings.channel_rules || []).filter(rule=>rule.team_id!==remove_channel_rule.team_id || rule.channel_id!==remove_channel_rule.channel_id);
  return next;
};

test('a team can be left to Teams, overriding its legacy inclusion without changing chats', async () => {
  const read = operationJob('teams_list', { top: 30 }, { value: [{ id: 'team-1', displayName: 'Delivery' }] });
  let settings = { sources: ['teams'], team_ids: ['team-1'], chat_ids: ['chat-1'] };
  const app = await mount({
    overview: () => ({ jobs: [summary(read)], settings }), details: { [read.id]: read },
    post: (path, patch) => { assert.equal(path, BASE + '/settings'); settings = mergeSettings(settings,patch); return { settings }; },
  });
  await app.flush();
  assert.equal(app.select('Default for Delivery').props.value, 'brief');
  await app.change(app.select('Default for Delivery'), 'off');
  assert.deepEqual(plain(app.writes[0].payload), { team_rule: { team_id: 'team-1', name: 'Delivery', mode: 'off' } });
  assert.deepEqual(settings.chat_ids, ['chat-1']);
  assert.equal(app.select('Default for Delivery').props.value, 'off');
  assert.match(app.text, /Team defaults/);
  app.unmount();
});

test('channels inherit their team default and can keep an explicit brief exception after reopening', async () => {
  const read = operationJob('teams_channels', { team_id: 'team-1' }, { value: [{ id: 'channel-1', displayName: 'Release planning' }] });
  let settings = { sources: ['teams'], team_rules: [{ team_id: 'team-1', name: 'Delivery', mode: 'mentions' }], channel_rules: [] };
  const app = await mount({
    overview: () => ({ jobs: [summary(read)], settings }), details: { [read.id]: read },
    post: (path, patch) => { assert.equal(path, BASE + '/settings'); settings = mergeSettings(settings,patch); return { settings }; },
  });
  await app.flush();
  const inherited = app.select('Coverage for Release planning');
  assert.equal(inherited.props.value, 'inherit');
  assert.match(text(inherited), /Use team setting \(Mentions of me\)/);
  await app.change(inherited, 'brief');
  assert.deepEqual(settings.channel_rules, [{ team_id: 'team-1', channel_id: 'channel-1', name: 'Release planning', team_name: 'Delivery', mode: 'brief' }]);
  app.unmount();

  const reopened = await mount({ overview: { jobs: [], settings } });
  await reopened.flush();
  await reopened.click(reopened.button('Manage Teams coverage'));
  assert.match(reopened.text, /Delivery/);
  assert.match(reopened.text, /Channel exceptions/);
  assert.equal(reopened.select('Coverage for Release planning').props.value, 'brief');
  assert.equal(reopened.writes.length, 0);
  reopened.unmount();
});

test('using the team setting removes only the selected channel exception', async () => {
  let settings = {
    sources: ['teams'], team_rules: [{ team_id: 'team-1', name: 'Delivery', mode: 'brief' }],
    channel_rules: [
      { team_id: 'team-1', channel_id: 'channel-1', name: 'General', team_name: 'Delivery', mode: 'mentions' },
      { team_id: 'team-2', channel_id: 'channel-2', name: 'Other', team_name: 'Support', mode: 'off' },
    ],
  };
  const app = await mount({ overview: () => ({ jobs: [], settings }), post: (path, patch) => {
    assert.equal(path, BASE + '/settings'); settings = mergeSettings(settings,patch); return { settings };
  } });
  await app.flush();
  await app.click(app.button('Manage Teams coverage'));
  await app.change(app.select('Coverage for General'), 'inherit');
  assert.deepEqual(settings.channel_rules.map(rule => rule.channel_id), ['channel-2']);
  assert.deepEqual(plain(app.writes[0].payload), {remove_channel_rule:{team_id:'team-1',channel_id:'channel-1'}});
  assert.equal(app.find(node => node.type === 'select' && node.props['aria-label'] === 'Coverage for General').length, 0);
  app.unmount();
});

test('browsing an unsaved team retains its readable name when saving a channel choice', async () => {
  const teams = operationJob('teams_list', { top: 30 }, { value: [{ id: 'team-1', displayName: 'Delivery' }] });
  const channels = { ...operationJob('teams_channels', { team_id: 'team-1', top: 30 }, { value: [{ id: 'channel-1', displayName: 'General' }] }), id: 'channels' };
  let current = teams, settings = { sources: ['teams'], team_rules: [], channel_rules: [] };
  const app = await mount({
    overview: () => ({ jobs: [summary(current)], settings }), details: { [teams.id]: teams, channels },
    post: (path, payload) => {
      if (path === BASE + '/runs') { current = channels; return { job: channels }; }
      assert.equal(path, BASE + '/settings'); settings = mergeSettings(settings,payload); return { settings };
    },
  });
  await app.flush();
  await app.click(app.button('Browse channels'));
  assert.deepEqual(plain(app.writes[0].payload), { kind: 'operation', operation: 'teams_channels', input: { team_id: 'team-1', top: 30 } });
  await app.change(app.select('Coverage for General'), 'mentions');
  assert.equal(settings.channel_rules[0].team_name, 'Delivery');
  assert.equal(settings.channel_rules[0].mode, 'mentions');
  app.unmount();
});

test('saving choices disables edits and an older poll cannot replace the saved choice', async () => {
  const old = { team_rules: [{ team_id: 'team-1', name: 'Delivery', mode: 'off' }] };
  const updated = { team_rules: [{ team_id: 'team-1', name: 'Delivery', mode: 'mentions' }], team_ids: [] };
  const poll = deferred(), pendingSave = deferred();
  let reads = 0;
  const app = await mount({
    get: path => { assert.equal(path, BASE + '/overview'); return ++reads === 1 ? { jobs: [], settings: old } : poll.promise; },
    post: (path, payload) => { assert.equal(path, BASE + '/settings'); return pendingSave.promise; },
  });
  await app.flush();
  await app.click(app.button('Manage Teams coverage'));
  await app.advance(3500);
  const select = app.select('Default for Delivery');
  const save = select.props.onChange({ target: { value: 'mentions' } });
  await app.flush();
  assert.ok(app.select('Default for Delivery').props.disabled);
  assert.ok(app.button('Browse teams').props.disabled);
  select.props.onChange({ target: { value: 'brief' } });
  assert.equal(app.writes.length, 1, 'Even a repeated stale handler cannot overlap a save');
  pendingSave.resolve({ settings: updated });
  await save;
  await app.flush();
  poll.resolve({ jobs: [], settings: old });
  await app.flush();
  assert.equal(app.select('Default for Delivery').props.value, 'mentions');
  assert.ok(!app.select('Default for Delivery').props.disabled);
  app.unmount();
});

test('coverage settings stay visible but locked while work is running', async () => {
  const active = job('active', 'running', 'brief', '');
  const app = await mount({ overview: { jobs: [summary(active)], settings: { team_rules: [{ team_id: 'team-1', name: 'Delivery', mode: 'brief' }] } }, details: { active } });
  await app.flush();
  await app.click(app.button('Manage Teams coverage'));
  assert.ok(app.select('Default for Delivery').props.disabled);
  assert.ok(app.button('Browse teams').props.disabled);
  assert.match(app.text, /View progress/);
  assert.equal(app.writes.length, 0);
  app.unmount();
});

test('team inventory offers next and previous pages with the original request preserved', async () => {
  const first = operationJob('teams_list', { top: 30 }, { value: [{ id: 'team-1', displayName: 'Delivery' }], next_page: 2 });
  const second = { ...operationJob('teams_list', { top: 30, page: 2 }, { value: [{ id: 'team-31', displayName: 'Platform' }], next_page: null }), id: 'teams-page-2' };
  let current = first;
  const app = await mount({ overview: () => ({ jobs: [summary(current)], settings: {} }), details: { [first.id]: first, [second.id]: second }, post: (path, payload) => {
    assert.equal(path, BASE + '/runs');
    current = payload.input.page === 2 ? second : first;
    return { job: current };
  } });
  await app.flush();
  await app.click(app.button('Next teams'));
  assert.deepEqual(plain(app.writes[0].payload), { kind: 'operation', operation: 'teams_list', input: { top: 30, page: 2 } });
  assert.equal(app.select('Default for Platform').props.value, 'off');
  assert.match(app.text, /Page 2/);
  await app.click(app.button('Previous teams'));
  assert.deepEqual(plain(app.writes[1].payload.input), { top: 30, page: 1 });
  assert.equal(app.select('Default for Delivery').props.value, 'off');
  app.unmount();
});

test('channel pagination keeps its team and allows a later-page channel selection', async () => {
  const first = operationJob('teams_channels', { team_id: 'team-1', top: 30 }, { value: [], next_page: 2 });
  const second = { ...operationJob('teams_channels', { team_id: 'team-1', top: 30, page: 2 }, { value: [{ id: 'channel-31', displayName: 'Roadmap' }], next_page: null, _content_notes: ['Only the first 20 pages can be shown.'] }), id: 'channels-page-2' };
  let current = first, settings = { team_rules: [{ team_id: 'team-1', name: 'Delivery', mode: 'mentions' }] };
  const app = await mount({ overview: () => ({ jobs: [summary(current)], settings }), details: { [first.id]: first, [second.id]: second }, post: (path, payload) => {
    if (path === BASE + '/runs') { current = second; return { job: second }; }
    assert.equal(path, BASE + '/settings'); settings = mergeSettings(settings,payload); return { settings };
  } });
  await app.flush();
  await app.click(app.button('Next channels'));
  assert.deepEqual(plain(app.writes[0].payload.input), { team_id: 'team-1', top: 30, page: 2 });
  assert.ok(app.button('Previous channels'));
  assert.match(app.text, /Only the first 20 pages/);
  await app.change(app.select('Coverage for Roadmap'), 'brief');
  assert.deepEqual(settings.channel_rules, [{ team_id: 'team-1', channel_id: 'channel-31', name: 'Roadmap', team_name: 'Delivery', mode: 'brief' }]);
  app.unmount();
});

test('a reply-only mention remains visible within nested daily brief sources and its old root is context', async () => {
  const brief = job('daily-mentions', 'completed', 'brief', 'A reply mentioned you.');
  brief.result.sources = [{ operation: 'daily_brief', input: {}, data: { teams: { channels: [{
    channel: { displayName: 'Release planning' }, messages: { value: [{
      id: 'old-root', _context_only: true, body: { content: 'Earlier planning thread.' },
      replies: { value: [{ id: 'new-reply', body: { content: 'Maintainer, please review the delivery date.' } }] },
    }] },
  }] } } }];
  const app = await mount({ overview: { jobs: [summary(brief)], settings: {} }, details: { [brief.id]: brief } });
  await app.flush();
  assert.match(app.text, /Thread context/);
  assert.match(app.text, /Earlier planning thread/);
  assert.match(app.text, /Maintainer, please review the delivery date/);
  assert.equal(app.writes.length, 0);
  app.unmount();
});

const emailScan = (id='email-scan') => ({ ...operationJob('email_triage', {}, {
  generated_at:'2026-10-15T10:00:00Z',
  coverage:{interest_days:15,history_days:90,inbox_checked:100,recent_checked:45,sent_checked:20},
  active_threads:[{conversation_id:'thread-1',subject:'Delivery planning',message_count:5,sent_count:2,received_count:3,reason:'You recently replied.',latest:{id:'active-mail',subject:'Delivery planning',bodyPreview:'Can we confirm the date?',webLink:'https://outlook.office.com/mail/active-mail'}}],
  sender_suggestions:[{sender:'updates@example.com',name:'Weekly Updates',read_count:1,unread_count:9,checked_count:10,reason:'Most messages checked are unread.',messages:[
    {id:'mail-1',subject:'Weekly update one',webLink:'https://outlook.office.com/mail/mail-1',receivedDateTime:'2026-10-14T10:00:00Z'},
    {id:'mail-2',subject:'Weekly update two',webLink:'https://outlook.office.com/mail/mail-2',receivedDateTime:'2026-10-13T10:00:00Z'},
  ],rule_proposal:{from_address:'updates@example.com',destination:'Archive',mark_as_read:true,description:'Move updates to Archive'}}],
}),id });
const emailReceipt = () => ({ ...job('email-cleanup','completed','email_cleanup',''),result:{email_cleanup:{
  sender:'updates@example.com',destination:'Archive',moved_count:2,read_count:2,partial:false,
  receipts:[{message_id:'mail-1',moved:true,marked_read:true},{message_id:'mail-2',moved:true,marked_read:true}],
}} });

test('Review my email creates only a read-only scan and highlights observed conversations',async()=>{
  const scan=emailScan();let current=null;
  const app=await mount({overview:()=>({jobs:current?[summary(current)]:[],settings:{}}),details:{[scan.id]:scan},post:(path,payload)=>{
    assert.equal(path,BASE+'/runs');assert.equal(payload.operation,'email_triage');current=scan;return {job:scan};
  }});
  await app.flush();await app.click(app.button('Manage email'));
  assert.equal(app.writes.length,0);
  await app.click(app.button('Review my email'));
  assert.deepEqual(plain(app.writes[0].payload),{kind:'operation',operation:'email_triage',input:{}});
  assert.match(app.text,/Your active conversations/);assert.match(app.text,/Delivery planning/);
  assert.match(app.text,/1 read · 9 unread among 10 checked messages/);
  assert.match(app.text,/last 15 days/);assert.match(app.text,/last 90 days/);
  assert.equal(app.writes.length,1);
  app.unmount();
});

test('email cleanup review exposes the exact messages and rule copy performs no remote action',async()=>{
  const scan=emailScan();
  const app=await mount({overview:{jobs:[summary(scan)],settings:{}},details:{[scan.id]:scan}});
  await app.flush();
  assert.equal(app.find(node=>node.type==='button' && text(node)==='Archive and mark read').length,0);
  await app.click(app.button('Copy rule'));
  assert.deepEqual(app.copies,['From: updates@example.com\nMove to: Archive\nMark as read: Yes']);
  assert.match(app.text,/VWE does not create Outlook rules/);
  await app.click(app.button('Review cleanup'));
  assert.match(app.text,/Move these 2 messages to Archive and mark them read/);
  const links=app.find(node=>node.type==='a').map(node=>node.props.href);
  assert.ok(links.includes('https://outlook.office.com/mail/mail-1'));
  assert.ok(links.includes('https://outlook.office.com/mail/mail-2'));
  assert.match(app.text,/Weekly update one/);assert.match(app.text,/Weekly update two/);
  assert.ok(app.button('Archive and mark read'));
  assert.equal(app.writes.length,0);
  app.unmount();
});

test('explicit email cleanup confirmation submits once and restores its background job receipt',async()=>{
  const scan=emailScan(),receipt=emailReceipt(),pending=deferred();let current=scan;
  const app=await mount({overview:()=>({jobs:[summary(current)],settings:{}}),details:{[scan.id]:scan,[receipt.id]:receipt},post:(path,payload)=>{
    assert.equal(path,BASE+'/email/cleanup');return pending.promise;
  }});
  await app.flush();await app.click(app.button('Review cleanup'));
  const confirm=app.button('Archive and mark read');
  const request=confirm.props.onClick();await app.flush();
  assert.ok(app.button('Archive and mark read').props.disabled);
  confirm.props.onClick();assert.equal(app.writes.length,1);
  assert.deepEqual(plain(app.writes[0].payload),{scan_id:scan.id,sender:'updates@example.com',confirm:true});
  current=receipt;pending.resolve({job:receipt});await request;await app.flush();
  assert.match(app.text,/2 messages moved to Archive\. 2 marked read/);
  assert.match(app.text,/Email cleanup/);
  assert.equal(app.writes.length,1);
  app.unmount();
});

test('an expired email review displays the backend error without automatic retry',async()=>{
  const scan=emailScan();
  const app=await mount({overview:{jobs:[summary(scan)],settings:{}},details:{[scan.id]:scan},post:(path)=>{
    assert.equal(path,BASE+'/email/cleanup');throw new Error('This review has expired. Review your email again.');
  }});
  await app.flush();await app.click(app.button('Review cleanup'));await app.click(app.button('Archive and mark read'));
  assert.match(app.text,/This review has expired\. Review your email again/);
  assert.ok(!app.button('Review my email').props.disabled);
  assert.equal(app.writes.length,1);
  app.unmount();
});

test('returning to a completed email cleanup restores its receipt and partial message errors',async()=>{
  const receipt=emailReceipt();receipt.result.email_cleanup.partial=true;receipt.result.email_cleanup.moved_count=1;receipt.result.email_cleanup.read_count=1;
  receipt.result.email_cleanup.receipts[1]={message_id:'mail-2',moved:false,marked_read:false,error:'Microsoft could not update this message.'};
  const app=await mount({overview:{jobs:[summary(receipt)],settings:{}},details:{[receipt.id]:receipt}});
  await app.flush();
  assert.match(app.text,/Email cleanup/);assert.match(app.text,/1 message moved to Archive\. 1 marked read/);
  assert.match(app.text,/Some messages could not be updated/);assert.match(app.text,/Microsoft could not update this message/);
  const activeTab=app.find(node=>node.type==='button' && node.props['aria-current']==='page');
  assert.equal(text(activeTab[0]),'Email triage');
  assert.equal(app.writes.length,0);
  app.unmount();
});

test('changing the selected scan clears its previous cleanup confirmation',async()=>{
  const first=emailScan('scan-1'),second=emailScan('scan-2');
  const app=await mount({overview:{jobs:[summary(first),summary(second)],settings:{}},details:{[first.id]:first,[second.id]:second}});
  await app.flush();await app.click(app.button('Review cleanup'));
  const oldConfirm=app.button('Archive and mark read');
  await app.click(app.button('History'));
  await app.click(app.find(node=>node.props.className==='vwe-history' && node.props.key===second.id)[0]);
  assert.equal(app.find(node=>node.type==='button' && text(node)==='Archive and mark read').length,0);
  await oldConfirm.props.onClick();await app.flush();
  assert.equal(app.writes.length,0,'A confirmation from another selected scan cannot execute');
  app.unmount();
});

const briefMail = (id='mail-brief') => {
  const saved=job(id,'completed','brief','Your original brief remains selected.');
  saved.result.sources=[{operation:'daily_brief',input:{},data:{email:{value:[{
    id:'mail-1',subject:'Delivery date',bodyPreview:'Please review the date.',conversationId:'thread-1',from:{emailAddress:{name:'Delivery Team',address:'delivery@example.com'}},categories:['Project'],webLink:'https://outlook.office.com/mail/mail-1',
  }]},email_interest:[{conversation_id:'thread-2',subject:'Planning follow-up',reason:'You replied recently.',latest:{id:'interest-mail',subject:'Planning follow-up',conversationId:'thread-2',from:{emailAddress:{address:'planning@example.com'}},webLink:'https://outlook.office.com/mail/interest-mail'}}]}}];
  return saved;
};
const messageButton=(app,subject,label)=>{
  const region=app.find(node=>node.type==='section' && node.props['aria-label']==='Email actions for '+subject)[0];
  assert.ok(region,'Email toolbar missing: '+subject);
  const button=[...walk(region)].find(node=>node?.type==='button' && text(node)===label);
  assert.ok(button,'Email action missing: '+label);return button;
};
const messageAction=(action,extra={})=>({...job('action-'+action,'completed','email_action',''),message_id:'mail-1',action,subject:'Delivery date',...extra,result:{email_action:{action,...extra}}});

test('brief email cards and highlighted interests expose source-bound controls and persist Ignore',async()=>{
  const brief=briefMail(),receipt=messageAction('ignore');let preferences={},actions=[];
  const app=await mount({overview:()=>({jobs:[...actions.map(summary),summary(brief)],settings:{},email_preferences:preferences,email_actions:actions}),details:{[brief.id]:brief},post:(path,payload)=>{
    assert.equal(path,BASE+'/email/action');preferences={ignored_messages:['mail-1']};actions=[receipt];return {job:receipt};
  }});
  await app.flush();
  for(const label of ['Ignore','Always ignore','Delete','Follow','Tag'])assert.ok(messageButton(app,'Delivery date',label));
  assert.ok(messageButton(app,'Planning follow-up','Follow'));
  await app.click(messageButton(app,'Delivery date','Ignore'));
  assert.deepEqual(plain(app.writes[0].payload),{run_id:brief.id,message_id:'mail-1',action:'ignore'});
  assert.match(app.text,/Your original brief remains selected/);assert.match(app.text,/Ignored in future VWE briefs/);
  assert.ok(messageButton(app,'Delivery date','Undo ignore'));
  assert.ok(!app.reads.includes(BASE+'/runs/'+receipt.id),'Action polling keeps the original source selected');
  app.unmount();
  const reopened=await mount({overview:{jobs:[summary(receipt),summary(brief)],settings:{},email_preferences:preferences,email_actions:actions},details:{[brief.id]:brief}});
  await reopened.flush();assert.match(reopened.text,/Your original brief remains selected/);assert.ok(messageButton(reopened,'Delivery date','Undo ignore'));
  assert.equal(reopened.writes.length,0);reopened.unmount();
});

test('Delete previews the exact email and sends a single confirmed source-bound request',async()=>{
  const brief=briefMail(),pending=deferred(),receipt=messageAction('delete');let actions=[];
  const app=await mount({overview:()=>({jobs:[summary(brief)],settings:{},email_actions:actions}),details:{[brief.id]:brief},post:(path)=>{assert.equal(path,BASE+'/email/action');return pending.promise;}});
  await app.flush();await app.click(messageButton(app,'Delivery date','Delete'));
  assert.equal(app.writes.length,0);assert.match(app.text,/Delete this email/);assert.match(app.text,/delivery@example.com/);
  const confirm=app.button('Move to Deleted Items'),request=confirm.props.onClick();await app.flush();
  assert.ok(app.button('Move to Deleted Items').props.disabled);
  confirm.props.onClick();assert.equal(app.writes.length,1);
  assert.deepEqual(plain(app.writes[0].payload),{run_id:brief.id,message_id:'mail-1',action:'delete',confirm:true});
  actions=[receipt];pending.resolve({job:receipt});await request;await app.flush();
  assert.match(app.text,/Moved to Deleted Items/);assert.match(app.text,/Your original brief remains selected/);
  app.unmount();
});

test('Tag uses the existing dictation field without prose improvement, preserves categories and reports the saved tag',async()=>{
  const brief=briefMail(),receipt=messageAction('tag',{tag:'Needs review'});let actions=[];
  const app=await mount({overview:()=>({jobs:[summary(brief)],settings:{},email_actions:actions}),details:{[brief.id]:brief},post:(path)=>{assert.equal(path,BASE+'/email/action');actions=[receipt];return {job:receipt};}});
  await app.flush();await app.click(messageButton(app,'Delivery date','Tag'));
  assert.equal(app.writes.length,0);assert.ok(app.button('Apply category').props.disabled);
  const input=app.find(node=>node.type?.name==='Dictation' && node.props.placeholder==='Speak or type an Outlook category')[0];
  assert.ok(input);assert.equal(input.props.tidy,undefined);assert.equal(typeof input.props.api.post,'function');
  input.props.onChange('Needs review');await app.flush();await app.click(app.button('Apply category'));
  assert.deepEqual(plain(app.writes[0].payload),{run_id:brief.id,message_id:'mail-1',action:'tag',tag:'Needs review'});
  assert.match(app.text,/Categories: Project · Needs review/);assert.match(app.text,/Category added: Needs review/);
  app.unmount();
});

test('followed and ignored sender choices show persisted state and can be removed locally',async()=>{
  const brief=briefMail();let preferences={ignored_senders:['delivery@example.com'],followed_threads:[{conversation_id:'thread-1',subject:'Delivery date',sender:'delivery@example.com',message_id:'mail-1'}]};
  const app=await mount({overview:()=>({jobs:[summary(brief)],settings:{},email_preferences:preferences}),details:{[brief.id]:brief},post:(path,payload)=>{
    assert.equal(path,BASE+'/email/preferences');
    if(payload.action==='unignore_sender')preferences={...preferences,ignored_senders:[]};
    if(payload.action==='unfollow')preferences={...preferences,followed_threads:[]};
    return {email_preferences:preferences};
  }});
  await app.flush();assert.ok(messageButton(app,'Delivery date','Unfollow'));assert.ok(messageButton(app,'Delivery date','Stop ignoring sender'));
  assert.match(app.text,/Following conversation in VWE/);await app.click(app.button('Manage email'));
  assert.match(app.text,/Saved email choices/);await app.click(app.button('Restore sender'));
  assert.deepEqual(plain(app.writes[0].payload),{action:'unignore_sender',sender:'delivery@example.com'});
  await app.click(app.button('Stop following'));
  assert.deepEqual(plain(app.writes[1].payload),{action:'unfollow',conversation_id:'thread-1'});
  await app.click(app.button('My brief'));assert.ok(messageButton(app,'Delivery date','Follow'));assert.ok(messageButton(app,'Delivery date','Always ignore'));
  app.unmount();
});

test('a stale Delete confirmation cannot change a message after selecting another saved result',async()=>{
  const brief=briefMail(),other=job('other','completed','request','A different result.');
  const app=await mount({overview:{jobs:[summary(brief),summary(other)],settings:{}},details:{[brief.id]:brief,[other.id]:other}});
  await app.flush();await app.click(messageButton(app,'Delivery date','Delete'));const confirm=app.button('Move to Deleted Items');
  await app.click(app.button('History'));await app.click(app.find(node=>node.props.className==='vwe-history' && node.props.key===other.id)[0]);
  await confirm.props.onClick();await app.flush();assert.equal(app.writes.length,0);
  await app.click(app.button('History'));await app.click(app.find(node=>node.props.className==='vwe-history' && node.props.key===brief.id)[0]);
  assert.equal(app.find(node=>node.type==='button' && text(node)==='Move to Deleted Items').length,0);app.unmount();
});

test('email action failures remain inline on the source message',async()=>{
  const brief=briefMail(),failure=messageAction('tag',{tag:'Review'});failure.status='failed';failure.error='Microsoft could not add the category.';
  const app=await mount({overview:{jobs:[summary(failure),summary(brief)],settings:{},email_actions:[failure]},details:{[brief.id]:brief}});
  await app.flush();assert.match(app.text,/Email action failed: Microsoft could not add the category/);
  assert.doesNotMatch(app.text,/Categories: Project · Review/);assert.equal(app.writes.length,0);app.unmount();
});

test('the eleventh team saves as a single rule and all saved team choices survive reopening',async()=>{
  const read=operationJob('teams_list',{top:30},{value:[{id:'team-11',displayName:'New team'}]});
  let settings={sources:['teams'],team_rules:Array.from({length:10},(_,index)=>({team_id:'team-'+(index+1),name:'Saved team '+(index+1),mode:index<5?'brief':'mentions'})),channel_rules:[]};
  const app=await mount({overview:()=>({jobs:[summary(read)],settings}),details:{[read.id]:read},post:(path,patch)=>{
    assert.equal(path,BASE+'/settings');settings=mergeSettings(settings,patch);return {settings};
  }});
  await app.flush();assert.match(app.text,/Saved choices: 10 teams · 0 channel overrides/);
  await app.change(app.select('Default for New team'),'brief');
  assert.deepEqual(plain(app.writes[0].payload),{team_rule:{team_id:'team-11',name:'New team',mode:'brief'}});
  assert.equal(settings.team_rules.length,11);assert.match(app.text,/Saved: New team/);
  assert.match(app.text,/Saved choices: 11 teams · 0 channel overrides/);
  await app.advance(3500);assert.match(app.text,/Saved: New team/,'Polls keep the explicit saved acknowledgement');
  app.unmount();
  const reopened=await mount({overview:{jobs:[],settings}});await reopened.flush();await reopened.click(reopened.button('Manage Teams coverage'));
  assert.match(reopened.text,/Saved choices: 11 teams · 0 channel overrides/);
  for(let number=1;number<=10;number++)assert.equal(reopened.select('Default for Saved team '+number).props.value,number<=5?'brief':'mentions');
  assert.equal(reopened.select('Default for New team').props.value,'brief');assert.equal(reopened.writes.length,0);reopened.unmount();
});

test('a rejected team choice stays Not saved across an old poll and retries the same small patch',async()=>{
  const read=operationJob('teams_list',{top:30},{value:[{id:'team-11',displayName:'New team'}]});
  let settings={sources:['teams'],team_rules:Array.from({length:10},(_,index)=>({team_id:'team-'+(index+1),name:'Saved team '+(index+1),mode:'brief'})),channel_rules:[]};
  const savedBefore=plain(settings),pendingSave=deferred(),oldPoll=deferred();let overviewReads=0,attempts=0;
  const app=await mount({get:path=>{
    if(path===BASE+'/overview')return ++overviewReads===1?{jobs:[summary(read)],settings}:oldPoll.promise;
    assert.equal(path,BASE+'/runs/'+read.id);return {job:read};
  },post:(path,patch)=>{
    assert.equal(path,BASE+'/settings');if(++attempts===1)return pendingSave.promise;
    settings=mergeSettings(settings,patch);return {settings};
  }});
  await app.flush();await app.advance(3500);
  const request=app.select('Default for New team').props.onChange({target:{value:'mentions'}});await app.flush();
  assert.match(app.text,/Saving New team/);assert.ok(app.select('Default for New team').props.disabled);
  pendingSave.reject(new Error('API 400 {"error":"The team choice was not accepted. Try again."}'));
  await request;await app.flush();
  assert.match(app.text,/Not saved: New team\. The team choice was not accepted\. Try again/);
  assert.doesNotMatch(app.text,/API 400/);assert.equal(app.select('Default for New team').props.value,'off');
  assert.equal(settings.team_rules.length,10);assert.ok(app.button('Retry save'));
  oldPoll.resolve({jobs:[summary(read)],settings:savedBefore});await app.flush();
  assert.match(app.text,/Not saved: New team/);assert.doesNotMatch(app.text,/Saved: New team/);
  await app.click(app.button('My brief'));assert.match(app.text,/Not saved: New team/,'The failure stays visible after leaving the coverage view');
  await app.click(app.button('Manage Teams coverage'));await app.click(app.button('Retry save'));
  assert.equal(app.writes.length,2);assert.deepEqual(plain(app.writes[1].payload),plain(app.writes[0].payload));
  assert.equal(settings.team_rules.length,11);assert.equal(app.select('Default for New team').props.value,'mentions');
  assert.match(app.text,/Saved: New team/);assert.doesNotMatch(app.text,/Not saved: New team/);app.unmount();
});

const savedViews=()=>{
  const teams={...operationJob('teams_list',{top:30},{value:Array.from({length:21},(_,index)=>({id:'team-'+(index+1),displayName:'Team '+(index+1)})),next_page:null}),id:'saved-teams'};
  const scan=emailScan('saved-email'),data=scan.result.sources[0].data;
  data.active_threads=Array.from({length:19},(_,index)=>({...data.active_threads[0],conversation_id:'active-'+index,subject:'Active conversation '+(index+1)}));
  data.sender_suggestions=Array.from({length:10},(_,index)=>({...data.sender_suggestions[0],sender:'updates'+index+'@example.com',name:'Updates '+index}));
  const settings={sources:['teams','email'],team_rules:Array.from({length:10},(_,index)=>({team_id:'team-'+(index+1),name:'Team '+(index+1),mode:index<5?'brief':'mentions'})),channel_rules:[]};
  return {teams,scan,settings};
};

test('view navigation restores the saved email scan and all21 teams without scanning again',async()=>{
  const {teams,scan,settings}=savedViews();
  const app=await mount({overview:{jobs:[summary(teams),summary(scan)],settings},details:{[teams.id]:teams,[scan.id]:scan}});
  await app.flush();assert.match(app.text,/Available teams: 21/);assert.match(app.text,/Saved choices: 10 teams/);
  const teamSelectors=app.find(node=>node.type==='select' && node.props['aria-label']?.startsWith('Default for Team '));
  assert.equal(teamSelectors.length,21,'Inventory and saved choices must form one selectable list');
  assert.equal(app.select('Default for Team 21').props.value,'off');assert.ok(!app.select('Default for Team 21').props.disabled);
  await app.click(app.button('Email triage'));assert.ok(app.reads.includes(BASE+'/runs/'+scan.id));
  assert.match(app.text,/19 active conversations · 10 sender suggestions/);assert.match(app.text,/Active conversation 19/);
  await app.click(app.button('Manage Teams coverage'));assert.match(app.text,/Available teams: 21/);assert.match(app.text,/Saved choices: 10 teams/);
  assert.equal(app.find(node=>node.type==='select' && node.props['aria-label']?.startsWith('Default for Team ')).length,21);
  await app.click(app.button('Manage email'));assert.match(app.text,/19 active conversations · 10 sender suggestions/);
  assert.equal(app.writes.length,0,'Changing views must not scan or mutate a mailbox');app.unmount();
});

test('late history and overview responses cannot hide the newly chosen saved view',async()=>{
  const {teams,scan,settings}=savedViews(),old=job('old-history','completed','request','An older saved answer.');
  const poll=deferred(),history=deferred();let overviews=0;
  const app=await mount({get:path=>{
    if(path===BASE+'/overview')return ++overviews===2?poll.promise:{jobs:[summary(teams),summary(scan),summary(old)],settings};
    if(path.endsWith('/'+teams.id))return {job:teams};
    if(path.endsWith('/'+scan.id))return {job:scan};
    assert.equal(path,BASE+'/runs/'+old.id);return history.promise;
  }});
  await app.flush();await app.advance(3500);await app.click(app.button('History'));
  const oldRequest=app.find(node=>node.props.className==='vwe-history' && node.props.key===old.id)[0].props.onClick();
  await app.click(app.button('Email triage'));history.resolve({job:old});await oldRequest;await app.flush();
  poll.resolve({jobs:[summary(teams),summary(old)],settings});await app.flush();
  assert.match(app.text,/19 active conversations · 10 sender suggestions/);assert.doesNotMatch(app.text,/An older saved answer/);
  assert.equal(text(app.find(node=>node.type==='button' && node.props['aria-current']==='page')[0]),'Email triage');
  await app.click(app.button('Teams coverage'));assert.match(app.text,/Available teams: 21/);
  await app.click(app.button('Email triage'));assert.match(app.text,/19 active conversations · 10 sender suggestions/);
  await app.advance(3500);assert.match(app.text,/19 active conversations · 10 sender suggestions/);
  assert.equal(app.writes.length,0);app.unmount();
});

test('My brief restores only the daily brief while email, Teams and Explore keep their own results',async()=>{
  const {teams,scan,settings}=savedViews(),brief=job('daily','completed','brief','Your saved daily summary.');
  const answer=job('answer','completed','request','A separate assistant answer.');
  const summaryJob=job('source-summary','completed','summarize','A separate source summary.');
  const jobs=[summary(scan),summary(teams),summary(summaryJob),summary(answer),summary(brief)];
  const app=await mount({overview:{jobs,settings},details:{[scan.id]:scan,[teams.id]:teams,[brief.id]:brief,[answer.id]:answer,[summaryJob.id]:summaryJob}});
  await app.flush();await app.click(app.button('My brief'));
  assert.match(app.text,/Your saved daily summary/);assert.doesNotMatch(app.text,/A separate source summary|Active conversation 19/);
  await app.click(app.button('Email triage'));assert.match(app.text,/19 active conversations · 10 sender suggestions/);
  assert.doesNotMatch(app.text,/Your saved daily summary/);
  await app.click(app.button('Teams coverage'));assert.match(app.text,/Available teams: 21/);
  assert.doesNotMatch(app.text,/Your saved daily summary|Active conversation 19/);
  await app.click(app.button('My brief'));await app.advance(3500);
  assert.match(app.text,/Your saved daily summary/);
  await app.click(app.button('Explore'));assert.match(app.text,/A separate source summary/);
  assert.doesNotMatch(app.text,/Your saved daily summary/);
  await app.click(app.button('My brief'));assert.match(app.text,/Your saved daily summary/);
  assert.equal(app.writes.length,0,'Returning to each view must restore saved work without rerunning it');app.unmount();
});

test('My brief remains empty when only Teams and email work exists',async()=>{
  const {teams,scan,settings}=savedViews();
  const app=await mount({overview:{jobs:[summary(scan),summary(teams)],settings},details:{[scan.id]:scan,[teams.id]:teams}});
  await app.flush();await app.click(app.button('My brief'));await app.advance(3500);
  assert.match(app.text,/A clearer view of your work/);
  assert.doesNotMatch(app.text,/Active conversation 19|Your email review|Team defaults/);
  assert.equal(text(app.find(node=>node.type==='button' && node.props['aria-current']==='page')[0]),'My brief');
  assert.equal(app.writes.length,0);app.unmount();
});

test('an accepted cleanup response cannot replace My brief after the user leaves email',async()=>{
  const scan=emailScan(),receipt=emailReceipt(),brief=job('daily','completed','brief','Keep this daily summary visible.');
  const pending=deferred();let jobs=[summary(scan),summary(brief)];
  const app=await mount({overview:()=>({jobs,settings:{}}),details:{[scan.id]:scan,[brief.id]:brief,[receipt.id]:receipt},post:(path,payload)=>{
    assert.equal(path,BASE+'/email/cleanup');return pending.promise;
  }});
  await app.flush();await app.click(app.button('Review cleanup'));
  const request=app.button('Archive and mark read').props.onClick();await app.flush();
  await app.click(app.button('My brief'));assert.match(app.text,/Keep this daily summary visible/);
  jobs=[summary(receipt),summary(scan),summary(brief)];pending.resolve({job:receipt});await request;await app.flush();await app.advance(3500);
  assert.match(app.text,/Keep this daily summary visible/);assert.doesNotMatch(app.text,/2 messages moved to Archive/);
  assert.equal(text(app.find(node=>node.type==='button' && node.props['aria-current']==='page')[0]),'My brief');
  assert.equal(app.writes.length,1);app.unmount();
});

const meetingScan=()=>({...operationJob('meeting_triage',{}, {
  generated_at:'2026-10-15T12:00:00Z',limits:{max_daily_minutes:120,max_concurrent:2},days:[{date:'2026-10-16',meeting_minutes:120,over_daily_limit:false}],coverage:{timezone:'Europe/Paris'},
  meetings:[
    {event_id:'meeting-1',subject:'Project planning',start:{dateTime:'2026-10-16T09:00:00',timeZone:'Europe/Paris'},end:{dateTime:'2026-10-16T10:00:00',timeZone:'Europe/Paris'},organizer:{emailAddress:{name:'Planning Lead',address:'lead@example.com'}},attendee_count:5,response:'notResponded',recommendation:'accept',reasons:['Fits your daily meeting limits.'],is_organizer:false,can_respond:true,limit_blocked:false,webLink:'https://outlook.office.com/calendar/meeting-1'},
    {event_id:'meeting-blocked',subject:'Additional planning',start:{dateTime:'2026-10-16T11:00:00',timeZone:'Europe/Paris'},end:{dateTime:'2026-10-16T12:00:00',timeZone:'Europe/Paris'},organizer:{emailAddress:{address:'other@example.com'}},response:'notResponded',recommendation:'decline',reasons:['Would exceed your 120-minute daily limit.'],is_organizer:false,can_respond:true,limit_blocked:true},
    {event_id:'meeting-own',subject:'My team meeting',start:{dateTime:'2026-10-16T10:00:00',timeZone:'Europe/Paris'},end:{dateTime:'2026-10-16T11:00:00',timeZone:'Europe/Paris'},organizer:{emailAddress:{address:'organizer@example.org'}},response:'organizer',recommendation:'accept',reasons:['You organized this meeting.'],is_organizer:true,can_respond:false,limit_blocked:false},
  ],
}),id:'meeting-scan'});
const meetingReceipt=(status='completed')=>({...job('meeting-response',status,'meeting_response',''),event_id:'meeting-1',response:'accept',subject:'Project planning',result:{meeting_response:{event_id:'meeting-1',response:'accept'}}});
const meetingBatch=(status='completed')=>({...job('meeting-batch',status,'meeting_batch',''),run_id:'meeting-scan',total:2,completed_count:status==='completed'?2:1,result:{meeting_batch:{total:2,sent_count:2,failed_count:0,skipped_count:0,receipts:[{event_id:'meeting-1',response:'accept',status:'responded',subject:'Project planning'},{event_id:'meeting-blocked',response:'decline',status:'responded',subject:'Additional planning'}]}}});

test('Meetings restores saved invitations separately from email and the daily brief without responding',async()=>{
  const review=meetingScan(),scan=emailScan(),brief=job('daily','completed','brief','Your daily brief.');
  const app=await mount({overview:{jobs:[summary(scan),summary(review),summary(brief)],settings:{}},details:{[scan.id]:scan,[review.id]:review,[brief.id]:brief}});
  await app.flush();await app.click(app.button('Meetings'));assert.match(app.text,/3 invitations reviewed/);assert.match(app.text,/Project planning/);
  assert.ok(app.reads.includes(BASE+'/runs/'+review.id));assert.doesNotMatch(app.text,/Sender suggestions/);
  assert.equal(app.find(node=>node.type==='button' && text(node)==='Summarize results').length,0);
  await app.click(app.button('My brief'));assert.match(app.text,/Your daily brief/);assert.doesNotMatch(app.text,/Project planning/);
  await app.click(app.button('Email triage'));assert.match(app.text,/Sender suggestions/);assert.doesNotMatch(app.text,/Project planning/);
  await app.click(app.button('Meetings'));assert.match(app.text,/Project planning/);assert.equal(app.writes.length,0);app.unmount();
});

test('Review invitations starts a read-only meeting scan and protects owned or limited meetings',async()=>{
  const review=meetingScan();let current=null;
  const app=await mount({overview:()=>({jobs:current?[summary(current)]:[],settings:{}}),details:{[review.id]:review},post:(path,payload)=>{
    assert.equal(path,BASE+'/runs');assert.equal(payload.operation,'meeting_triage');current=review;return {job:review};
  }});
  await app.flush();await app.click(app.button('Meetings'));assert.equal(app.writes.length,0);assert.match(app.text,/Review invitations checks your upcoming meetings/);
  await app.click(app.button('Review invitations'));assert.deepEqual(plain(app.writes[0].payload),{kind:'operation',operation:'meeting_triage',input:{}});
  assert.equal(app.select('Your decision for Project planning').props.value,'accept');assert.match(app.text,/60 minutes/);
  assert.match(app.text,/2026-10-16 · 120 minutes/);assert.match(app.text,/Current response: Not answered/);
  const blocked=app.select('Your decision for Additional planning');assert.equal(blocked.props.value,'decline');
  for(const response of ['accept','tentative'])assert.ok(children(blocked).find(option=>option.props.value===response).props.disabled);
  assert.ok(!children(blocked).find(option=>option.props.value==='decline').props.disabled);
  const own=app.find(node=>node.type==='article' && node.props['aria-label']==='Meeting My team meeting')[0];
  assert.equal([...walk(own)].filter(node=>node?.type==='button').length,0);assert.match(text(own),/Your meeting · priority/);
  assert.match(app.text,/Would exceed your 120-minute daily limit/);assert.equal(app.writes.length,1);app.unmount();
});

test('meeting decisions require exact confirmation, send one batch and cannot replace later navigation',async()=>{
  const review=meetingScan(),receipt=meetingBatch(),brief=job('daily','completed','brief','Keep my daily brief visible.');
  const pending=deferred();let responses=[],batches=[],jobs=[summary(review),summary(brief)];
  const app=await mount({overview:()=>({jobs,settings:{},meeting_responses:responses,meeting_batches:batches}),details:{[review.id]:review,[brief.id]:brief},post:(path)=>{
    assert.equal(path,BASE+'/meetings/apply');return pending.promise;
  }});
  await app.flush();await app.click(app.button('Apply decisions'));assert.equal(app.writes.length,0);
  assert.match(app.text,/Send to lead@example.com/);assert.match(app.text,/2026-10-16 09:00 \(Europe\/Paris\)/);
  const confirm=app.button('Send 2 responses'),request=confirm.props.onClick();await app.flush();confirm.props.onClick();assert.equal(app.writes.length,1);
  assert.deepEqual(plain(app.writes[0].payload),{run_id:review.id,decisions:[{event_id:'meeting-1',response:'accept'},{event_id:'meeting-blocked',response:'decline'}],confirm:true});
  await app.click(app.button('My brief'));responses=[meetingReceipt()];batches=[receipt];jobs=[summary(receipt),summary(review),summary(brief)];pending.resolve({ok:true,job:receipt});await request;await app.flush();
  assert.match(app.text,/Keep my daily brief visible/);assert.equal(text(app.find(node=>node.type==='button' && node.props['aria-current']==='page')[0]),'My brief');
  await app.click(app.button('Meetings'));assert.match(app.text,/Sent to the organizer: Accept/);assert.match(app.text,/Meeting decisions: 2 sent/);
  assert.equal(app.find(node=>node.type==='select' && node.props['aria-label']==='Your decision for Project planning').length,0);
  assert.equal(app.writes.length,1);app.unmount();
});

test('expired meeting reviews show the backend error and failed response receipts remain visible',async()=>{
  const review=meetingScan();
  const app=await mount({overview:{jobs:[summary(review)],settings:{}},details:{[review.id]:review},post:path=>{
    assert.equal(path,BASE+'/meetings/apply');throw new Error('API 400 {"error":"This invitation review expired. Review invitations again."}');
  }});
  await app.flush();await app.change(app.select('Your decision for Project planning'),'tentative');await app.click(app.button('Apply decisions'));await app.click(app.button('Send 2 responses'));
  assert.match(app.text,/This invitation review expired\. Review invitations again/);assert.doesNotMatch(app.text,/API 400/);assert.equal(app.writes.length,1);app.unmount();
  const failed=meetingReceipt('failed');failed.error='Microsoft did not send your response.';
  const reopened=await mount({overview:{jobs:[summary(failed),summary(review)],settings:{},meeting_responses:[failed]},details:{[review.id]:review}});
  await reopened.flush();assert.match(reopened.text,/Response not confirmed: Microsoft did not send your response/);assert.ok(!reopened.select('Your decision for Project planning').props.disabled);assert.equal(reopened.writes.length,0);reopened.unmount();
});

test('a meeting confirmation becomes stale after leaving its view even when returning to the same review',async()=>{
  const review=meetingScan(),brief=job('daily','completed','brief','Daily result.');
  const app=await mount({overview:{jobs:[summary(review),summary(brief)],settings:{}},details:{[review.id]:review,[brief.id]:brief}});
  await app.flush();await app.click(app.button('Apply decisions'));const stale=app.button('Send 2 responses');
  await app.click(app.button('My brief'));await app.click(app.button('Meetings'));assert.equal(app.find(node=>node.type==='button' && text(node)==='Send 2 responses').length,0);
  await stale.props.onClick();await app.flush();assert.equal(app.writes.length,0);app.unmount();
});

test('edited meeting choices and Decide later produce one exact confirmed batch',async()=>{
  const review=meetingScan(),batch=meetingBatch();let batches=[];
  batch.total=1;batch.completed_count=1;batch.result.meeting_batch={total:1,sent_count:1,failed_count:0,skipped_count:0,receipts:[{event_id:'meeting-1',response:'tentative',status:'responded',subject:'Project planning'}]};
  const app=await mount({overview:()=>({jobs:[summary(review)],settings:{},meeting_batches:batches}),details:{[review.id]:review},post:(path,payload)=>{
    assert.equal(path,BASE+'/meetings/apply');batches=[batch];return {ok:true,job:batch};
  }});
  await app.flush();assert.equal(app.select('Your decision for Project planning').props.value,'accept');assert.equal(app.select('Your decision for Additional planning').props.value,'decline');
  await app.change(app.select('Your decision for Project planning'),'tentative');await app.change(app.select('Your decision for Additional planning'),'skip');assert.equal(app.writes.length,0);
  await app.click(app.button('Apply decisions'));assert.equal(app.writes.length,0);
  const preview=app.find(node=>node.props['aria-label']==='Meeting decisions review')[0];assert.match(text(preview),/Project planning · Tentative/);assert.doesNotMatch(text(preview),/Additional planning/);
  await app.click(app.button('Send 1 response'));
  assert.deepEqual(plain(app.writes[0].payload),{run_id:review.id,decisions:[{event_id:'meeting-1',response:'tentative'}],confirm:true});assert.equal(app.writes.length,1);app.unmount();
});

test('meeting drafts survive polls and tabs while edits or changed reviews invalidate old confirmations',async()=>{
  let review=meetingScan();const brief=job('daily','completed','brief','Daily brief.');
  const app=await mount({get:path=>{
    if(path===BASE+'/overview')return {jobs:[summary(review),summary(brief)],settings:{}};
    if(path.endsWith('/'+review.id))return {job:review};assert.equal(path,BASE+'/runs/'+brief.id);return {job:brief};
  }});
  await app.flush();await app.change(app.select('Your decision for Project planning'),'tentative');await app.change(app.select('Your decision for Additional planning'),'skip');await app.advance(3500);
  assert.equal(app.select('Your decision for Project planning').props.value,'tentative');await app.click(app.button('My brief'));await app.click(app.button('Meetings'));
  assert.equal(app.select('Your decision for Project planning').props.value,'tentative');assert.equal(app.select('Your decision for Additional planning').props.value,'skip');
  await app.click(app.button('Apply decisions'));const oldEdit=app.button('Send 1 response');
  await app.change(app.select('Your decision for Project planning'),'decline');await oldEdit.props.onClick();await app.flush();assert.equal(app.writes.length,0);
  await app.click(app.button('Apply decisions'));const oldReview=app.button('Send 1 response');
  review=plain(review);review.result.sources[0].data.meetings[0].fingerprint='changed-meeting';await app.advance(3500);
  assert.equal(app.find(node=>node.type==='button' && text(node)==='Send 1 response').length,0);await oldReview.props.onClick();await app.flush();
  assert.equal(app.writes.length,0);assert.equal(app.select('Your decision for Project planning').props.value,'decline');app.unmount();
});

test('a running meeting batch restores progress and later exposes partial receipts without sending again',async()=>{
  const review=meetingScan(),running=meetingBatch('running');running.result={};
  const pendingRows=['meeting-1','meeting-blocked'].map((event_id,index)=>({id:'pending-'+index,run_id:review.id,event_id,status:'running',response:index?'decline':'accept'}));
  const first=await mount({overview:{jobs:[summary(running),summary(review)],settings:{},meeting_batches:[running],meeting_responses:pendingRows},details:{[review.id]:review}});
  await first.flush();assert.match(first.text,/Applying decisions: 1 of 2 processed/);assert.ok(first.button('Apply decisions').props.disabled);assert.equal(first.writes.length,0);first.unmount();
  const finished=meetingBatch();finished.result.meeting_batch.sent_count=1;finished.result.meeting_batch.failed_count=1;finished.result.meeting_batch.partial=true;
  finished.result.meeting_batch.receipts[1]={event_id:'meeting-blocked',subject:'Additional planning',response:'decline',status:'failed',error:'Microsoft response was not confirmed.'};
  const failed={id:'failed-event',run_id:review.id,event_id:'meeting-blocked',response:'decline',status:'failed',requires_review:true,error:'Microsoft response was not confirmed.'};
  const second=await mount({overview:{jobs:[summary(finished),summary(review)],settings:{},meeting_batches:[finished],meeting_responses:[meetingReceipt(),failed]},details:{[review.id]:review}});
  await second.flush();assert.match(second.text,/Meeting decisions: 1 sent · 1 need review/);assert.match(second.text,/Check Outlook/);
  assert.equal(second.find(node=>node.type==='select' && node.props['aria-label']==='Your decision for Additional planning').length,0);assert.equal(second.writes.length,0);second.unmount();
});

test('complete calendar coverage permits recommendation overrides and a fresh review unlocks older uncertain outcomes',async()=>{
  const review=meetingScan();review.result.sources[0].data.coverage.future_complete=true;
  review.result.sources[0].data.meetings[0].fingerprint='b'.repeat(64);
  const old={id:'old-uncertain',run_id:'older-scan',event_id:'meeting-blocked',response:'decline',status:'failed',requires_review:true,error:'Check Outlook.'};
  const answeredBeforeUpdate={id:'old-answer',run_id:'older-scan',event_id:'meeting-1',response:'accept',status:'completed',fingerprint:'a'.repeat(64)};
  const app=await mount({overview:{jobs:[summary(review)],settings:{},meeting_responses:[old,answeredBeforeUpdate]},details:{[review.id]:review}});
  await app.flush();const dropdown=app.select('Your decision for Additional planning');
  for(const response of ['accept','tentative'])assert.ok(!children(dropdown).find(option=>option.props.value===response).props.disabled);
  await app.change(app.select('Your decision for Project planning'),'skip');await app.change(dropdown,'accept');await app.click(app.button('Apply decisions'));
  assert.match(app.text,/Your edited choices are checked together against your calendar limits before sending/);assert.ok(app.button('Send 1 response'));assert.equal(app.writes.length,0);app.unmount();
});

const chatId='19:11111111111141118111111111111111@thread.v2';
const chatList=(id='chat-list',page=1)=>({...operationJob('teams_chats',{top:30,page},{value:[{id:chatId,topic:'Project room',chatType:'group',webUrl:'https://teams.microsoft.com/l/chat/'+chatId+'/conversations'},{id:'19:private@thread.v2',chatType:'oneOnOne',members:[{displayName:'A colleague'},{displayName:'Another colleague'}]}],next_page:page===1?2:null}),id});
const chatReview=(id='chat-review')=>({...operationJob('chat_leave_review',{chat_id:chatId},{chat:{id:chatId,topic:'Project room',chatType:'group',webUrl:'https://teams.microsoft.com/l/chat/'+chatId+'/conversations'},can_leave:true,approved:{chat_id:chatId,expected_user_id:'my-user',expected_membership_id:'my-membership',expires_at:new Date(Date.now()+3600000).toISOString()}}),id});
const chatReceipt=(status='completed')=>({...job('chat-left',status,'chat_leave',''),chat_id:chatId,name:'Project room',run_id:'chat-review',result:status==='completed'?{chat_leave:{chat_id:chatId,status:'left',left:true}}:{}});

test('unnamed group chats with many participants save bounded names without losing their full display label',async()=>{
  const list=chatList();const members=Array.from({length:10},(_,i)=>({displayName:'Participant number '+i+' Example'}));
  list.result.sources[0].data.value=[{id:chatId,chatType:'group',members}];
  const label=members.map(member=>member.displayName).join(', ');let settings={chat_rules:[]};
  assert.ok(label.length>160);
  const app=await mount({overview:()=>({jobs:[summary(list)],settings}),details:{[list.id]:list},post:(path,payload)=>{
    assert.equal(path,BASE+'/settings');assert.ok(payload.chat_rule.name.length<=160);
    settings={chat_rules:[plain(payload.chat_rule)]};return {settings};
  }});
  await app.flush();assert.ok(app.select('Attention for '+label));
  await app.change(app.select('Attention for '+label),'mentions');
  assert.deepEqual(plain(app.writes[0].payload),{chat_rule:{chat_id:chatId,name:label.slice(0,160),mode:'mentions'}});
  assert.equal(app.select('Attention for '+label).props.value,'mentions');app.unmount();
});

test('Chats saves independent attention choices beyond five and restores them without changing Teams or brief',async()=>{
  const list=chatList(),brief=job('daily','completed','brief','My daily brief stays saved.');
  let settings={chat_ids:['19:legacy@thread.v2'],chat_rules:Array.from({length:11},(_,i)=>({chat_id:'19:saved'+i+'@thread.v2',name:'Saved '+i,mode:'brief'})),team_rules:[{team_id:'team',name:'Delivery',mode:'mentions'}]};
  const app=await mount({overview:()=>({jobs:[summary(list),summary(brief)],settings}),details:{[list.id]:list,[brief.id]:brief},post:(path,patch)=>{
    assert.equal(path,BASE+'/settings');assert.ok(patch.chat_rule);settings={...settings,chat_rules:[...settings.chat_rules.filter(rule=>rule.chat_id!==patch.chat_rule.chat_id),plain(patch.chat_rule)]};return {settings};
  }});
  await app.flush();assert.equal(text(app.find(node=>node.type==='button' && node.props['aria-current']==='page')[0]),'Chats');
  assert.equal(app.select('Attention for Chat 19:legacy@thread.v2').props.value,'brief');
  await app.change(app.select('Attention for Project room'),'mentions');
  assert.deepEqual(plain(app.writes[0].payload),{chat_rule:{chat_id:chatId,name:'Project room',mode:'mentions'}});assert.equal(settings.chat_rules.length,12);assert.equal(settings.team_rules[0].mode,'mentions');
  assert.match(app.text,/Saved: Project room/);assert.match(app.text,/apply to your next brief/);
  await app.click(app.button('My brief'));assert.match(app.text,/My daily brief stays saved/);assert.doesNotMatch(app.text,/Attention for Project room/);
  await app.click(app.button('Chats'));assert.equal(app.select('Attention for Project room').props.value,'mentions');assert.equal(app.select('Attention for Saved 10').props.value,'brief');
  assert.equal(app.writes.length,1);app.unmount();
});

test('chat choice save failures stay visible and retry only the same small patch',async()=>{
  const list=chatList();let settings={chat_rules:[]},attempts=0;
  const app=await mount({overview:()=>({jobs:[summary(list)],settings}),details:{[list.id]:list},post:(path,patch)=>{
    assert.equal(path,BASE+'/settings');if(!attempts++)throw new Error('API 400: {"error":"Choice could not be saved"}');settings={chat_rules:[plain(patch.chat_rule)]};return {settings};
  }});
  await app.flush();await app.change(app.select('Attention for Project room'),'off');assert.match(app.text,/Not saved: Project room/);
  await app.advance(3500);assert.match(app.text,/Not saved: Project room/);await app.click(app.button('Retry save'));
  assert.deepEqual(plain(app.writes[1].payload),plain(app.writes[0].payload));assert.match(app.text,/Saved: Project room/);assert.equal(app.writes.length,2);app.unmount();
});

test('chat discovery pages retain saved choices and previous page requests',async()=>{
  const first=chatList(),second=chatList('chat-page-2',2);second.result.sources[0].data.value=[{id:'19:other@thread.v2',topic:'Other room',chatType:'group'}];let current=first;
  const app=await mount({overview:()=>({jobs:[summary(current)],settings:{chat_rules:[{chat_id:chatId,name:'Project room',mode:'mentions'}]}}),details:{[first.id]:first,[second.id]:second},post:(path,payload)=>{assert.equal(path,BASE+'/runs');current=payload.input.page===2?second:first;return {job:current};}});
  await app.flush();await app.click(app.button('Next chats'));assert.deepEqual(plain(app.writes[0].payload),{kind:'operation',operation:'teams_chats',input:{top:30,page:2}});
  assert.equal(app.select('Attention for Project room').props.value,'mentions');assert.ok(app.select('Attention for Other room'));await app.click(app.button('Previous chats'));
  assert.deepEqual(plain(app.writes[1].payload.input),{top:30,page:1});assert.equal(app.writes.length,2);app.unmount();
});

test('a pasted Teams chat link resolves metadata through the read-only operation and never applies prose improvement to the literal ID field',async()=>{
  const detail={...operationJob('teams_chat',{chat_id:chatId},{id:chatId,topic:'Exact linked room',chatType:'group'}),id:'chat-detail'};let current;
  const app=await mount({overview:()=>({jobs:current?[summary(current)]:[],settings:{}}),details:{[detail.id]:detail},post:(path,payload)=>{assert.equal(path,BASE+'/runs');current=detail;return {job:detail};}});
  await app.flush();await app.click(app.button('Chats'));
  const input=app.find(node=>node.type?.name==='Dictation' && node.props.placeholder.includes('Paste a Teams chat link'))[0];assert.equal(input.props.tidy,undefined);assert.equal(input.props.improve,undefined);
  input.props.onChange('https://teams.microsoft.com/l/chat/'+encodeURIComponent(chatId)+'/conversations?context=%7B%22contextType%22%3A%22chat%22%7D');await app.flush();await app.click(app.button('Find chat'));
  assert.deepEqual(plain(app.writes[0].payload),{kind:'operation',operation:'teams_chat',input:{chat_id:chatId}});assert.ok(app.select('Attention for Exact linked room'));assert.equal(app.writes.length,1);app.unmount();
});

test('chat link entry rejects other hosts and malformed or oversized IDs without navigation or a run',async()=>{
  const app=await mount({overview:{jobs:[],settings:{}}});await app.flush();await app.click(app.button('Chats'));
  for(const value of ['https://evil.example/l/chat/'+chatId,'https://teams.microsoft.com.evil.example/l/chat/'+chatId,'https://teams.microsoft.com/l/chat/bad/conversations','19:'+'x'.repeat(513),'https://teams.microsoft.com/l/chat/%E0%A4%A']){
    app.find(node=>node.type?.name==='Dictation' && node.props.placeholder.includes('Paste a Teams chat link'))[0].props.onChange(value);await app.flush();await app.click(app.button('Find chat'));
  }
  assert.equal(app.writes.length,0);assert.match(app.text,/chat link|chat ID/);app.unmount();
});

test('changing chat attention never leaves it and private chats expose no leave action',async()=>{
  const list=chatList();let settings={chat_rules:[]};
  const app=await mount({overview:()=>({jobs:[summary(list)],settings}),details:{[list.id]:list},post:(path,patch)=>{assert.equal(path,BASE+'/settings');settings={chat_rules:[plain(patch.chat_rule)]};return {settings};}});
  await app.flush();assert.equal(app.find(node=>node.type==='button' && text(node)==='Review leaving chat').length,1);
  await app.change(app.select('Attention for Project room'),'off');assert.equal(app.writes.length,1);assert.ok(app.writes.every(write=>write.path===BASE+'/settings'));assert.match(app.text,/Private chat/);assert.ok(app.select('Attention for A colleague, Another colleague'));app.unmount();
});

test('leave chat requires a read-only review, sends exactly one confirmed request and shows its receipt',async()=>{
  const list=chatList(),review=chatReview(),receipt=chatReceipt(),pending=deferred();let current=list,leaves=[];
  const app=await mount({overview:()=>({jobs:[summary(current)],settings:{},chat_leaves:leaves}),details:{[list.id]:list,[review.id]:review,[receipt.id]:receipt},post:(path,payload)=>{
    if(path===BASE+'/runs'){current=review;return {job:review};}assert.equal(path,BASE+'/chats/leave');return pending.promise;
  }});
  await app.flush();assert.equal(app.find(node=>node.type==='button' && text(node)==='Confirm leave chat').length,0);
  await app.click(app.button('Review leaving chat'));assert.deepEqual(plain(app.writes[0].payload),{kind:'operation',operation:'chat_leave_review',input:{chat_id:chatId}});assert.match(app.text,/Leave Project room\?/);assert.match(app.text,/someone may need to add you again/);
  const confirm=app.button('Confirm leave chat'),request=confirm.props.onClick();await app.flush();confirm.props.onClick();assert.equal(app.writes.length,2);
  assert.deepEqual(plain(app.writes[1].payload),{run_id:review.id,chat_id:chatId,confirm:true});
  current=receipt;leaves=[receipt];pending.resolve({job:receipt});await request;await app.flush();assert.match(app.text,/You left this chat/);assert.equal(app.writes.length,2);app.unmount();
});

test('stale chat confirmations cannot leave after navigating away and back or after the review changes',async()=>{
  let review=chatReview();const brief=job('daily','completed','brief','Saved daily brief.');
  const app=await mount({get:path=>path===BASE+'/overview'?{jobs:[summary(review),summary(brief)],settings:{}}:path.endsWith('/'+review.id)?{job:review}:{job:brief}});
  await app.flush();const oldView=app.button('Confirm leave chat');await app.click(app.button('My brief'));await app.click(app.button('Chats'));await oldView.props.onClick();await app.flush();assert.equal(app.writes.length,0);
  const oldReview=app.button('Confirm leave chat');review=plain(review);review.result.sources[0].data.approved.expected_membership_id='changed-membership';await app.advance(3500);await oldReview.props.onClick();await app.flush();assert.equal(app.writes.length,0);app.unmount();
});

test('failed or expired chat leave reviews do not retry or claim the user left',async()=>{
  const review=chatReview();const app=await mount({overview:{jobs:[summary(review)],settings:{}},details:{[review.id]:review},post:()=>{throw new Error('API 400: {"error":"Membership changed"}');}});
  await app.flush();const confirm=app.button('Confirm leave chat');await app.click(confirm);assert.match(app.text,/Membership changed/);assert.match(app.text,/Review the chat again before retrying/);assert.ok(app.button('Confirm leave chat').props.disabled);await confirm.props.onClick();await app.flush();assert.equal(app.writes.length,1);assert.doesNotMatch(app.text,/You left this chat/);app.unmount();
  const expired=chatReview('expired-review');expired.result.sources[0].data.approved.expires_at='2000-01-01T00:00:00Z';const reopened=await mount({overview:{jobs:[summary(expired)],settings:{}},details:{[expired.id]:expired}});await reopened.flush();assert.equal(reopened.find(node=>node.type==='button' && text(node)==='Confirm leave chat').length,0);assert.equal(reopened.writes.length,0);reopened.unmount();
});

test('chat leave background jobs restore without POST and a late confirmation cannot replace My brief',async()=>{
  const review=chatReview(),brief=job('daily','completed','brief','Keep my brief visible.'),running=chatReceipt('running'),receipt=chatReceipt(),pending=deferred();let current=review,leaves=[];
  const app=await mount({overview:()=>({jobs:[summary(current),summary(brief)],settings:{},chat_leaves:leaves}),details:{[review.id]:review,[brief.id]:brief,[running.id]:running,[receipt.id]:receipt},post:()=>pending.promise});
  await app.flush();const request=app.button('Confirm leave chat').props.onClick();await app.flush();await app.click(app.button('My brief'));current=receipt;leaves=[receipt];pending.resolve({job:receipt});await request;await app.flush();assert.match(app.text,/Keep my brief visible/);assert.doesNotMatch(app.text,/Chat leave result/);app.unmount();
  const active=await mount({overview:{jobs:[summary(running),summary(brief)],settings:{},chat_leaves:[running]},details:{[running.id]:running,[brief.id]:brief}});await active.flush();assert.match(active.text,/Leaving this chat/);assert.equal(active.writes.length,0);active.unmount();
  const done=await mount({overview:{jobs:[summary(chatList()),summary(receipt)],settings:{chat_rules:[{chat_id:chatId,name:'Project room',mode:'brief'}]},chat_leaves:[receipt]},details:{'chat-list':chatList(),[receipt.id]:receipt}});await done.flush();assert.equal(done.select('Attention for Project room').props.value,'off');assert.ok(done.select('Attention for Project room').props.disabled);assert.ok(done.button('Review leaving chat').props.disabled);assert.match(done.text,/You left this chat/);assert.equal(done.writes.length,0);done.unmount();
});

test('confirmed remote leave stays disabled if a later local update failed while uncertain receipts do not claim success',async()=>{
  const list=chatList(),left=chatReceipt('failed');left.result={chat_leave:{chat_id:chatId,status:'left',left:true}};left.error='Could not save the local choice.';
  const app=await mount({overview:{jobs:[summary(list)],settings:{},chat_leaves:[left]},details:{[list.id]:list}});await app.flush();
  assert.ok(app.select('Attention for Project room').props.disabled);assert.ok(app.button('Review leaving chat').props.disabled);assert.match(app.text,/You left this chat/);assert.match(app.text,/A local update needs attention/);assert.equal(app.writes.length,0);app.unmount();
  const uncertain=chatReceipt('failed');uncertain.result={chat_leave:{chat_id:chatId,status:'uncertain',left:false}};uncertain.error='Microsoft did not confirm the result.';
  const retry=await mount({overview:{jobs:[summary(list)],settings:{},chat_leaves:[uncertain]},details:{[list.id]:list}});await retry.flush();assert.ok(!retry.button('Review leaving chat').props.disabled);assert.doesNotMatch(retry.text,/You left this chat/);assert.match(retry.text,/Could not confirm leaving/);assert.equal(retry.writes.length,0);retry.unmount();
});

test('a re-added group can check membership without leaving and a newer verified review unlocks its controls across reopening',async()=>{
  const list=chatList(),oldLeave=chatReceipt(),review=chatReview('membership-reviewed');oldLeave.updated_at='2026-10-15T08:01:00Z';review.updated_at='2026-10-15T08:05:00Z';
  const newerLeave={...chatReceipt(),id:'left-again',updated_at:'2026-10-15T08:10:00Z',run_id:review.id};let current=list,leaves=[oldLeave],proofs=[];
  const settings={chat_rules:[{chat_id:chatId,name:'Project room',mode:'off'}]};
  const overview=()=>({jobs:[summary(current),summary(list)],settings,chat_leaves:leaves,chat_memberships:proofs});
  const details={[list.id]:list,[review.id]:review,[newerLeave.id]:newerLeave};
  const app=await mount({overview,details,post:(path,payload)=>{
    if(path===BASE+'/runs'){assert.deepEqual(plain(payload),{kind:'operation',operation:'chat_leave_review',input:{chat_id:chatId}});current=review;proofs=[{chat_id:chatId,review_id:review.id,checked_at:review.updated_at}];return {job:review};}
    assert.equal(path,BASE+'/chats/leave');current=newerLeave;leaves=[newerLeave,oldLeave];return {job:newerLeave};
  }});
  await app.flush();assert.ok(app.select('Attention for Project room').props.disabled);assert.ok(!app.button('Check membership again').props.disabled);
  await app.click(app.button('Check membership again'));assert.equal(app.writes.length,1);assert.equal(app.writes[0].path,BASE+'/runs');
  assert.ok(!app.select('Attention for Project room').props.disabled);assert.ok(app.button('Confirm leave chat'));assert.match(app.text,/membership has since been verified again/);
  const reopened=await mount({overview:overview(),details});await reopened.flush();assert.ok(!reopened.select('Attention for Project room').props.disabled);assert.ok(reopened.button('Confirm leave chat'));assert.equal(reopened.writes.length,0);reopened.unmount();
  await app.click(app.button('Confirm leave chat'));assert.equal(app.writes.length,2);assert.deepEqual(plain(app.writes[1].payload),{run_id:review.id,chat_id:chatId,confirm:true});
  assert.ok(app.select('Attention for Project room').props.disabled);assert.ok(!app.button('Check membership again').props.disabled);assert.equal(app.find(node=>node.type==='button' && text(node)==='Confirm leave chat').length,0);app.unmount();
});

test('chat metadata or an older or equal membership check cannot unlock a recorded leave',async()=>{
  const detail={...operationJob('teams_chat',{chat_id:chatId},{id:chatId,topic:'Project room',chatType:'group',members:[{displayName:'Me',userId:'my-user'}]}),id:'metadata-only'},left=chatReceipt();left.updated_at='2026-10-15T08:05:00Z';
  for(const checkedAt of [null,'2026-10-15T08:04:00Z','2026-10-15T08:05:00Z']){
    const app=await mount({overview:{jobs:[summary(detail)],settings:{},chat_leaves:[left],chat_memberships:checkedAt?[{chat_id:chatId,review_id:'old-review',checked_at:checkedAt}]:[]},details:{[detail.id]:detail}});
    await app.flush();assert.ok(app.select('Attention for Project room').props.disabled);assert.ok(!app.button('Check membership again').props.disabled);assert.doesNotMatch(app.text,/membership has since been verified again/);assert.equal(app.writes.length,0);app.unmount();
  }
});
