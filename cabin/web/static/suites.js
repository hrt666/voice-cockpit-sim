'use strict';

// The browser dispatches one atomic case/seed at a time. SQLite is authoritative
// after a pause, a lost HTTP response, a reload or a second tab running the same plan.
const {initSuites, openSuite, leaveSuite} = (() => {
  const controls = ['task-04-withdraw', 'task-07', 'task-08'];
  const statuses = {
    pending: '等待', running: '运行中', stable: '均通过', expected_failure: '预期负例',
    regression: '回退', improved: '改善', both_failed: '均失败', unpaired: '配对不符',
    passed: '通过', failed: '失败', not_triggered: '未触发', review: '待复核', error: '执行异常',
  };
  let suite = null, running = false, pause = false, revision = 0, retry = null;
  const checkboxes = () => [...el('suite-cases').querySelectorAll('input')];
  const post = (path, data) => request(path, {method: 'POST',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
  const caseName = id => id === 'task-04-withdraw' ? 'TASK-04 撤销' : id.toUpperCase();

  function seeds(raw) {
    const match = raw.trim().match(/^(\d+)\s*-\s*(\d+)$/);
    const list = match ? [] : raw.split(/[,，]/).map(s => s.trim());
    if (match) {
      const length = Number(match[2]) - Number(match[1]) + 1;
      if (length < 1 || length > 20) throw Error('请使用递增范围，最多 20 个种子。');
      for (let i = 0; i < length; i++) list.push(String(Number(match[1]) + i));
    }
    if (!list.length || list.length > 20 || list.some(s => !/^\d+$/.test(s) || Number(s) > 2147483647))
      throw Error('请填写 1 至 20 个整数种子，范围为 0 至 2147483647。');
    const values = list.map(Number);
    if (new Set(values).size !== values.length) throw Error('请移除重复种子。');
    return values;
  }

  function visibleConfig(config) {
    if (!config) return '';
    const {cases, seeds, assistants, gate, user} = config;
    return JSON.stringify([cases, seeds, assistants, gate, user.style]);
  }

  function configureQueue() {
    const gate = el('suite-gate').value, locked = gate === 'controls';
    el('suite-a').disabled = el('suite-b').disabled = locked;
    if (locked) {
      el('suite-a').value = 'outdoors';
      el('suite-b').value = 'premature';
    }
    el('gate-hint').textContent = locked
      ? '基线须全部通过。B 须命中撤销下限、部分取消和未播指代三类指定失败，其余结果须通过。'
      : '任一失败、证据不足、未触发或回放不一致都会阻断门禁。可单独运行 A。';
    const selected = checkboxes().filter(b => b.checked).map(b => b.value);
    // Preserve the order of a reopened CLI plan, which also determines A/B dispatch.
    const saved = suite?.config.cases || [];
    const cases = [...saved.filter(id => selected.includes(id)), ...selected.filter(id => !saved.includes(id))];
    el('suite-all').checked = cases.length === checkboxes().length;
    el('suite-all').indeterminate = cases.length > 0 && !el('suite-all').checked;
    const assistants = [el('suite-a').value, el('suite-b').value].filter(Boolean);
    const user = {version: catalog.users.version, mode: 'dynamic', channel: 'text', provider: 'rules',
      preferences: suite?.config.user.preferences ?? catalog.users.default_preferences, style: el('suite-style').value};
    let config, error = '';
    try {
      if (!cases.length) throw Error('请至少选择一个剧本。');
      if (locked && controls.some(c => !cases.includes(c))) throw Error('负例自检需要 TASK-07、08 和 TASK-04 撤销下限。');
      if (assistants[0] === assistants[1]) throw Error('请为 A 和 B 选择不同助手。');
      if (!user.style.trim()) throw Error('请填写表达风格。');
      config = {cases, seeds: seeds(el('suite-seeds').value), assistants, gate, user};
    } catch (err) { error = err.message; }
    el('suite-invalid').textContent = error;
    el('suite-changes').hidden = !suite || visibleConfig(config) === visibleConfig(suite.config);
    el('suite-run').disabled = running || Boolean(error);
    el('suite-size').textContent = config ? cases.length * config.seeds.length * assistants.length + ' 次运行' : '请检查配置';
    if (!suite) preview(config);
    return config;
  }

  function preview(config) {
    const rows = [];
    for (const id of config?.cases || []) {
      for (const seed of config.seeds) rows.push({case: id, seed, runs: [], status: 'pending', index: rows.length});
    }
    render({config: config || {assistants: []}, rows, total: rows.length, done: 0, gate: 'pending', arm_counts: {}});
  }

  function tone(status) {
    if (['passed', 'stable'].includes(status)) return 'passed';
    if (['not_triggered', 'review', 'expected_failure'].includes(status)) return 'review';
    if (status === 'running') return 'active';
    return status === 'pending' ? 'quiet' : 'failed';
  }

  function link(label, href, className) {
    const a = make('a', label, className);
    a.href = href;
    return a;
  }

  function rowView(row, paired) {
    const tr = make('tr'), name = make('th');
    name.scope = 'row';
    name.append(make('strong', caseName(row.case)), make('small', 'seed ' + row.seed));
    tr.dataset.index = row.index;
    tr.dataset.status = row.status;
    tr.append(name);
    for (const n of [0, 1]) {
      const cell = make('td'), run = row.runs[n];
      cell.hidden = n === 1 && !paired;
      cell.dataset.side = n ? 'B' : 'A';
      if (!run) cell.textContent = '—';
      else {
        const a = link(statuses[run.status] + ' · ' + run.commits + ' 笔', '#run=' + run.run_id, tone(run.status));
        a.title = run.assistant + ' · ' + run.run_id + ' · ' + (run.replay.matches ? '回放一致' : '回放不一致');
        cell.append(a);
      }
      tr.append(cell);
    }
    const result = make('td'), actions = make('td');
    result.append(make('span', statuses[row.status], tone(row.status)));
    if (row.gate === 'failed') result.append(make('small', '门禁阻断', 'failed'));
    if (row.runs.length) {
      const [a, b] = row.runs;
      const url = '/replay#run=' + a.run_id + (b ? '&compare=' + b.run_id : '') + '&suite=' + suite.id;
      actions.append(link(b ? '对比回放' : '回放', url));
      const side = row.runs.findIndex(r => r.status !== 'passed');
      if (side !== -1) {
        const run = row.runs[side];
        const issue = run.issues.find(c => c.status === 'failed') || run.issues[0];
        const order = issue?.orders.at(-1);
        if (order != null) {
          const jump = link('定位 #' + order, url + '&side=' + side + '&event=' + order, 'issue-link');
          jump.title = issue.label + ' · ' + issue.reason;
          actions.append(jump);
        }
        const note = run.untriggered.length ? run.untriggered.join(', ') :
          (row.status === 'expected_failure' ? row.expected_failure : issue?.id || run.errors[0]?.stage);
        if (note) result.append(make('small', note));
      }
    }
    tr.append(result, actions);
    tr.dataset.case = row.case;
    tr.dataset.seed = row.seed;
    tr.dataset.stable = ['passed', 'stable'].includes(row.status) && row.gate !== 'failed' ? 'yes' : 'no';
    return tr;
  }

  function initFilters() {
    const group = el('queue-filter'), scenario = el('queue-case'), seed = el('queue-seed');
    group.hidden = !suite || suite.config.seeds.length === 1;
    const id = suite?.id || '';
    if (group.dataset.batch === id) return;
    group.dataset.batch = id;
    scenario.replaceChildren(new Option('全部剧本', ''));
    seed.replaceChildren(new Option('全部种子', ''));
    if (!suite) return;
    for (const item of suite.config.cases) scenario.add(new Option(caseName(item), item));
    for (const value of suite.config.seeds) seed.add(new Option('种子 ' + value, value));
    el('suite-diff').checked = false;
    try {
      const last = JSON.parse(sessionStorage.getItem('cabin.queue-filters'));
      if (last?.id === id) {
        scenario.value = last.scenario;
        seed.value = last.seed;
        el('suite-diff').checked = last.diff;
      }
    } catch { /* Filtering also works with session storage disabled. */ }
  }

  function filterRows(save = false) {
    const scenario = el('queue-case').value, seed = el('queue-seed').value, diff = el('suite-diff').checked;
    let count = 0;
    for (const tr of el('suite-rows').rows) {
      const data = tr.dataset;
      tr.hidden = Boolean((scenario && scenario !== data.case) || (seed && seed !== data.seed)
        || (diff && data.stable === 'yes'));
      if (!tr.hidden) count++;
    }
    el('suite-none').hidden = count > 0;
    el('queue-matches').textContent = '显示 ' + count + ' 组 · 导出保留全批';
    if (!save || !suite) return;
    try {
      sessionStorage.setItem('cabin.queue-filters', JSON.stringify({id: suite.id, scenario, seed, diff}));
    } catch { /* The filters themselves are independent of storage. */ }
  }

  function updateProgress(snapshot) {
    const count = snapshot.arm_counts;
    el('suite-progress').max = Math.max(snapshot.total, 1);
    el('suite-progress').value = snapshot.done;
    el('suite-progress-text').textContent = snapshot.done + ' / ' + snapshot.total + ' 组完成';
    const metrics = [['通过', count.passed, 'passed'], ['失败', count.failed, 'failed'],
      ['未触发', count.not_triggered, 'review'], ['待复核', count.review, 'review'], ['异常', count.error, 'failed']];
    el('suite-metrics').replaceChildren(...metrics.map(([label, n, cls]) => {
      const span = make('span', label + ' ');
      span.append(make('b', String(n || 0), n ? cls : ''));
      return span;
    }));
    const gate = el('gate-status');
    gate.textContent = '门禁' + (snapshot.gate === 'pending' ? '待定' : statuses[snapshot.gate]);
    gate.className = tone(snapshot.gate);
    filterRows();
  }

  function controlsState() {
    el('suite-setup').disabled = running;
    el('suite-pause').hidden = !running;
    el('suite-pause').disabled = pause;
    el('suite-diff').disabled = running;
    el('queue-case').disabled = el('queue-seed').disabled = running;
    el('suite-resume').hidden = running || !suite || suite.done === suite.total;
    el('suite-export').hidden = running || !suite;
    el('suite-refresh').disabled = running;
    el('suite-history').querySelectorAll('button').forEach(b => { b.disabled = running; });
    el('single-view').disabled = running;
  }

  function render(snapshot) {
    initFilters();
    const [a, b] = snapshot.config.assistants;
    el('queue-a').textContent = a ? 'A · ' + a : '基线 A';
    el('queue-b').textContent = 'B · ' + b;
    el('queue-b').hidden = !b;
    el('suite-rows').replaceChildren(...snapshot.rows.map(row => rowView(row, Boolean(b))));
    el('suite-manifest').hidden = !suite;
    if (suite) {
      el('suite-export').href = '/api/experiments/suites/' + suite.id + '/archive.zip';
      el('suite-export').download = 'regression-' + suite.id + '.zip';
      const {id, plan_sha256, runtime, config, script_sha256} = suite;
      el('suite-details').textContent = json({id, plan_sha256, runtime, config, script_sha256});
    }
    updateProgress(snapshot);
    controlsState();
    el('suite-state').textContent = !suite ? '预览 · 每组交替按 A/B 或 B/A 执行，按助手身份对齐。'
      : suite.done < suite.total ? '已保存进度 · 继续时沿用创建批次的配置。'
      : '批次 ' + suite.id.slice(0, 12) + ' · 预期负例 ' + (suite.counts.expected_failure || 0) + ' 组 · 失败数含预期负例';
  }

  function replaceRow(row) {
    const current = el('suite-rows').querySelector('tr[data-index="' + row.index + '"]');
    current.replaceWith(rowView(row, suite.config.assistants.length > 1));
  }

  async function recent(version = revision) {
    const {suites} = await request('suites');
    if (version !== revision) return;
    const nodes = suites.map(item => {
      const button = make('button', undefined, 'history-item');
      const gate = item.gate === 'pending' ? '待定' : statuses[item.gate];
      button.append(make('code', item.id.slice(0, 12)),
        make('span', item.done + '/' + item.total + ' 组 · 门禁' + gate, tone(item.gate)),
        make('small', new Date(item.created_at).toLocaleString('zh-CN')));
      button.setAttribute('aria-pressed', String(item.id === suite?.id));
      button.disabled = running;
      button.onclick = () => {
        if (location.hash === '#suite=' + item.id) openSuite(item.id);
        else location.hash = 'suite=' + item.id;
      };
      return button;
    });
    el('suite-history').replaceChildren(...(nodes.length ? nodes : [make('p', '本机还没有批跑记录。', 'hint pad')]));
  }

  function copyConfig(config) {
    checkboxes().forEach(input => { input.checked = config.cases.includes(input.value); });
    const {seeds} = config;
    const contiguous = seeds.length > 2 && seeds.every((value, index) => value === seeds[0] + index);
    el('suite-seeds').value = contiguous ? seeds[0] + '-' + seeds.at(-1) : seeds.join(',');
    el('suite-gate').value = config.gate;
    el('suite-a').value = config.assistants[0];
    el('suite-b').value = config.assistants[1] || '';
    el('suite-style').value = config.user.style;
    configureQueue();
  }

  async function runQueue(create) {
    if (running) return;
    const config = create ? configureQueue() : suite?.config;
    if (!config) return;
    const version = ++revision;
    running = true;
    pause = false;
    controlsState();
    status(create ? '正在保存批跑配置…' : '正在核对进度…');
    try {
      let next;
      if (create) {
        const key = JSON.stringify(config);
        if (retry?.key !== key) retry = {key, id: crypto.randomUUID().replaceAll('-', '')};
        next = await post('suites', {request_id: retry.id, ...config});
      } else {
        next = await request('suites/' + suite.id);
      }
      if (version !== revision) return;
      retry = null;
      suite = next;
      window.history.replaceState(null, '', '#suite=' + suite.id);
      copyConfig(suite.config);
      render(suite);
      for (const unit of suite.rows) {
        if (pause) break;
        if (unit.status !== 'pending') continue;
        replaceRow({...unit, status: 'running'});
        el('suite-state').textContent = caseName(unit.case) + ' · 种子 ' + unit.seed + ' · ' + unit.dispatch.join(' → ');
        status('正在运行 ' + (suite.done + 1) + ' / ' + suite.total + ' 组');
        const result = await post('suites/' + suite.id + '/units', {index: unit.index});
        if (version !== revision) return;
        suite.rows[unit.index] = result;
        suite.done++;
        if (result.gate === 'failed') suite.gate = 'failed';
        for (const run of result.runs) suite.arm_counts[run.status] = (suite.arm_counts[run.status] || 0) + 1;
        replaceRow(result);
        updateProgress(suite);
      }
      const final = await request('suites/' + suite.id);
      if (version !== revision) return;
      suite = final;
      status(final.done < final.total ? '批跑已暂停' : '批跑已完成');
    } catch (err) {
      if (version !== revision) return;
      status('批跑中断 · ' + err.message + '。可重新提交相同请求。', true);
    } finally {
      if (version === revision) {
        running = false;
        pause = false;
        if (suite) render(suite);
        configureQueue();
        controlsState();
        recent(version).catch(err => status(err.message, true));
      }
    }
  }

  function leaveSuite() {
    revision++;
    running = false;
    pause = false;
    controlsState();
  }

  async function verifyFile(event) {
    const file = event.target.files[0];
    if (!file) return;
    event.target.value = '';
    const output = el('archive-result');
    output.hidden = false;
    output.className = '';
    output.textContent = '正在本机重放归档并核对证据…';
    el('verify-archive').disabled = true;
    try {
      if (!file.size || file.size > 16 * 1024 * 1024) throw Error('文件须在 16 MiB 以内。');
      const result = await request('suites/verify', {method: 'POST', headers: {'Content-Type': 'application/zip'}, body: file});
      const gate = result.gate === 'pending' ? '待定' : statuses[result.gate];
      output.className = result.gate === 'pending' ? 'review' : tone(result.gate);
      output.textContent = '归档 ' + result.id.slice(0, 12) + ' · 已重放并核对 ' + result.done + '/' + result.total +
        ' 组 · 门禁' + gate + ' · 未写入运行记录';
    } catch (err) {
      output.className = 'failed';
      output.textContent = '归档复核未完成 · ' + err.message;
    } finally { el('verify-archive').disabled = false; }
  }

  async function openSuite(id) {
    leaveSuite();
    const version = revision;
    suite = null;
    el('suite-diff').checked = false;
    configureQueue();
    status(id ? '正在读取批次…' : '本机交互夹具');
    try {
      if (id) {
        el('suite-setup').disabled = true;
        const snapshot = await request('suites/' + id);
        if (version !== revision) return;
        suite = snapshot;
        copyConfig(suite.config);
        render(suite);
        status('已打开批次 ' + id.slice(0, 12));
      }
      await recent(version);
    } catch (err) {
      if (version === revision) { controlsState(); status(err.message, true); }
    }
  }

  function initSuites() {
    for (const script of [...catalog.tasks, ...catalog.variants].filter(s => s.interaction)) {
      const label = make('label'), input = make('input');
      input.type = 'checkbox';
      input.value = script.id;
      input.checked = true;
      label.append(input, make('code', script.id === 'task-04-withdraw' ? '04 衍生' : script.interaction.case_id), script.title);
      el('suite-cases').append(label);
    }
    for (const id of ['suite-a', 'suite-b']) {
      if (id === 'suite-b') el(id).add(new Option('不设对照', ''));
      for (const [key, label] of Object.entries(catalog.interaction_assistants)) {
        const option = new Option(key, key);
        option.title = label;
        el(id).add(option);
      }
    }
    el('suite-style').value = catalog.users.default_style;
    el('verify-archive').onclick = () => el('archive-file').click();
    el('archive-file').onchange = verifyFile;
    el('suite-all').oninput = () => checkboxes().forEach(b => { b.checked = el('suite-all').checked; });
    el('suite-controls').onclick = () => {
      checkboxes().forEach(b => { b.checked = controls.includes(b.value); });
      el('suite-gate').value = 'controls';
      configureQueue();
    };
    el('suite-setup').oninput = configureQueue;
    el('suite-revert').onclick = () => {
      copyConfig(suite.config);
      el('suite-seeds').focus();
    };
    el('suite-run').onclick = () => runQueue(true);
    el('suite-resume').onclick = () => runQueue(false);
    el('suite-pause').onclick = () => {
      pause = true;
      el('suite-pause').disabled = true;
      status('完成当前组后暂停…');
    };
    el('suite-refresh').onclick = () => openSuite(suite?.id);
    for (const id of ['suite-diff', 'queue-case', 'queue-seed']) el(id).onchange = () => filterRows(true);
    el('single-view').onclick = () => {
      if (!el('single').hidden) return;
      location.hash = el('run-id').value ? 'run=' + el('run-id').value : 'single';
      historyRows().catch(err => status(err.message, true));
    };
    el('suite-view').onclick = () => {
      if (!el('suite').hidden) return;
      location.hash = suite ? 'suite=' + suite.id : 'suite';
    };
  }
  return {initSuites, openSuite, leaveSuite};
})();
