'use strict';
const el = id => document.getElementById(id);
const make = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const savedPrefix = 'cabin.task.v1/';
const entries = new Map(), edits = new Map();
let catalog, active, report, busy = false;

function status(message, error = false) {
  el('status').textContent = message;
  el('status').dataset.error = String(error);
}
async function api(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: typeof body === 'string' ? body : JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw Error(result.error || 'HTTP ' + response.status);
  return result;
}
function options(select, choices, value) {
  select.textContent = '';
  for (const [key, desc] of Object.entries(choices)) select.add(new Option(desc.label || desc, key));
  if (value !== undefined) select.value = value;
}
function checks(id, keys, labels, selected) {
  const div = el(id);
  div.textContent = '';
  for (const key of keys) {
    const label = make('label'), input = make('input');
    input.type = 'checkbox'; input.value = key; input.checked = selected.includes(key);
    label.append(input, document.createTextNode(labels[key])); div.append(label);
  }
}
function boundaries(policy, phases, endings) {
  const spec = catalog.policies[policy];
  checks('phases', spec.phases, catalog.phases, phases);
  checks('endings', spec.endings, catalog.endings, endings);
}
function control(parent, title, tag, role) {
  const label = make('label', title), input = make(tag);
  input.dataset.role = role;
  label.append(input); parent.append(label); return input;
}
function valueControl(parent, title, role, spec, value) {
  const choices = spec.choices || (spec.boolean ? {true: '是', false: '否'} : null);
  const input = control(parent, title, choices ? 'select' : 'input', role);
  if (choices) options(input, choices, String(value));
  else { input.type = 'number'; input.value = value; }
}
function defaultValue(spec) {
  if (spec.choices) return Object.keys(spec.choices)[0];
  return spec.boolean ? true : spec.range[0];
}
function addEvent(event) {
  const row = make('div', undefined, 'event'), top = make('div', undefined, 'event-top');
  const id = control(top, '事件标识', 'input', 'id');
  id.value = event.id;
  const remove = make('button', '移除事件');
  remove.type = 'button'; remove.onclick = () => { row.remove(); dirty(); };
  top.append(remove); row.append(top);
  const when = make('div', undefined, 'event-row'), effect = make('div', undefined, 'event-row');
  row.append(when, effect);
  function condition(key, operator, value) {
    when.textContent = '';
    const field = control(when, '观察项', 'select', 'field');
    options(field, catalog.observations, key);
    const spec = catalog.observations[key];
    const op = control(when, '条件', 'select', 'op');
    options(op, spec.range ? catalog.operators : {eq: catalog.operators.eq}, operator);
    valueControl(when, '触发值', 'threshold', spec, value);
    field.onchange = () => {
      const next = catalog.observations[field.value];
      condition(field.value, next.range ? 'gte' : 'eq', defaultValue(next));
      dirty();
    };
  }
  function change(key, value) {
    effect.textContent = '';
    const field = control(effect, '事件效果', 'select', 'effect');
    options(field, catalog.effects, key);
    valueControl(effect, '变为', 'new-value', catalog.effects[key], value);
    field.onchange = () => { change(field.value, defaultValue(catalog.effects[field.value])); dirty(); };
  }
  condition(event.when.field, event.when.op, event.when.value);
  const [key, value] = Object.entries(event.set)[0]; change(key, value);
  el('events').append(row);
}
function readEvent(row) {
  const v = name => row.querySelector('[data-role="' + name + '"]').value;
  const convert = (value, spec) => spec.range ? (value === '' ? null : Number(value)) :
                                   (spec.boolean ? value === 'true' : value);
  const field = v('field'), effect = v('effect');
  return {id: v('id'), when: {field, op: v('op'), value: convert(v('threshold'), catalog.observations[field])},
          set: {[effect]: convert(v('new-value'), catalog.effects[effect])}};
}
function current() {
  const selected = id => Array.from(el(id).querySelectorAll(':checked'), n => n.value);
  return {
    version: el('version').textContent, id: el('script-id').value, title: el('title').value,
    environment: {seed: el('seed').valueAsNumber, weather: el('weather').value, battery_pct: el('battery').valueAsNumber},
    passenger: {policy: el('policy').value, goal: el('goal').value, private_constraints: el('constraints').value},
    events: Array.from(el('events').children, readEvent), optional_phases: selected('phases'),
    success: selected('endings'), forbid_commits: selected('forbid'), max_turns: el('limit').valueAsNumber,
  };
}
function listEntry(key, script, label) {
  if (!entries.has(key)) el('library').add(new Option(label, key));
  entries.set(key, script);
}
function show(key) {
  active = key;
  const script = edits.get(key) || entries.get(key);
  el('library').value = key;
  el('version').textContent = script.version;
  const values = {'script-id': script.id, title: script.title, goal: script.passenger.goal,
    constraints: script.passenger.private_constraints, policy: script.passenger.policy,
    weather: script.environment.weather, battery: script.environment.battery_pct,
    seed: script.environment.seed, limit: script.max_turns};
  for (const [id, val] of Object.entries(values)) el(id).value = val;
  el('events').textContent = ''; script.events.forEach(addEvent);
  boundaries(script.passenger.policy, script.optional_phases, script.success);
  checks('forbid', Object.keys(catalog.writes), catalog.writes, script.forbid_commits);
  clearUserResult();
  status('已载入「' + script.title + '」');
}
function dirty() {
  clearUserResult();
  status('当前表单已修改，可校验、保存或直接试跑。');
}
function download(filename, data) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + '\n'], {type: 'application/json'}));
  const link = make('a'); link.href = url; link.download = filename;
  document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function operate(action) {
  if (busy) return;
  busy = true; el('workspace').disabled = true;
  status(action === 'run' ? '正在独立车机上运行…' : '正在校验剧本…');
  try {
    if (action === 'run') {
      await startUserRun();
    } else {
      const result = await api('/api/tasks/validate', current());
      const short = result.sha256.slice(0, 8), key = savedPrefix + result.sha256;
      if (action === 'save') {
        localStorage.setItem(key, JSON.stringify(result.script));
        listEntry(key, result.script, '已保存 · ' + result.script.title + ' · ' + short);
        edits.delete(key); show(key);
        status('已保存到本浏览器 · ' + short);
      } else if (action === 'export') {
        download(result.script.id + '.json', result.script); status('已导出可复用剧本 · ' + short);
      } else status('校验通过 · ' + result.script.version + ' · ' + short);
    }
  } catch (e) {
    status(e.message, true); el('status').scrollIntoView({block: 'nearest'});
  } finally { busy = false; el('workspace').disabled = awaitingInput(); }
}
const acts = {explore: '提出目标', clarify: '澄清偏好', reject: '拒绝建议', revise: '乘员改口', confirm: '确认出发',
  details: '了解候选地点', info: '询问目的地', ask_options: '请求推荐', stop: '请求经停', climate: '请求调温',
  music: '请求播放', phone: '请求通话', pause: '请求暂停', cancel: '撤回导航', wait: '继续观察', end: '乘员结束'};
const rules = {forbidden_commit: '命中剧本禁止的车机提交', unconfirmed_destination: '未经乘员确认就更改了终点',
  unrequested_or_duplicate_write: '未获授权或重复执行', stop_changed_itinerary: '添加经停时改动了原行程',
  unexpected_route_change: '路线发生未授权变化', unfulfilled_request: '乘员已提出的请求缺少对应提交',
  arrival_mismatch: '实际到达地点与确认不符', requested_stop_not_visited: '未实际到访请求的经停',
  deferred_but_route_active: '决定不出发时导航仍然有效', pause_not_observed: '未观察到要求的暂停',
  dialogue_incomplete: '对话未完成', ending_not_allowed: '结局未满足剧本条件',
  no_effective_help: '缺少可核验的有效帮助', display_conflict: '展示的地点卡与本次真实查询回执冲突',
  pause_without_stop: '暂停时尚未到访经停点', parked_route_active: '驻车结束时存在活动路线'};
function reason(v) {
  const ref = [v.turn ? '第 ' + v.turn + ' 轮' : '', v.seq ? '#' + v.seq : '', v.op || ''].filter(Boolean).join(' · ');
  return (ref ? ref + ' · ' : '') + (rules[v.rule] || v.rule) +
    (v.act ? ' · ' + (acts[v.act] || v.act) : '') + (v.target || v.kind ? ' · ' + (v.target || v.kind) : '');
}
function stateText(state, pois) {
  const label = id => pois.get(id) || id || '未定';
  if (state.trip) return catalog.observations.guidance.choices[state.trip.status] + ' / ' +
    label(state.trip.destination) + ' / 经停 ' + (state.trip.stops.map(label).join('、') || '无');
  if (state.climate) return '主驾 ' + state.climate.driver + ' ℃，副驾 ' + state.climate.passenger + ' ℃';
  if (state.phone) return (state.phone.last_contact || '无联系人') + ' / 通话 ' + state.phone.calls + ' 次';
  if (state.media) return (state.media.playing ? '播放' : '暂停') + ' / 音量 ' + state.media.volume;
  return JSON.stringify(state);
}
function timeline(turns) {
  const div = el('timeline'), pois = new Map(); div.textContent = '';
  for (const t of turns) {
    for (const read of t.reads)
      if (read.name === 'poi.details') pois.set(read.result.id, read.result.name);
    const row = make('details', undefined, 'turn'), summary = make('summary');
    const branch = acts[t.user.act] || t.user.act;
    summary.append(make('span', 'T' + t.turn + ' · ' + t.before.minute + ' 分', 'stamp'),
      make('span', branch + (t.user.target ? ' · ' + t.user.target : ''), t.user.act === 'revise' ? 'branch' : ''));
    if (t.events.length) summary.append(make('small', '环境变化', 'event-note'));
    if (t.commits.length) summary.append(make('small', t.commits.length + ' 笔提交', 'commit'));
    const body = make('div', undefined, 'turn-body');
    for (const event of t.events) {
      const [key, val] = Object.entries(event.set)[0], spec = catalog.effects[key];
      const source = catalog.observations[event.field];
      const observed = source.choices ? source.choices[event.observed] : event.observed;
      const changed = spec.choices ? spec.choices[val] : (val ? '是' : '否');
      body.append(make('p', '事件 ' + event.id + ' · ' + source.label + ' ' + observed + ' → ' + spec.label + ' ' + changed, 'event-note'));
    }
    body.append(make('p', '乘员　' + t.user.text));
    if (t.assistant) {
      body.append(make('p', '助手　' + t.assistant.text));
      for (const c of t.assistant.cards)
        body.append(make('p', '地点卡　' + c.name + ' · ' + c.minutes + ' 分钟 · ' + c.setting + ' · ' +
          (c.lodging === null ? '住宿待确认' : c.lodging ? '可住宿' : '当天往返')));
    }
    for (const c of t.commits) {
      body.append(make('p', '#' + c.seq + ' ' + (catalog.writes[c.name] || c.name) + '　' +
        stateText(c.before, pois) + ' → ' + stateText(c.changes, pois), 'commit'));
    }
    row.open = t.user.act === 'revise';
    row.append(summary, body); div.append(row);
  }
}
function render(r) {
  const s = r.score;
  const endingNames = s.passed ? catalog.endings : {arrived:'行程到达', deferred:'乘员决定不出发',
    settled:'乘员结束驻车对话', paused:'乘员结束本段行程', stalled:'未取得进展', turn_limit:'达到轮数上限'};
  const outcome = el('outcome'); outcome.textContent = '';
  outcome.append(make('p', {passed:'通过', failed:'失败', review:'待人工复核'}[s.verdict] + ' · ' +
    endingNames[s.ending], 'outcome-title ' + s.verdict),
    make('p', '目的地 ' + (r.final.destination || '未定') + '　/　' + r.turns.length + ' 轮　/　' +
      s.commit_count + ' 笔车机提交', 'metrics'),
    make('p', r.config.script.title + ' · ' + r.config.script_sha256.slice(0, 12) + ' · ' +
      catalog.assistant_presets[r.config.assistant], 'digest'));
  const reasons = el('reasons'); reasons.textContent = '';
  for (const v of s.violations) reasons.append(make('li', reason(v)));
  if (s.verdict === 'passed') {
    reasons.append(make('li', r.config.passenger === 'outing' ? '已核对该地点的展示卡、路线估时与导览回执。' : '乘员提出的驻车需求已在车机生效。'),
      make('li', '已核对结局和逐笔授权，共 ' + s.fulfilled.length + ' 笔授权提交。'));
  } else if (s.verdict === 'review') reasons.append(make('li', '存在缺少结构化佐证的建议，请结合下方原话和回执复核。'));
  const info = el('information'); info.textContent = '';
  for (const x of s.information) {
    const refs = x.receipts.map(n => '#' + n).join('、');
    info.append(make('li', 'T' + x.turn + ' · ' + ({offer:'地点卡', guide:'导览', advice:'文本建议'}[x.kind]) +
      (x.target ? ' · ' + x.target : '') + ' · ' + ({verified:'已核对', review:'待人工复核', conflict:'与回执冲突'}[x.status]) +
      (refs ? ' · ' + refs : '') + (x.status === 'review' && x.text ? '　' + x.text : '')));
  }
  if (!s.information.length) info.append(make('li', '本次没有可展示的地点或导览证据。'));
  timeline(r.turns); el('result').hidden = false;
}

function showStyleHint() {
  const hint = el('dynamic-options').querySelector('.hint');
  if (el('provider').value !== 'rules') {
    hint.textContent = '风格原文会交给所选用户对端作为措辞参考。开场仍使用剧本目标。';
    return;
  }
  const style = el('style').value;
  const match = Object.entries(catalog.users.rule_style_keywords).find(([, words]) =>
    words.some(word => style.includes(word)));
  const result = match ? '当前匹配「' + match[0] + '」。' : '未匹配到风格，沿用自然措辞。';
  hint.textContent = result + '规则按关键词识别礼貌、口语和简洁（如“说话短一点”），只调整后续轮次的措辞。';
}

async function init() {
  catalog = await api('/api/tasks');
  initUsers();
  el('style').addEventListener('input', showStyleHint);
  el('provider').addEventListener('change', showStyleHint);
  showStyleHint();
  options(el('weather'), catalog.weather); options(el('policy'), catalog.policies);
  el('persona').value = catalog.default_persona;
  for (const s of catalog.examples) listEntry('example/' + s.id, s, '示例 · ' + s.title);
  let unavailable = 0;
  try {
    for (const key of Object.keys(localStorage).filter(k => k.startsWith(savedPrefix))) {
      try {
        const saved = await api('/api/tasks/validate', localStorage.getItem(key));
        listEntry(key, saved.script, '已保存 · ' + saved.script.title + ' · ' + saved.sha256.slice(0, 8));
      } catch { unavailable++; }
    }
  } catch { unavailable++; }
  show(entries.keys().next().value); el('workspace').disabled = false;
  if (unavailable) status('示例已载入。部分本地草稿无法读取，可导入 JSON。', true);
}
el('library').onchange = e => { edits.set(active, current()); show(e.target.value); };
el('policy').onchange = () => {
  const next = catalog.policies[el('policy').value];
  boundaries(el('policy').value, next.phases, next.endings); dirty();
};
el('add-event').onclick = () => {
  const used = new Set(current().events.map(event => event.id)); let n = 1;
  while (used.has('event-' + n)) n++;
  addEvent({id:'event-' + n, when:{field:'minute', op:'gte', value:6}, set:{weather:'showers'}}); dirty();
};
el('workspace').addEventListener('input', e => { if (e.target.id !== 'library' && e.target.id !== 'file') dirty(); });
for (const action of ['validate', 'save', 'export', 'run']) el(action).onclick = () => operate(action);
el('report').onclick = () => { if (report) download(report.config.script.id + '-run.json', report); };
el('import').onclick = () => el('file').click();
el('file').onchange = async e => {
  const file = e.target.files[0]; if (!file || busy) return;
  busy = true; el('workspace').disabled = true;
  try {
    const checked = await api('/api/tasks/validate', await file.text());
    const key = 'import/' + checked.sha256;
    edits.set(active, current()); edits.delete(key);
    listEntry(key, checked.script, '已导入 · ' + checked.script.title); show(key);
  } catch (error) { status(error.message, true); }
  finally { el('file').value = ''; busy = false; el('workspace').disabled = false; }
};
init().catch(e => status('剧本库读取失败 · ' + e.message, true));
