/* API 变更回归工作台（原生 JS，无构建）。复用主站的 token 与 /api。 */
(function () {
  'use strict';
  var token = '';
  try { token = localStorage.getItem('token') || ''; } catch (e) {}
  if (!token) { location.href = '/login'; return; }

  var state = { projectId: null, change: null, runId: null, run: null, trace: null, approvals: {} };

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function msg(t) { $('msg').textContent = t || ''; }

  async function api(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token }, opts.headers || {});
    var res = await fetch(path, opts);
    var text = await res.text();
    var data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
    if (!res.ok) {
      var detail = data && data.detail ? data.detail : (data || res.status);
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    }
    return data;
  }

  function badge(status, verdict) {
    if (status === 'passed') return '<span class="wb-badge b-ok">通过</span>';
    var map = { bug: ['b-bug', '疑似缺陷'], case_error: ['b-case', '用例问题'], env: ['b-env', '环境问题'],
                precondition_failed: ['b-pre', '前置失败'], uncertain: ['b-unc', '不确定'] };
    var v = verdict || 'uncertain';
    var m = map[v] || map.uncertain;
    return '<span class="wb-badge ' + m[0] + '">' + esc(m[1]) + '</span>';
  }

  async function loadProjects() {
    var list = await api('/api/projects');
    var sel = $('projectSelect');
    sel.innerHTML = '';
    (list || []).forEach(function (p) {
      var o = document.createElement('option');
      o.value = p.id; o.textContent = p.name + '（' + p.base_url + '）';
      sel.appendChild(o);
    });
    var last = null;
    try { last = localStorage.getItem('lastProject'); } catch (e) {}
    if (last && (list || []).some(function (p) { return String(p.id) === String(last); })) sel.value = last;
    state.projectId = sel.value;
    sel.onchange = function () { state.projectId = sel.value; try { localStorage.setItem('lastProject', sel.value); } catch (e) {} };
  }

  function renderChange() {
    var ch = state.change;
    if (!ch) { $('changeInfo').textContent = '尚未读取变更'; $('changeEndpoints').innerHTML = '—'; return; }
    if ($('repo') && ch.repo) $('repo').value = ch.repo;
    if ($('pr') && ch.pr_number != null) $('pr').value = String(ch.pr_number);
    $('changeInfo').innerHTML = '变更 #' + ch.id + ' · ' + esc(ch.repo) + ' #' + esc(ch.pr_number) +
      ' · commit ' + esc((ch.commit_sha || '').slice(0, 10)) + ' · 风险 ' + esc(ch.risk_level) +
      '<br>' + esc(ch.title) + '<br>' + esc(ch.summary);
    var eps = ch.endpoints || [];
    $('changeEndpoints').innerHTML = eps.length ? eps.map(function (e) {
      return '<div>' + esc(e.method) + ' ' + esc(e.path) + ' <span class="wb-small">(' + esc(e.change_type) +
        (e.endpoint_id ? '，已匹配接口 #' + e.endpoint_id : '，未参与执行') + ')</span> ' + esc(e.diff_summary || '') + '</div>';
    }).join('') : '（未解析到接口变更）';
  }

  function renderVariables() {
    var vars = (state.run && state.run.variables) || [];
    if (!vars.length) { $('runVariables').textContent = '变量：无'; return; }
    $('runVariables').innerHTML = '<div class="wb-small">变量：</div>' + vars.map(function (v) {
      return '<div>' + esc(v.name) + ' = <code>' + esc(v.value) + '</code> <span class="wb-small">' +
        esc(v.type || '') + (v.status ? ' · ' + esc(v.status) : '') +
        (v.json_path ? ' · jsonpath ' + esc(v.json_path) : '') + '</span></div>';
    }).join('');
  }

  function renderTrace(tr) {
    var calls = (tr && tr.tool_calls) || [];
    var approvals = (tr && tr.approvals) || [];
    var html = '<div class="wb-small">工具调用 ' + calls.length + ' 次 · 审批 ' + approvals.length + ' 条</div>';
    if (!calls.length) html += '<div class="wb-small">暂无工具调用</div>';
    html += calls.map(function (t) {
      var obj = { args: t.args, result_summary: t.result_summary, error_type: t.error_type, approval_id: t.approval_id };
      return '<div class="wb-item"><b>' + esc(t.tool_name) + '</b> <span class="wb-small">' +
        esc(t.level || '') + ' · ' + (t.ok ? '成功' : '失败') + ' · ' + esc(t.duration_ms) + 'ms' +
        (t.approval_id ? ' · 审批 #' + esc(t.approval_id) : '') + '</span>' +
        '<pre>' + esc(JSON.stringify(obj, null, 2)) + '</pre></div>';
    }).join('');
    html += approvals.map(function (a) {
      return '<div class="wb-item"><b>审批 #' + esc(a.id) + '</b> <span class="wb-small">' +
        esc(a.action) + ' · ' + esc(a.status) + ' · 目标 ' + esc(a.target) +
        (a.approved_at ? ' · ' + esc(a.approved_at) : '') + '</span></div>';
    }).join('');
    $('runTrace').innerHTML = html;
  }

  async function loadTrace() {
    if (!state.runId) { $('runTrace').textContent = '—'; return; }
    try {
      state.trace = await api('/api/runs/' + state.runId + '/trace');
      renderTrace(state.trace);
    } catch (e) { $('runTrace').textContent = '加载 trace 失败：' + e.message; }
  }

  async function createChange() {
    if (!state.projectId) return;
    msg('读取 PR 变更中…');
    try {
      state.change = await api('/api/projects/' + state.projectId + '/changes', {
        method: 'POST',
        body: JSON.stringify({ repo: $('repo').value.trim(), pr_number: parseInt($('pr').value, 10) || 42 }),
      });
      renderChange();
      msg('已读取变更，可创建回归 run');
    } catch (e) { msg('读取失败：' + e.message); }
  }

  async function startRun(mode) {
    if (!state.change) { msg('先读取变更'); return; }
    msg('创建 run…');
    try {
      var r = await api('/api/changes/' + state.change.id + '/runs', {
        method: 'POST', body: JSON.stringify({ agent_mode: mode }),
      });
      state.runId = r.run_id;
      $('runIdInput').value = String(r.run_id);
      $('runStatus').textContent = 'run #' + r.run_id + ' 运行中…';
      pollRun();
    } catch (e) { msg('创建 run 失败：' + e.message); }
  }

  async function pollRun() {
    var tries = 0;
    while (tries++ < 90) {
      var run;
      try { run = await api('/api/runs/' + state.runId); } catch (e) { $('runStatus').textContent = '查询失败：' + e.message; return; }
      state.run = run;
      $('runStatus').textContent = 'run #' + run.id + ' 状态：' + run.status +
        (run.agent_mode === 'agent' ? '（Agent' + (run.degraded ? '，已降级' : '') + '）' : '') +
        ' 通过 ' + run.passed + ' / 失败 ' + run.failed +
        (run.status === 'done' && !run.total ? ' · 未执行用例，需复核' : '');
      if (['done', 'failed', 'awaiting_confirm', 'interrupted'].indexOf(run.status) >= 0) break;
      await new Promise(function (r) { setTimeout(r, 1000); });
    }
    $('runSummary').textContent = state.run && state.run.summary ? ('Agent 总结：' + state.run.summary) : '';
    await loadTrace();
    if (state.trace && state.trace.tool_calls && state.trace.tool_calls.length) {
      $('runSummary').textContent += ' | 工具调用 ' + state.trace.tool_calls.length + ' 次';
    }
    renderVariables();
    renderItems();
    loadIssues();
  }

  function renderItems() {
    var run = state.run;
    if (!run || !run.items) { $('items').innerHTML = '—'; return; }
    if (!run.items.length) {
      $('items').innerHTML = '<div class="wb-small">本次 run 没有 run_item（Agent 模式可能只调用了工具）。<br>变量：' +
        esc(JSON.stringify(run.variables || [])) + '</div>';
      return;
    }
    $('items').innerHTML = run.items.map(function (it) {
      var ev = (it.verdict_evidence && it.verdict_evidence.length)
        ? '<pre>' + esc(JSON.stringify(it.verdict_evidence)) + '</pre>' : '';
      var rules = (it.rule_hits && it.rule_hits.length)
        ? '<div class="wb-small">规则命中：' + it.rule_hits.map(function (r) { return esc(r.rule); }).join(', ') + '</div>' : '';
      var actions = '';
      if (it.status !== 'passed') {
        actions = '<div class="wb-actions">' +
          '<button class="btn-ghost" onclick="markVerdict(' + it.id + ",'case_error'" + ')">标记测试数据问题</button>' +
          '<button class="btn-ghost" onclick="markVerdict(' + it.id + ",'env'" + ')">标记环境问题</button>' +
          '<button class="btn-ghost" onclick="markVerdict(' + it.id + ",'bug'" + ')">标记为缺陷</button>';
        if ((it.manual_verdict || it.verdict) === 'bug') {
          actions += '<button class="btn" onclick="requestApproval(' + it.id + ')">申请提交 Issue</button>';
        }
        actions += '</div>';
      }
      return '<div class="wb-item">' + badge(it.status, it.verdict) +
        '<b>' + esc(it.case_name) + '</b> <span class="wb-small">' + esc(it.method) + ' ' + esc(it.path) +
        ' · HTTP ' + esc(it.resp_status) + ' · ' + esc(it.elapsed_ms) + 'ms' +
        (it.needs_review ? ' · 需复核' : '') + '</span>' +
        '<div class="wb-small">归因：' + esc(it.verdict_reason || '') +
        (it.manual_verdict ? '（人工改判：' + esc(it.manual_verdict) + '）' : '') + '</div>' +
        rules + ev +
        '<div class="wb-small">请求：' + esc(JSON.stringify(it.request)) + '</div>' +
        (it.resp_body ? '<div class="wb-small">响应：<pre>' + esc(it.resp_body) + '</pre></div>' : '') +
        '<div class="wb-small">断言：' + esc(JSON.stringify(it.assert_detail)) + '</div>' +
        actions + '</div>';
    }).join('');
  }

  async function markVerdict(iid, verdict) {
    try {
      await api('/api/run-items/' + iid + '/verdict', {
        method: 'PATCH', body: JSON.stringify({ verdict: verdict, note: '工作台人工改判' }),
      });
      msg('已保存人工改判：' + verdict);
      pollRun();
    } catch (e) { msg('改判失败：' + e.message); }
  }

  async function requestApproval(iid) {
    try {
      var r = await api('/api/runs/' + (state.run.result_run_id || state.runId) + '/items/' + iid + '/approval', { method: 'POST' });
      state.approvals[iid] = r.approval_id;
      msg('已发起审批 #' + r.approval_id + '，目标：' + r.target + '。确认后点击“批准并提交”。');
      renderApprovalPrompt(iid, r);
    } catch (e) { msg('发起审批失败：' + e.message); }
  }

  function renderApprovalPrompt(iid, r) {
    var box = document.querySelector('.wb-item[data-iid="' + iid + '"]');
    var html = '<div class="wb-card"><h3>准备创建 GitHub Issue（不会自动创建）</h3>' +
      '<div class="wb-small">目标：' + esc(r.target) + '</div>' +
      '<pre>' + esc(JSON.stringify(r.preview, null, 2)) + '</pre>' +
      '<div class="wb-actions">' +
      '<button class="btn" onclick="approveAndSubmit(' + iid + ',' + r.approval_id + ')">批准并提交</button>' +
      '<button class="btn-ghost" onclick="rejectApproval(' + r.approval_id + ')">驳回</button>' +
      '</div></div>';
    var el = document.createElement('div');
    el.innerHTML = html;
    $('items').appendChild(el);
  }

  async function approveAndSubmit(iid, aid) {
    try {
      await api('/api/approvals/' + aid + '/approve', { method: 'POST' });
      var r = await api('/api/runs/' + (state.run.result_run_id || state.runId) + '/items/' + iid + '/create-issue', {
        method: 'POST', body: JSON.stringify({ approval_id: aid }),
      });
      msg('已提交：' + (r.issue_url || '(无 URL)') + (r.idempotent ? '（幂等命中，未重复创建）' : ''));
      pollRun();
    } catch (e) { msg('提交失败：' + e.message); }
  }

  async function rejectApproval(aid) {
    try { await api('/api/approvals/' + aid + '/reject', { method: 'POST' }); msg('已驳回'); }
    catch (e) { msg('驳回失败：' + e.message); }
  }

  async function loadExistingRun(rid) {
    rid = parseInt(rid, 10);
    if (!rid) { msg('请输入 run ID'); return; }
    msg('加载已有 run #' + rid + '…');
    try {
      var run = await api('/api/runs/' + rid);
      state.runId = run.id;
      state.run = run;
      if (run.change_id) {
        try { state.change = await api('/api/changes/' + run.change_id); }
        catch (e) { state.change = null; }
      } else {
        state.change = null;
      }
      renderChange();
      if (run.project_id) {
        state.projectId = String(run.project_id);
        var sel = $('projectSelect');
        if (sel && Array.prototype.some.call(sel.options, function (o) { return o.value === state.projectId; })) {
          sel.value = state.projectId;
        }
        try { localStorage.setItem('lastProject', state.projectId); } catch (e) {}
      }
      $('runIdInput').value = String(run.id);
      $('runStatus').textContent = 'run #' + run.id + ' 状态：' + run.status +
        (run.agent_mode === 'agent' ? '（Agent' + (run.degraded ? '，已降级' : '') + '）' : '') +
        ' 通过 ' + run.passed + ' / 失败 ' + run.failed +
        (run.status === 'done' && !run.total ? ' · 未执行用例，需复核' : '');
      $('runSummary').textContent = run.summary ? ('Agent 总结：' + run.summary) : '';
      await loadTrace();
      renderVariables();
      renderItems();
      await loadIssues();
      msg('已加载已有 run #' + run.id);
    } catch (e) { msg('加载 run 失败：' + e.message); }
  }

  async function loadIssues() {
    if (!state.projectId) return;
    try {
      var issues = await api('/api/projects/' + state.projectId + '/issues');
      $('issues').innerHTML = (issues || []).slice(0, 8).map(function (i) {
        return '<div>' + esc(i.title || i.id) + ' <span class="wb-small">' + esc(i.status || '') + '</span></div>';
      }).join('') || '（暂无）';
    } catch (e) {}
  }

  window.markVerdict = markVerdict;
  window.requestApproval = requestApproval;
  window.approveAndSubmit = approveAndSubmit;
  window.rejectApproval = rejectApproval;

  document.addEventListener('DOMContentLoaded', async function () {
    try { await loadProjects(); } catch (e) { msg('加载项目失败：' + e.message); }
    $('btnChange').onclick = createChange;
    $('btnRunPipeline').onclick = function () { startRun('pipeline'); };
    $('btnRunAgent').onclick = function () { startRun('agent'); };
    $('btnLoadRun').onclick = function () {
      var rid = parseInt($('runIdInput').value, 10);
      if (!rid) { msg('请输入 run ID'); return; }
      loadExistingRun(rid);
    };
    var initialRun = parseInt(new URLSearchParams(location.search).get('run') || '', 10);
    if (initialRun) { await loadExistingRun(initialRun); }
    else { loadIssues(); }
  });
})();
