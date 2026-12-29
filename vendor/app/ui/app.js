/* juejin-claimer 管理界面脚本（无外部依赖，兼容飞牛统一网关子路径） */
(function () {
  'use strict';

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  const TABS = ['today', 'history', 'logs', 'notify', 'settings'];
  const TAB_TITLES = { today: '今日', history: '历史', logs: '日志', notify: '通知', settings: '设置' };
  const TAB_SUBS = { today: '', history: '', logs: '纯日志与每一步截图轨迹', notify: 'Webhook 渠道、事件开关、测试与最近记录', settings: '定时、登录态、日志与 Agent API' };

  const RUN_STATUS = {
    success: { text: '成功', cls: 'is-ok' },
    failed: { text: '失败', cls: 'is-bad' },
    partial: { text: '部分完成', cls: 'is-warn' },
    login_lost: { text: '登录丢失', cls: 'is-warn' },
    unreachable: { text: '无法访问', cls: 'is-bad' },
    dry_run: { text: '试运行', cls: 'is-muted' },
    running: { text: '运行中', cls: 'is-info' },
    queued: { text: '排队中', cls: 'is-info' },
    idle: { text: '空闲', cls: 'is-muted' }
  };
  const LOGIN_STATUS = {
    logged_in: { text: '已登录', cls: 'is-ok' },
    not_logged_in: { text: '未登录', cls: 'is-bad' },
    security_check: { text: '需要安全验证', cls: 'is-warn' },
    unreachable: { text: '无法访问', cls: 'is-bad' },
    unknown: { text: '尚未检测', cls: 'is-muted' }
  };
  const TRIGGER_TEXT = { scheduled: '定时', manual: '手动', retry: '失败重试' };

  const ICON = {
    play: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13l11-6.5z"/></svg>',
    refresh: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 11a8 8 0 0 0-14.9-3M4 4v4h4"/><path d="M4 13a8 8 0 0 0 14.9 3M20 20v-4h-4"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.7 2.7L16 9.6"/></svg>',
    alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l9 15.5H3z"/><path d="M12 9.5v4.5"/><circle cx="12" cy="16.6" r=".6" fill="currentColor"/></svg>',
    info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5.5"/><circle cx="12" cy="8" r=".7" fill="currentColor"/></svg>',
    clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 1.8"/></svg>',
    empty: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="5" width="16" height="15" rx="3"/><path d="M8 10h8M8 14h5"/></svg>',
    external: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 4h6v6"/><path d="M20 4l-9 9"/><path d="M18 13.5V19a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5.5"/></svg>'
  };

  const state = {
    tab: 'today',
    overview: null,
    overviewLoading: false,
    runnerBusy: false,
    loginBusy: false,
    loginProbedOnce: false,
    history: [],
    historyLoaded: false,
    historyLoading: false,
    historyFilter: { q: '', status: 'all' },
    logsLoaded: false,
    logsMode: 'raw',
    logs: null,
    logsArchive: null,
    logsArchiveText: '',
    logsSelected: 'current',
    logsPaused: false,
    logsFilter: '',
    logsMobileDetail: false,
    journalRuns: [],
    journalSelected: null,
    journalRun: null,
    journalLoading: false,
    journalFilter: { status: 'all', q: '' },
    settings: null,
    settingsLoaded: false,
    settingsCat: 'schedule',
    settingsMobileDetail: false,
    settingsSaving: false,
    notifyLoaded: false,
    notifyLoading: false,
    notifySaving: false,
    notifications: [],
    agentKeys: null,
    agentKeysLoaded: false,
    agentKeyPlain: '',
    agentKeyBase: '',
    agentKeyBusy: false,
    importStatus: '',
    importStatusCls: '',
    importBusy: false,
    shotViewer: null,
    toastTimer: null,
    timers: []
  };

  // ---------------------------------------------------------------------
  // 基础工具
  // ---------------------------------------------------------------------
  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function fmtBytes(n) {
    n = Number(n || 0);
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1024 / 1024).toFixed(2) + ' MB';
  }

  function fmtInt(n) {
    if (n === null || n === undefined || n === '') return '—';
    const x = Number(n);
    return Number.isFinite(x) ? x.toLocaleString('zh-CN') : String(n);
  }

  function statusBadge(status, map) {
    const info = (map || RUN_STATUS)[status] || { text: status || '未知', cls: 'is-muted' };
    return '<span class="badge ' + info.cls + '">' + esc(info.text) + '</span>';
  }

  function triggerText(t) { return TRIGGER_TEXT[t] || t || '手动'; }

  function parseLocalTime(str) {
    if (!str) return 0;
    const m = String(str).match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?/);
    if (!m) return 0;
    return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]), Number(m[6] || 0)).getTime();
  }

  function isWide() { return window.matchMedia('(min-width: 900px)').matches; }

  function isEmbedded() {
    try { return window.parent !== window; } catch (e) { return true; }
  }

  // 独立页面：在新标签页打开当前飞牛统一网关地址（如 https://<NAS>/app/juejin-claimer/#/notify），
  // 飞牛网关会校验同一浏览器的飞牛登录态，所以不需要端口、也不需要应用访问令牌。
  function openStandalone() {
    let base;
    try {
      base = new URL('', document.baseURI);
    } catch (e) {
      base = new URL(location.origin + '/');
    }
    const url = base.origin + base.pathname + (location.hash || ('#/' + state.tab));
    const a = document.createElement('a');
    a.href = url;
    a.target = '_blank';
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function fmtDateTime(str) {
    if (!str) return '—';
    const d = new Date(String(str));
    if (isNaN(d.getTime())) return String(str);
    const pad = (n) => String(n).padStart(2, '0');
    return (d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }

  function formatRemaining(sec) {
    sec = Math.max(0, Number(sec || 0));
    if (sec < 60) return sec + ' 秒';
    const m = Math.floor(sec / 60);
    if (m < 60) return m + ' 分钟';
    const h = Math.floor(m / 60);
    return h + ' 小时 ' + (m % 60) + ' 分';
  }

  function copyText(text, btn) {
    const done = () => {
      toast('已复制到剪贴板', 'ok');
      if (btn) {
        const old = btn.textContent;
        btn.textContent = '已复制';
        setTimeout(() => { if (btn) btn.textContent = old; }, 1600);
      }
    };
    const fallback = () => {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.className = 'visually-hidden';
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand('copy'); done(); }
      catch (e) { toast('复制失败，请手动选择 Key 文本复制', 'bad'); }
      ta.remove();
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(fallback);
    } else {
      fallback();
    }
  }

  async function api(path, opts) {
    opts = opts || {};
    const init = { method: opts.method || 'GET', cache: 'no-store', headers: {} };
    if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    const res = await fetch(path, init);
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) {
      const msg = (data && (data.error || data.message)) || ('请求失败（HTTP ' + res.status + '）');
      const err = new Error(msg);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data || {};
  }

  async function apiText(path) {
    const res = await fetch(path, { cache: 'no-store' });
    if (!res.ok) throw new Error('请求失败（HTTP ' + res.status + '）');
    return res.text();
  }

  function toast(message, kind) {
    const box = $('#toast');
    if (!box) return;
    kind = kind || 'info';
    const icon = kind === 'ok' ? ICON.check : (kind === 'bad' ? ICON.alert : ICON.info);
    box.className = 'toast is-' + kind;
    box.innerHTML = icon + '<span>' + esc(message) + '</span>';
    box.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => { box.hidden = true; }, 4500);
  }

  function clearTimers() {
    state.timers.forEach((id) => { clearInterval(id); clearTimeout(id); });
    state.timers = [];
  }

  function addInterval(fn, ms) {
    const id = setInterval(fn, ms);
    state.timers.push(id);
    return id;
  }

  function updateNav() {
    $$('[data-tab]').forEach((btn) => {
      if (btn.getAttribute('data-tab') === state.tab) btn.setAttribute('aria-current', 'page');
      else btn.removeAttribute('aria-current');
    });
    $('#page-title').textContent = TAB_TITLES[state.tab] || '';
    const screen = $('#main-screen');
    if (screen) screen.classList.toggle('screen--wide', state.tab === 'logs');
  }

  function setPageSub(text) {
    const node = $('#page-sub');
    if (node) node.textContent = text == null ? (TAB_SUBS[state.tab] || '') : text;
  }

  function renderToolbar() {
    const ov = state.overview;
    const runner = ov ? ov.runner : '';
    const busy = runner === 'running' || runner === 'queued' || state.runnerBusy;
    $('#toolbar-actions').innerHTML =
      '<button class="btn btn--tinted btn--compact" type="button" id="toolbar-standalone" title="在新标签页独立打开本页面（走飞牛统一网关，飞牛登录态自动复用）" aria-label="独立页面打开">' +
        ICON.external + '<span class="btn-label">独立页面打开</span>' +
      '</button>' +
      '<button class="btn btn--tinted btn--compact" type="button" id="toolbar-probe" title="检测飞牛 Chrome 中的掘金登录态" aria-label="检测登录态"' + (state.loginBusy ? ' disabled' : '') + '>' +
        (state.loginBusy ? '<span class="spinner" aria-hidden="true"></span>' : ICON.check) + '<span class="btn-label">检测登录态</span>' +
      '</button>' +
      '<button class="btn btn--prominent btn--compact" type="button" id="toolbar-run"' + (busy ? ' disabled' : '') + '>' +
        (busy ? '<span class="spinner" aria-hidden="true"></span>' : ICON.play) +
        '<span class="btn-label">' + (busy ? (runner === 'queued' ? '排队中' : '运行中') : '立即执行') + '</span>' +
      '</button>';
    const standaloneBtn = $('#toolbar-standalone');
    if (standaloneBtn) standaloneBtn.addEventListener('click', openStandalone);
    const probeBtn = $('#toolbar-probe');
    if (probeBtn) probeBtn.addEventListener('click', () => checkLogin(false));
    const runBtn = $('#toolbar-run');
    if (runBtn) runBtn.addEventListener('click', () => runNow(false));
  }

  function render() {
    updateNav();
    renderToolbar();
    if (state.tab === 'today') renderToday();
    else if (state.tab === 'history') renderHistory();
    else if (state.tab === 'logs') renderLogs();
    else if (state.tab === 'notify') renderNotify();
    else if (state.tab === 'settings') renderSettings();
  }

  // ---------------------------------------------------------------------
  // 概览 / 今日
  // ---------------------------------------------------------------------
  async function loadOverview(silent) {
    if (state.overviewLoading) return;
    state.overviewLoading = true;
    try {
      const data = await api('api/overview');
      state.overview = data;
      const foot = $('#sidebar-foot');
      if (foot) {
        foot.innerHTML = '<strong>掘金签到抽奖 v' + esc(data.version) + '</strong>CDP 网关：' + esc(data.cdp_base || '—') +
          '<div class="mode-note">' + ICON.check + '<span>' + (isEmbedded() ? '飞牛 Web 弹窗 · 统一网关' : '独立页面 · 飞牛统一网关') + '</span></div>' +
          '<div class="sidebar-disclaimer">非官方工具，仅供个人学习研究。自动签到/抽奖存在账号风险，请自行评估并优先手动操作。</div>';
      }
      const brand = $('#brand-version');
      if (brand) brand.textContent = 'v' + data.version + ' · 签到 + 免费抽奖';
      if (state.tab === 'today') renderToday();
      if (state.tab === 'notify' && state.notifyLoaded) renderNotify();
      if (state.tab === 'settings' && state.settingsLoaded) renderSettings();
      if (!state.loginProbedOnce && !state.loginBusy) {
        const login = data.login || {};
        const age = login.ts ? (Date.now() / 1000 - Number(login.ts)) : Infinity;
        if (!login.time || age > 600) {
          state.loginProbedOnce = true;
          checkLogin(true);
        }
      }
    } catch (err) {
      if (!silent) toast(err.message || '加载概览失败', 'bad');
    } finally {
      state.overviewLoading = false;
    }
  }

  function loginInfo(login) {
    const st = (login && login.state) || 'unknown';
    return LOGIN_STATUS[st] || { text: st, cls: 'is-muted' };
  }

  function todayHeadline(ov) {
    const today = ov.today;
    const runner = ov.runner;
    if (runner === 'running') return { title: '正在签到并抽奖…', sub: '守护进程正在执行真实页面操作，每一步都会记录截图，请稍候。', cls: 'is-info' };
    if (runner === 'queued') return { title: '已排队，马上开始', sub: '任务将在当前步骤结束后立即执行。', cls: 'is-info' };
    if (!today) {
      const next = ov.schedule && ov.schedule.next_run;
      return { title: '今天还没运行', sub: next ? ('下次自动运行：' + next.text + '（计划 ' + next.base + ' + 随机延迟）') : '尚未设置有效的定时运行时间，可在「设置 → 定时任务」配置。', cls: 'is-muted' };
    }
    const status = today.status;
    if (status === 'success') {
      if (today.lottery_done) return { title: '今日已抽中：' + (today.prize || '奖品'), sub: today.message || '签到与免费抽奖均已完成。', cls: 'is-ok' };
      if (today.already_drawn) return { title: '今日已完成（免费次数已用完）', sub: today.message || '今日无需再次抽奖。', cls: 'is-muted' };
      return { title: '今日任务成功', sub: today.message || '', cls: 'is-ok' };
    }
    if (status === 'failed' || status === 'partial') return { title: '今日任务' + (status === 'partial' ? '部分完成' : '失败'), sub: today.message || '可在下方查看原因或打开日志轨迹。', cls: 'is-bad' };
    if (status === 'login_lost') return { title: '需要重新登录掘金', sub: today.message || '登录态失效或被安全验证拦截。', cls: 'is-warn' };
    if (status === 'unreachable') return { title: '无法连接飞牛 Chrome 浏览器', sub: today.message || '请确认浏览器与 CDP 网关正在运行。', cls: 'is-bad' };
    if (status === 'dry_run') return { title: '试运行结果', sub: today.message || '未点击签到或抽奖。', cls: 'is-info' };
    return { title: '今日状态未知', sub: today.message || '', cls: 'is-muted' };
  }

  function renderToday() {
    const view = $('#view');
    if (!view) return;
    const ov = state.overview;
    if (!ov) {
      view.innerHTML = '<div class="card"><span class="skeleton skeleton--line"></span><span class="skeleton skeleton--line short"></span><span class="skeleton skeleton--line"></span></div>' +
        (state.overviewLoading ? '' : '<div class="empty">' + ICON.empty + '<div class="empty-title">暂时无法读取状态</div><p class="t-footnote t-secondary">请确认守护进程正在运行。</p></div>');
      return;
    }
    const today = ov.today || null;
    const runner = ov.runner || 'idle';
    const busy = runner === 'running' || runner === 'queued' || state.runnerBusy;
    const head = todayHeadline(ov);
    const login = ov.login || {};
    const li = loginInfo(login);
    const sched = ov.schedule || {};
    const next = sched.next_run;
    const retry = sched.retry;
    const notif = ov.last_notification || null;

    let signedText = '—', signedCls = 'is-muted';
    let lotText = '—', lotCls = 'is-muted';
    let prizeText = '—';
    let oreText = '—';
    if (today) {
      if (today.signed_today === true) { signedText = today.signed_now ? '本次已签' : '已签到'; signedCls = 'is-ok'; }
      else if (today.signed_today === false) { signedText = '未签到'; signedCls = 'is-bad'; }
      else { signedText = '未确认'; signedCls = 'is-warn'; }
      if (today.lottery_done) { lotText = '已抽中'; lotCls = 'is-ok'; prizeText = today.prize || '—'; }
      else if (today.already_drawn) { lotText = '次数已用完'; lotCls = 'is-muted'; prizeText = '—'; }
      else { lotText = today.dry_run ? '试运行' : '未完成'; lotCls = today.dry_run ? 'is-info' : 'is-bad'; prizeText = '—'; }
      if (today.ore_after != null) {
        let delta = '';
        if (today.ore_before != null && Number(today.ore_after) !== Number(today.ore_before)) {
          const d = Number(today.ore_after) - Number(today.ore_before);
          delta = '（' + (d > 0 ? '+' : '') + d + '）';
        }
        oreText = fmtInt(today.ore_after) + delta;
      } else if (today.ore_before != null) {
        oreText = fmtInt(today.ore_before);
      }
    }

    let loginDetail = '';
    if (state.loginBusy) {
      loginDetail = '<p class="account-detail">正在通过飞牛 Chrome 浏览器探测掘金登录态…</p>';
    } else if (login.state === 'logged_in') {
      loginDetail = '<p class="account-detail">' + esc(login.detail || '已登录') + (login.time ? ' · 最近检测 ' + esc(login.time) : '') + '</p>';
    } else if (login.state === 'not_logged_in' || login.state === 'security_check') {
      loginDetail = '<p class="account-detail">' + esc(login.detail || '') + (login.time ? ' · 最近检测 ' + esc(login.time) : '') + '</p>' +
        '<ul class="login-hint">' +
          '<li>在飞牛桌面打开「Chrome 浏览器」访问 <span class="code-inline">https://juejin.cn</span> 并登录（若出现验证码/滑块请手动完成）。</li>' +
          '<li>或者在本机用导出脚本导出掘金 Cookie，再在「设置 → 登录态导入」选择文件导入。</li>' +
        '</ul>';
    } else if (login.state === 'unreachable') {
      loginDetail = '<p class="account-error">' + ICON.alert + '<span>' + esc(login.detail || '无法连接 Chrome 浏览器 CDP 网关') + '</span></p>';
    } else {
      loginDetail = '<p class="account-detail">' + esc(login.detail || '尚未检测登录态，点击「重新检测」或等待自动探测。') + (login.time ? ' · ' + esc(login.time) : '') + '</p>';
    }

    const openJournalHtml = today && today.journal_id
      ? '<button class="btn btn--tinted btn--compact" type="button" id="btn-open-journal">查看本次运行轨迹</button>'
      : '';

    view.innerHTML =
      '<section class="card today-hero" aria-labelledby="hero-title">' +
        '<div class="today-hero-top">' +
          '<div>' +
            '<p class="today-hero-kicker">今日任务 · ' + esc(ov.today_date || '') + '</p>' +
            '<h2 class="today-hero-title" id="hero-title">' + esc(head.title) + '</h2>' +
          '</div>' +
          statusBadge(runner === 'idle' ? 'idle' : runner, RUN_STATUS) +
        '</div>' +
        (head.sub ? '<p class="today-hero-sub">' + esc(head.sub) + '</p>' : '') +
        '<div class="metric-grid">' +
          '<div class="metric"><span class="metric-label">今日签到</span><span class="metric-value ' + signedCls + '">' + esc(signedText) + '</span></div>' +
          '<div class="metric"><span class="metric-label">免费抽奖</span><span class="metric-value ' + lotCls + '">' + esc(lotText) + '</span></div>' +
          '<div class="metric"><span class="metric-label">奖品</span><span class="metric-value">' + esc(prizeText) + '</span></div>' +
          '<div class="metric"><span class="metric-label">矿石</span><span class="metric-value">' + esc(oreText) + '</span></div>' +
        '</div>' +
        '<div class="today-hero-actions">' +
          '<button class="btn btn--prominent" type="button" id="btn-run"' + (busy ? ' disabled' : '') + '>' + (busy ? '<span class="spinner" aria-hidden="true"></span>' : ICON.play) + (busy ? (runner === 'queued' ? '排队中…' : '运行中…') : '立即签到并抽奖') + '</button>' +
          openJournalHtml +
        '</div>' +
        (retry ? '<div class="notice">' + ICON.alert + '<span>上次未成功，已安排在 ' + esc(retry.text) + ' 自动重试（第 ' + esc(retry.attempt) + ' 次 / 最多 ' + esc(sched.max_retries) + ' 次）。</span></div>' : '') +
      '</section>' +

      '<section class="card account-card" aria-labelledby="login-title">' +
        '<div class="account-row">' +
          '<div class="account-main">' +
            '<p class="account-label t-headline" id="login-title">飞牛 Chrome 浏览器 · 掘金登录态</p>' +
            '<div class="account-status-line">' +
              '<span class="badge ' + li.cls + '">' + esc(li.text) + '</span>' +
              '<span class="t-footnote t-secondary">CDP 网关 ' + esc(ov.cdp_base || '—') + '</span>' +
            '</div>' +
            loginDetail +
          '</div>' +
        '</div>' +
        '<div class="settings-inline-actions">' +
          '<button class="btn btn--tinted btn--compact" type="button" id="btn-login-check"' + (state.loginBusy ? ' disabled' : '') + '>' + (state.loginBusy ? '<span class="spinner" aria-hidden="true"></span>检测中…' : '重新检测登录态') + '</button>' +
          '<button class="btn btn--plain btn--compact" type="button" id="btn-go-import">去导入登录态</button>' +
        '</div>' +
      '</section>' +

      '<section class="card" aria-labelledby="runtime-title">' +
        '<h2 class="t-headline" id="runtime-title">运行信息</h2>' +
        '<div class="list" role="list">' +
          '<div class="form-static" role="listitem"><span class="static-label">下次自动运行<small>计划时间 + 0–' + esc(sched.jitter_min != null ? sched.jitter_min : '—') + ' 分钟随机延迟</small></span><span class="static-value">' + esc(next ? next.text : '未设置') + '</span></div>' +
          '<div class="form-static" role="listitem"><span class="static-label">每日定时时刻<small>可在「设置 → 定时任务」调整</small></span><span class="static-value">' + esc((sched.run_times || []).join(' / ') || '未设置') + '</span></div>' +
          '<div class="form-static" role="listitem"><span class="static-label">Webhook Hub 通知</span><span class="static-value ' + (ov.webhook_configured ? 'is-ok' : 'is-warn') + '">' + (ov.webhook_configured ? '已配置' : '未配置') + '</span></div>' +
          '<div class="form-static" role="listitem"><span class="static-label">最近通知<small>' + esc(notif ? (notif.label + ' · ' + (notif.ok ? '已发送' : (notif.note || '未发送'))) : '暂无通知记录') + '</small></span><span class="static-value">' + esc(notif ? notif.time : '—') + '</span></div>' +
        '</div>' +
      '</section>';

    const runBtn = $('#btn-run');
    if (runBtn) runBtn.addEventListener('click', () => runNow(false));
    const checkBtn = $('#btn-login-check');
    if (checkBtn) checkBtn.addEventListener('click', () => checkLogin(false));
    const goImport = $('#btn-go-import');
    if (goImport) goImport.addEventListener('click', () => { state.settingsCat = 'login'; state.settingsMobileDetail = true; switchTab('settings'); });
    const openJournal = $('#btn-open-journal');
    if (openJournal) openJournal.addEventListener('click', () => openJournalById(today && today.journal_id));
  }

  async function runNow(dryRun) {
    if (state.runnerBusy) return;
    state.runnerBusy = true;
    render();
    try {
      const data = await api('api/actions/run-now', { method: 'POST', body: { dry_run: !!dryRun } });
      toast(data.message || '已加入执行队列，稍候刷新查看结果', 'ok');
    } catch (err) {
      toast(err.message || '无法触发执行', 'bad');
    } finally {
      state.runnerBusy = false;
      render();
      loadOverview(true);
    }
  }

  async function checkLogin(silent) {
    if (state.loginBusy) return;
    state.loginBusy = true;
    render();
    try {
      const data = await api('api/login/check', { method: 'POST', body: {} });
      if (state.overview) state.overview.login = data.login || {};
      const info = loginInfo(data.login || {});
      if (!silent) toast('登录态检测结果：' + info.text + ((data.login && data.login.detail) ? '（' + data.login.detail + '）' : ''), data.login && data.login.state === 'logged_in' ? 'ok' : 'info');
      else if (data.login && data.login.state === 'logged_in' && state.overview && state.overview.login && state.overview.login.detail) {
        // 自动探测保持安静，仅在界面展示
      }
    } catch (err) {
      if (!silent) toast(err.message || '检测登录态失败', 'bad');
    } finally {
      state.loginBusy = false;
      render();
    }
  }

  // ---------------------------------------------------------------------
  // 历史
  // ---------------------------------------------------------------------
  async function loadHistory() {
    if (state.historyLoading) return;
    state.historyLoading = true;
    renderHistory();
    try {
      const data = await api('api/history?limit=200');
      state.history = data.items || [];
      state.historyLoaded = true;
    } catch (err) {
      toast(err.message || '加载历史失败', 'bad');
    } finally {
      state.historyLoading = false;
      renderHistory();
    }
  }

  function filteredHistory() {
    const q = state.historyFilter.q.trim().toLowerCase();
    const st = state.historyFilter.status;
    return state.history.filter((r) => {
      if (st !== 'all' && r.status !== st) return false;
      if (q) {
        const hay = [r.time, r.trigger, r.message, r.prize, r.status, r.login_detail].join(' ').toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      return true;
    });
  }

  function historyRowHtml(r) {
    const info = RUN_STATUS[r.status] || { text: r.status || '未知', cls: 'is-muted' };
    let signText = '签到未确认';
    if (r.signed_now) signText = '本次签到成功';
    else if (r.signed_today === true) signText = '今日已签到';
    else if (r.status === 'dry_run') signText = '试运行未点击';
    else if (r.signed_today === false) signText = '今日未签到';
    let lotText = '';
    if (r.lottery_done) lotText = '免费抽奖：' + (r.prize || '未知奖品');
    else if (r.already_drawn) lotText = '免费次数已用完';
    else if (r.status === 'success') lotText = '抽奖：—';
    else lotText = '抽奖未完成';
    const ore = (r.ore_after != null ? '矿石 ' + fmtInt(r.ore_after) : (r.ore_before != null ? '矿石 ' + fmtInt(r.ore_before) : ''));
    const parts = [triggerText(r.trigger), signText, lotText, ore].filter(Boolean);
    return '<div class="result-row history-row" role="listitem">' +
      '<div class="row-main">' +
        '<div class="row-title">' + esc(r.time || '') + ' ' + statusBadge(r.status, RUN_STATUS) + '</div>' +
        '<div class="history-meta">' + parts.map((p) => '<span>' + esc(p) + '</span>').join('') + '</div>' +
        (r.message ? '<div class="row-sub">' + esc(r.message) + '</div>' : '') +
      '</div>' +
      (r.journal_id ? '<div class="row-end"><button class="btn btn--plain btn--compact" type="button" data-open-journal="' + esc(r.journal_id) + '">查看轨迹</button></div>' : '') +
    '</div>';
  }

  function renderHistory() {
    const view = $('#view');
    if (!view) return;
    setPageSub(state.historyLoaded ? ('共 ' + state.history.length + ' 条运行记录') : (TAB_SUBS.history || ''));
    const items = filteredHistory();
    let body = '';
    if (state.historyLoading && !state.historyLoaded) {
      body = '<div class="card"><span class="skeleton skeleton--line"></span><span class="skeleton skeleton--line short"></span><span class="skeleton skeleton--line"></span></div>';
    } else if (!state.history.length) {
      body = '<div class="empty">' + ICON.empty + '<div class="empty-title">还没有运行记录</div><p class="t-footnote t-secondary">在「今日」点击「立即签到并抽奖」，或等待定时任务运行后，这里会出现每次签到与抽奖结果。</p><button class="btn btn--tinted btn--compact" type="button" id="btn-history-go-today">回到今日</button></div>';
    } else if (!items.length) {
      body = '<div class="empty">' + ICON.empty + '<div class="empty-title">没有匹配的记录</div><p class="t-footnote t-secondary">换个关键词或状态筛选试试。</p></div>';
    } else {
      body = '<div class="list" role="list">' + items.map(historyRowHtml).join('') + '</div>';
    }
    view.innerHTML =
      '<div class="history-filters">' +
        '<input class="field" type="search" id="history-search" placeholder="搜索奖品、消息、日期…" aria-label="搜索运行记录" value="' + esc(state.historyFilter.q) + '">' +
        '<select class="field filter-select" id="history-status" aria-label="按结果筛选">' +
          ['all', 'success', 'failed', 'login_lost', 'unreachable', 'dry_run'].map((s) => '<option value="' + s + '"' + (state.historyFilter.status === s ? ' selected' : '') + '>' + (s === 'all' ? '全部结果' : (RUN_STATUS[s] ? RUN_STATUS[s].text : s)) + '</option>').join('') +
        '</select>' +
        '<button class="btn btn--tinted btn--compact" type="button" id="btn-history-refresh">刷新</button>' +
      '</div>' + body;

    const search = $('#history-search');
    if (search) search.addEventListener('input', (e) => { state.historyFilter.q = e.target.value; renderHistoryListOnly(); });
    const sel = $('#history-status');
    if (sel) sel.addEventListener('change', (e) => { state.historyFilter.status = e.target.value; renderHistoryListOnly(); });
    const refresh = $('#btn-history-refresh');
    if (refresh) refresh.addEventListener('click', () => loadHistory());
    const goToday = $('#btn-history-go-today');
    if (goToday) goToday.addEventListener('click', () => switchTab('today'));
    $$('[data-open-journal]', view).forEach((b) => b.addEventListener('click', () => openJournalById(b.getAttribute('data-open-journal'))));
  }

  function renderHistoryListOnly() {
    // 输入时只刷新列表区域，避免搜索框失焦
    const view = $('#view');
    if (!view) return;
    const filters = $('.history-filters', view);
    if (!filters) return;
    const items = filteredHistory();
    const old = $('.list', view);
    const emptyOld = $('.empty', view);
    if (emptyOld && emptyOld.getAttribute('data-filter-empty') === '1') emptyOld.remove();
    if (old) old.remove();
    const html = items.length
      ? '<div class="list" role="list">' + items.map(historyRowHtml).join('') + '</div>'
      : '<div class="empty" data-filter-empty="1">' + ICON.empty + '<div class="empty-title">没有匹配的记录</div><p class="t-footnote t-secondary">换个关键词或状态筛选试试。</p></div>';
    filters.insertAdjacentHTML('afterend', html);
    $$('[data-open-journal]', view).forEach((b) => b.addEventListener('click', () => openJournalById(b.getAttribute('data-open-journal'))));
  }

  // ---------------------------------------------------------------------
  // 日志（左侧筛选列表 + 右侧日志详情 / 每一步截图日志）
  // ---------------------------------------------------------------------
  async function loadLogsData() {
    try {
      const data = await api('api/logs?lines=300');
      state.logs = data;
      state.logsLoaded = true;
    } catch (err) {
      toast(err.message || '加载日志失败', 'bad');
    }
  }

  async function loadJournalRuns() {
    try {
      const data = await api('api/journal/runs?limit=30');
      state.journalRuns = data.items || [];
    } catch (err) {
      // 保持静默，下一次轮询重试
    }
  }

  async function loadLogsArchive(name) {
    state.logsSelected = name;
    state.logsArchive = name;
    state.logsArchiveText = '';
    state.logsMobileDetail = true;
    renderLogs();
    try {
      const text = await apiText('api/logs/archive?inline=1&name=' + encodeURIComponent(name));
      state.logsArchiveText = text;
    } catch (err) {
      toast(err.message || '读取归档失败', 'bad');
      state.logsArchive = null;
      state.logsSelected = 'current';
    }
    renderLogs();
  }

  async function openJournalById(runId) {
    if (!runId) return;
    state.logsMode = 'journal';
    state.journalSelected = runId;
    state.logsMobileDetail = true;
    state.tab = 'logs';
    clearTimers();
    updateNav();
    renderToolbar();
    setPageSub(TAB_SUBS.logs);
    await loadLogsData();
    await loadJournalRuns();
    await loadJournalRun(runId, true);
    renderLogs();
    startLogsPolling();
  }

  async function loadJournalRun(runId, silent) {
    if (!runId) return;
    state.journalLoading = true;
    if (!silent) renderLogs();
    try {
      const data = await api('api/journal/run?id=' + encodeURIComponent(runId));
      if (state.journalSelected === runId) state.journalRun = data.run || null;
    } catch (err) {
      if (!silent) toast(err.message || '加载轨迹失败', 'bad');
      if (state.journalSelected === runId) state.journalRun = null;
    } finally {
      state.journalLoading = false;
      if (state.tab === 'logs' && state.logsMode === 'journal') renderJournalDetailOnly();
    }
  }

  function archiveLabel(name) {
    const m = String(name).match(/^claimer-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})/);
    if (!m) return name;
    return m[1] + '-' + m[2] + '-' + m[3] + ' ' + m[4] + ':' + m[5] + ':' + m[6];
  }

  function rawFileListHtml() {
    const data = state.logs || {};
    const archives = data.archives || [];
    const q = state.logsFilter.trim().toLowerCase();
    const currentVisible = !q || 'claimer.log 当前日志'.toLowerCase().indexOf(q) >= 0;
    let html = '<div class="logs-list-scroll" role="list">';
    html += '<div class="logs-list-section">当前日志</div>';
    html += '<button type="button" class="logs-list-item log-file-item' + (state.logsSelected === 'current' ? ' is-active' : '') + '" data-log-file="current"' + (currentVisible ? '' : ' hidden') + '>' +
      '<div class="logs-item-top"><span class="logs-item-title">claimer.log</span><span class="log-list-live"><span class="log-live-dot"></span>实时</span></div>' +
      '<span class="logs-item-sub">' + fmtBytes(data.size || 0) + (data.mtime ? ' · 更新于 ' + esc(data.mtime) : '') + '</span></button>';
    html += '<div class="logs-list-section">归档日志（' + archives.length + '）</div>';
    if (!archives.length) {
      html += '<div class="logs-list-empty">暂无归档，达到切割时间或 2 MB 后会自动生成。</div>';
    } else {
      archives.forEach((a) => {
        const hay = (a.name + ' ' + archiveLabel(a.name)).toLowerCase();
        const visible = !q || hay.indexOf(q) >= 0;
        html += '<button type="button" class="logs-list-item log-file-item' + (state.logsSelected === a.name ? ' is-active' : '') + '" data-log-file="' + esc(a.name) + '"' + (visible ? '' : ' hidden') + '>' +
          '<div class="logs-item-top"><span class="logs-item-title">' + esc(archiveLabel(a.name)) + '</span></div>' +
          '<span class="logs-item-sub">' + esc(a.name) + ' · ' + fmtBytes(a.size) + '</span></button>';
      });
    }
    html += '</div>';
    return html;
  }

  function journalRunsListHtml() {
    const st = state.journalFilter.status;
    const q = state.journalFilter.q.trim().toLowerCase();
    const items = state.journalRuns.filter((r) => {
      if (st !== 'all' && r.status !== st) return false;
      if (q) {
        const hay = [r.started_at, r.summary, r.status, r.trigger].join(' ').toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      return true;
    });
    if (!items.length) {
      return '<div class="logs-list-empty">' + (state.journalRuns.length ? '没有匹配的轨迹' : '暂无运行轨迹，任务运行后会在这里保存每一步截图。') + '</div>';
    }
    return items.map((r) => {
      const info = RUN_STATUS[r.status] || { text: r.status || '未知', cls: 'is-muted' };
      return '<button type="button" class="logs-list-item journal-run' + (state.journalSelected === r.run_id ? ' is-active' : '') + '" data-journal-run="' + esc(r.run_id) + '">' +
        '<div class="logs-item-top"><span class="logs-item-title">' + esc(r.started_at || r.run_id) + '</span><span class="badge ' + info.cls + '">' + esc(info.text) + '</span></div>' +
        '<span class="logs-item-sub">' + esc(triggerText(r.trigger)) + ' · ' + esc(r.step_count || 0) + ' 步 · ' + esc(r.shot_count || 0) + ' 张截图' + (r.summary ? ' · ' + esc(r.summary) : '') + '</span></button>';
    }).join('');
  }

  function rawDetailHtml() {
    const data = state.logs || { lines: [], archives: [], rotation: {} };
    const viewingArchive = state.logsSelected !== 'current';
    const rot = data.rotation || {};
    const head = viewingArchive
      ? '<div class="logs-detail-head">' +
          '<div class="row-main"><div class="row-title">归档日志 · ' + esc(archiveLabel(state.logsSelected)) + '</div><div class="row-sub">' + esc(state.logsSelected) + '</div></div>' +
          '<div class="log-actions">' +
            '<button class="btn btn--plain btn--compact" type="button" id="btn-log-current">返回当前日志</button>' +
            '<a class="btn btn--tinted btn--compact" href="api/logs/archive?name=' + encodeURIComponent(state.logsSelected) + '" download>下载归档</a>' +
          '</div>' +
        '</div>'
      : '<div class="logs-control-card card">' +
          '<div class="log-live-row">' +
            '<span class="log-live-dot' + (state.logsPaused ? ' is-paused' : '') + '"></span>' +
            '<span class="log-live-text">' + (state.logsPaused ? '自动刷新已暂停' : '自动刷新中（每 2 秒）') + '</span>' +
            '<span class="log-updated-text" id="log-updated">更新于 ' + esc(data.mtime || '—') + '</span>' +
            '<span class="log-updated-text">每 ' + esc(rot.hours || 24) + ' 小时或超过 2 MB 自动切割，保留最近 ' + esc(rot.keep_files || 14) + ' 份</span>' +
          '</div>' +
          '<div class="log-actions">' +
            '<button class="btn btn--tinted btn--compact" type="button" id="btn-log-pause">' + (state.logsPaused ? '继续刷新' : '暂停刷新') + '</button>' +
            '<button class="btn btn--tinted btn--compact" type="button" id="btn-log-refresh">立即刷新</button>' +
            '<button class="btn btn--tinted btn--compact" type="button" id="btn-log-rotate">切割日志</button>' +
            '<a class="btn btn--tinted btn--compact" href="api/logs/download">下载当前日志</a>' +
          '</div>' +
        '</div>';
    const text = viewingArchive ? (state.logsArchiveText || '（正在读取归档…）') : ((data.lines || []).join('\n') || '（暂无日志）');
    const meta = viewingArchive ? (state.logsArchiveText ? state.logsArchiveText.split('\n').length + ' 行' : '') : ((data.lines || []).length + ' 行 · ' + fmtBytes(data.size || 0));
    return head +
      '<div class="log-terminal-wrap">' +
        '<div class="log-terminal-head"><span class="log-terminal-name">' + esc(viewingArchive ? state.logsSelected : 'claimer.log') + '</span><span class="log-terminal-meta" id="log-terminal-meta">' + esc(meta) + '</span></div>' +
        '<pre class="log-stream log-terminal" id="log-terminal" tabindex="0" aria-label="日志内容">' + esc(text) + '</pre>' +
      '</div>';
  }

  function journalDetailHtml() {
    if (state.journalLoading && !state.journalRun) {
      return '<div class="card"><span class="skeleton skeleton--line"></span><span class="skeleton skeleton--line short"></span><span class="skeleton skeleton--line"></span></div>';
    }
    const run = state.journalRun;
    if (!run) {
      return '<div class="empty">' + ICON.empty + '<div class="empty-title">选择左侧一次运行</div><p class="t-footnote t-secondary">每一步操作都会记录说明、点击坐标与页面截图，方便定位免费抽奖按钮或登录态问题。</p></div>';
    }
    const info = RUN_STATUS[run.status] || { text: run.status || '未知', cls: 'is-muted' };
    const steps = run.steps || [];
    let stepsHtml = '';
    if (!steps.length) {
      stepsHtml = '<div class="journal-no-steps">' + ICON.empty + '<p>本次运行没有记录步骤。</p></div>';
    } else {
      stepsHtml = steps.map((s) => {
        const lv = s.level === 'error' ? ' is-error' : (s.level === 'warn' ? ' is-warn' : '');
        let shotHtml = '';
        if (s.shot_url) {
          shotHtml = '<button type="button" class="journal-shot-link" data-shot-step="' + esc(s.n) + '" aria-label="查看步骤 ' + esc(s.n) + ' 截图：' + esc(s.title) + '">' +
            '<img class="journal-shot" src="' + esc(s.shot_url) + '" alt="步骤 ' + esc(s.n) + '：' + esc(s.title) + ' 截图" loading="lazy">' +
            '<span class="journal-shot-hint">查看大图</span></button>';
        }
        let clickHtml = '';
        if (s.click) {
          clickHtml = '<div class="journal-click-chip"><span>点击坐标 (' + esc(s.click.x) + ', ' + esc(s.click.y) + ')</span>' +
            (s.click.text ? '<span class="journal-click-target">「' + esc(s.click.text) + '」</span>' : '') + '</div>';
        }
        return '<div class="journal-step' + lv + '">' +
          '<div class="journal-step-head"><span class="journal-step-num">' + esc(s.n) + '</span><span class="journal-step-title">' + esc(s.title) + '</span><span class="journal-step-time">' + esc(s.time || '') + '</span></div>' +
          (s.msg ? '<p class="journal-step-msg">' + esc(s.msg) + '</p>' : '') +
          clickHtml + shotHtml +
          (s.url ? '<p class="journal-url">' + esc(s.url) + '</p>' : '') +
        '</div>';
      }).join('');
    }
    return '<div class="journal-card card">' +
      '<div class="journal-detail-head">' +
        '<div class="row-main"><div class="row-title">' + esc(run.started_at || run.run_id) + ' · ' + esc(triggerText(run.trigger)) + '</div><div class="row-sub">' + esc(run.summary || '') + '</div></div>' +
        '<span class="badge ' + info.cls + '">' + esc(info.text) + '</span>' +
      '</div>' +
      '<div class="journal-steps">' + stepsHtml + '</div>' +
    '</div>';
  }

  function renderJournalDetailOnly() {
    const holder = $('#journal-detail-holder');
    if (!holder) return;
    holder.innerHTML = journalDetailHtml();
    bindJournalDetail();
  }

  function bindJournalList() {
    $$('[data-journal-run]').forEach((btn) => {
      btn.onclick = () => {
        const id = btn.getAttribute('data-journal-run');
        state.logsMode = 'journal';
        state.journalSelected = id;
        state.logsMobileDetail = true;
        renderLogs();
        if (window.matchMedia('(max-width: 899px)').matches) {
          const work = $('#logs-workbench');
          if (work) work.classList.add('is-detail');
        }
        loadJournalRun(id, false);
      };
    });
  }

  function bindJournalDetail() {
    $$('[data-shot-step]').forEach((btn) => {
      btn.onclick = () => {
        const run = state.journalRun;
        if (!run) return;
        const shots = (run.steps || []).filter((s) => s.shot_url);
        const idx = shots.findIndex((s) => String(s.n) === String(btn.getAttribute('data-shot-step')));
        if (idx >= 0) openShotViewer(shots, idx, run.started_at || run.run_id);
      };
    });
  }

  function renderLogs() {
    const view = $('#view');
    if (!view) return;
    setPageSub(TAB_SUBS.logs);
    const mode = state.logsMode;
    const runs = state.journalRuns;
    const archives = (state.logs && state.logs.archives) || [];
    const countText = mode === 'raw' ? ('当前 + ' + archives.length + ' 份归档') : (runs.length + ' 次运行');
    let listBody = '';
    if (mode === 'raw') {
      listBody = '<input class="field logs-filter-input" id="log-filter-input" type="search" placeholder="筛选日志文件…" aria-label="筛选日志文件" value="' + esc(state.logsFilter) + '">' + rawFileListHtml();
    } else {
      const statuses = ['all', 'success', 'failed', 'login_lost', 'unreachable', 'dry_run', 'running'];
      listBody = '<select class="field logs-filter-select" id="journal-status-filter" aria-label="按状态筛选轨迹">' +
        statuses.map((s) => '<option value="' + s + '"' + (state.journalFilter.status === s ? ' selected' : '') + '>' + (s === 'all' ? '全部状态' : (RUN_STATUS[s] ? RUN_STATUS[s].text : s)) + '</option>').join('') +
        '</select>' +
        '<input class="field logs-filter-input" id="journal-search" type="search" placeholder="搜索日期、摘要…" aria-label="搜索运行轨迹" value="' + esc(state.journalFilter.q) + '">' +
        '<div class="logs-list-scroll" id="journal-list-body">' + journalRunsListHtml() + '</div>';
    }
    const detailBody = mode === 'raw' ? rawDetailHtml() : ('<div id="journal-detail-holder">' + journalDetailHtml() + '</div>');
    view.innerHTML =
      '<div class="logs-workbench' + (state.logsMobileDetail ? ' is-detail' : '') + '" id="logs-workbench">' +
        '<aside class="logs-list-pane card" aria-label="日志筛选列表">' +
          '<div class="logs-list-head">' +
            '<div class="logs-list-title"><span>' + (mode === 'raw' ? '日志文件' : '运行轨迹') + '</span><span class="logs-list-count" id="logs-count">' + esc(countText) + '</span></div>' +
            '<div class="segmented" role="group" aria-label="日志类型">' +
              '<button type="button" data-logmode="raw" aria-pressed="' + (mode === 'raw') + '">纯日志</button>' +
              '<button type="button" data-logmode="journal" aria-pressed="' + (mode === 'journal') + '">每一步截图日志</button>' +
            '</div>' +
            listBody +
          '</div>' +
        '</aside>' +
        '<section class="logs-detail-pane" aria-label="日志详情">' +
          '<button class="btn btn--plain btn--compact logs-back-btn" type="button" id="logs-back">‹ 返回列表</button>' +
          detailBody +
        '</section>' +
      '</div>';

    // 绑定
    $$('[data-logmode]', view).forEach((btn) => btn.addEventListener('click', () => switchLogMode(btn.getAttribute('data-logmode'))));
    const back = $('#logs-back');
    if (back) back.addEventListener('click', () => { state.logsMobileDetail = false; renderLogs(); });
    const filterInput = $('#log-filter-input');
    if (filterInput) filterInput.addEventListener('input', (e) => {
      state.logsFilter = e.target.value;
      const q = state.logsFilter.trim().toLowerCase();
      $$('.log-file-item', view).forEach((item) => {
        const hay = (item.getAttribute('data-log-file') + ' ' + item.textContent).toLowerCase();
        item.hidden = !!q && hay.indexOf(q) < 0;
      });
    });
    $$('[data-log-file]', view).forEach((btn) => btn.addEventListener('click', () => {
      const name = btn.getAttribute('data-log-file');
      if (name === 'current') {
        state.logsSelected = 'current';
        state.logsArchive = null;
        state.logsArchiveText = '';
        state.logsMobileDetail = true;
        renderLogs();
        refreshRawTerminal(true);
      } else {
        loadLogsArchive(name);
      }
    }));
    const pauseBtn = $('#btn-log-pause');
    if (pauseBtn) pauseBtn.addEventListener('click', () => { state.logsPaused = !state.logsPaused; renderLogs(); });
    const refreshBtn = $('#btn-log-refresh');
    if (refreshBtn) refreshBtn.addEventListener('click', () => refreshRawTerminal(true));
    const rotateBtn = $('#btn-log-rotate');
    if (rotateBtn) rotateBtn.addEventListener('click', () => rotateLogs());
    const curBtn = $('#btn-log-current');
    if (curBtn) curBtn.addEventListener('click', () => { state.logsSelected = 'current'; state.logsArchive = null; state.logsArchiveText = ''; renderLogs(); });
    const jStatus = $('#journal-status-filter');
    if (jStatus) jStatus.addEventListener('change', (e) => { state.journalFilter.status = e.target.value; renderJournalListOnly(); });
    const jSearch = $('#journal-search');
    if (jSearch) jSearch.addEventListener('input', (e) => { state.journalFilter.q = e.target.value; renderJournalListOnly(); });
    bindJournalList();
    bindJournalDetail();
    // 自动滚动到底部
    const term = $('#log-terminal');
    if (term) term.scrollTop = term.scrollHeight;
  }

  function renderJournalListOnly() {
    const holder = $('#journal-list-body');
    if (!holder) return;
    holder.innerHTML = journalRunsListHtml();
    bindJournalList();
    const count = $('#logs-count');
    if (count) count.textContent = state.journalRuns.length + ' 次运行';
  }

  function switchLogMode(mode) {
    if (state.logsMode === mode) return;
    state.logsMode = mode;
    state.logsMobileDetail = false;
    if (mode === 'journal') {
      if (isWide() && !state.journalSelected && state.journalRuns.length) {
        state.journalSelected = state.journalRuns[0].run_id;
        loadJournalRun(state.journalSelected, true);
      } else if (state.journalSelected) {
        loadJournalRun(state.journalSelected, true);
      }
    }
    renderLogs();
    if (state.logsMode === 'journal') refreshJournalRuns();
    if (state.logsMode === 'raw' && state.logsSelected === 'current') refreshRawTerminal(true);
  }

  async function refreshRawTerminal(force) {
    if (!state.logs || state.tab !== 'logs' || state.logsMode !== 'raw') return;
    if (state.logsSelected !== 'current') return;
    if (state.logsPaused && !force) return;
    try {
      const data = await api('api/logs?lines=300');
      const oldArchives = (state.logs.archives || []).map((a) => a.name).join('|');
      const newArchives = (data.archives || []).map((a) => a.name).join('|');
      state.logs = data;
      if (oldArchives !== newArchives) {
        // 归档列表变化时重绘列表，但保留右侧终端
        const scrollTop = $('#log-filter-input');
        const q = state.logsFilter;
        const holder = $('.logs-list-pane .logs-list-head');
        if (holder) {
          const listHolder = $('#log-list-holder');
          const scroll = $('.logs-list-scroll', holder);
          if (scroll) scroll.outerHTML = rawFileListHtml();
          $$('[data-log-file]').forEach((btn) => btn.addEventListener('click', () => {
            const name = btn.getAttribute('data-log-file');
            if (name === 'current') { state.logsSelected = 'current'; state.logsArchive = null; state.logsArchiveText = ''; state.logsMobileDetail = true; renderLogs(); refreshRawTerminal(true); }
            else loadLogsArchive(name);
          }));
        }
      }
      const term = $('#log-terminal');
      if (term) {
        const nearBottom = term.scrollHeight - term.scrollTop - term.clientHeight < 60;
        const stillAtBottom = term.getAttribute('data-at-bottom') !== '0';
        // 用户往上翻过就不要再强制拉到底
        const lines = data.lines || [];
        term.textContent = lines.length ? lines.join('\n') : '（暂无日志）';
        if (nearBottom && stillAtBottom) term.scrollTop = term.scrollHeight;
        term.setAttribute('data-at-bottom', nearBottom ? '1' : '0');
      }
      const meta = $('#log-terminal-meta');
      if (meta) meta.textContent = (data.lines || []).length + ' 行 · ' + fmtBytes(data.size || 0);
      const upd = $('#log-updated');
      if (upd) upd.textContent = '更新于 ' + (data.mtime || '—');
    } catch (err) {
      // 静默重试
    }
  }

  async function rotateLogs() {
    if (!window.confirm('立即把当前日志切割为归档文件？之后会开始写入新的 claimer.log。')) return;
    try {
      const data = await api('api/logs/rotate', { method: 'POST', body: {} });
      toast(data.message || '日志已切割', 'ok');
      await loadLogsData();
      state.logsSelected = 'current';
      renderLogs();
    } catch (err) {
      toast(err.message || '切割日志失败', 'bad');
    }
  }

  async function refreshJournalRuns() {
    if (state.tab !== 'logs' || state.logsMode !== 'journal') return;
    const before = JSON.stringify((state.journalRuns || []).map((r) => [r.run_id, r.status, r.step_count]));
    await loadJournalRuns();
    const after = JSON.stringify((state.journalRuns || []).map((r) => [r.run_id, r.status, r.step_count]));
    if (before !== after) {
      renderJournalListOnly();
      if (isWide() && !state.journalSelected && state.journalRuns.length) {
        state.journalSelected = state.journalRuns[0].run_id;
        loadJournalRun(state.journalSelected, true);
      }
    }
    const sel = state.journalRuns.find((r) => r.run_id === state.journalSelected);
    if (sel) {
      const prev = state.journalRun && state.journalRun.run_id === sel.run_id ? state.journalRun : null;
      const prevCount = prev ? (prev.steps || []).length : -1;
      if (prevCount !== sel.step_count || (prev && prev.status === 'running')) {
        loadJournalRun(sel.run_id, true);
      }
    }
  }

  function startLogsPolling() {
    addInterval(() => {
      if (document.hidden) return;
      if (state.logsMode === 'raw') refreshRawTerminal(false);
      else refreshJournalRuns();
    }, 2000);
  }

  // ---------------------------------------------------------------------
  // 截图查看器
  // ---------------------------------------------------------------------
  function openShotViewer(items, idx, runTitle) {
    state.shotViewer = { items, idx, runTitle: runTitle || '' };
    updateShotViewer();
    const dlg = $('#shot-viewer');
    if (dlg && dlg.showModal && !dlg.open) dlg.showModal();
    else if (dlg) dlg.setAttribute('open', '');
  }

  function updateShotViewer() {
    const sv = state.shotViewer;
    if (!sv) return;
    const it = sv.items[sv.idx];
    if (!it) return;
    const img = $('#shot-img');
    img.src = it.shot_url;
    img.alt = '步骤 ' + it.n + '：' + it.title;
    $('#shot-title').textContent = '步骤 ' + it.n + ' · ' + it.title + (sv.runTitle ? '（' + sv.runTitle + '）' : '');
    $('#shot-count').textContent = (sv.idx + 1) + ' / ' + sv.items.length;
    $('#shot-caption').textContent = (it.msg || '') + (it.click ? (it.msg ? ' · ' : '') + '点击 (' + it.click.x + ', ' + it.click.y + ')' + (it.click.text ? '「' + it.click.text + '」' : '') : '');
    $('#shot-open').href = it.shot_url;
    $('#shot-prev').disabled = sv.idx <= 0;
    $('#shot-next').disabled = sv.idx >= sv.items.length - 1;
  }

  function initShotViewer() {
    const dlg = $('#shot-viewer');
    if (!dlg) return;
    $('#shot-close').addEventListener('click', () => { if (dlg.close) dlg.close(); else dlg.removeAttribute('open'); });
    $('#shot-prev').addEventListener('click', () => { if (state.shotViewer && state.shotViewer.idx > 0) { state.shotViewer.idx--; updateShotViewer(); } });
    $('#shot-next').addEventListener('click', () => { if (state.shotViewer && state.shotViewer.idx < state.shotViewer.items.length - 1) { state.shotViewer.idx++; updateShotViewer(); } });
    dlg.addEventListener('click', (e) => { if (e.target === dlg) { if (dlg.close) dlg.close(); else dlg.removeAttribute('open'); } });
    dlg.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowLeft') { $('#shot-prev').click(); }
      if (e.key === 'ArrowRight') { $('#shot-next').click(); }
    });
  }

  // ---------------------------------------------------------------------
  // 设置
  // ---------------------------------------------------------------------
  const SETTINGS_CATS = [
    { key: 'schedule', title: '定时任务', sub: '每日运行时刻、随机延迟与重试' },
    { key: 'login', title: '登录态导入', sub: '导出掘金 Cookie 并导入飞牛 Chrome' },
    { key: 'logs', title: '日志与轨迹', sub: '日志切割、保留份数与轨迹清理' },
    { key: 'agent', title: 'Agent API 高权限密钥', sub: '生成临时 Key，供 Agent 只读监控与触发执行' },
    { key: 'disclaimer', title: '免责声明', sub: '使用前请阅读（只读）' }
  ];

  async function loadSettings() {
    try {
      const data = await api('api/settings');
      state.settings = data;
      state.settingsLoaded = true;
    } catch (err) {
      toast(err.message || '加载设置失败', 'bad');
    }
    renderSettings();
  }

  function settingsSubFor(cat, s) {
    if (!s) return '';
    if (cat === 'schedule') {
      const nxt = state.overview && state.overview.schedule && state.overview.schedule.next_run;
      return s.run_times + (nxt ? ' · 下次 ' + nxt.text : '');
    }
    if (cat === 'login') {
      const li = loginInfo(state.overview && state.overview.login);
      return '当前：' + li.text;
    }
    if (cat === 'logs') return '每 ' + s.log_rotate_hours + ' 小时切割 · 保留 ' + s.log_keep_files + ' 份';
    if (cat === 'agent') {
      const ak = state.agentKeys;
      if (!ak) return '正在读取…';
      const active = (ak.keys || []).filter((k) => k.status === 'active').length;
      return active ? (active + ' 个有效 Key' + (ak.server && ak.server.running ? ' · 监听中' : '')) : '暂无有效 Key';
    }
    if (cat === 'disclaimer') return '只读';
    return '';
  }

  function switchRowHtml(apiKey, title, desc) {
    const checked = !!(state.settings && state.settings[apiKey]);
    return '<div class="form-static">' +
      '<span class="static-label">' + esc(title) + '<small>' + esc(desc) + '</small></span>' +
      '<button class="switch" type="button" role="switch" data-setting="' + esc(apiKey) + '" aria-label="' + esc(title) + '" aria-checked="' + (checked ? 'true' : 'false') + '"></button>' +
    '</div>';
  }

  function settingsNavHtml() {
    const s = state.settings || {};
    return SETTINGS_CATS.map((c) => {
      const active = state.settingsCat === c.key;
      return '<button type="button" class="settings-nav-item' + (active ? ' is-active' : '') + '" data-settings-cat="' + c.key + '">' +
        '<span class="settings-nav-main"><span class="settings-nav-title">' + esc(c.title) + '</span><span class="settings-nav-chevron" aria-hidden="true">›</span></span>' +
        '<span class="settings-nav-sub">' + esc(settingsSubFor(c.key, s)) + '</span></button>';
    }).join('');
  }

  function settingsPanelsHtml() {
    const s = state.settings || {};
    const cat = state.settingsCat;
    const hiddenAttr = (k) => (cat === k ? '' : ' hidden');
    const upcoming = (state.overview && state.overview.schedule && state.overview.schedule.upcoming) || [];
    const login = (state.overview && state.overview.login) || {};
    const li = loginInfo(login);

    const schedulePanel =
      '<div class="settings-panel" data-panel="schedule"' + hiddenAttr('schedule') + '>' +
        '<div class="list-section-header">每日运行</div>' +
        '<div class="list">' +
          '<div class="form-row"><label class="form-label" for="set-run-times">运行时间<small>24 小时制 HH:MM，可用逗号分隔多个时刻（最多 12 个），如 08:30 或 08:30,20:00</small></label>' +
            '<input class="field" id="set-run-times" type="text" inputmode="text" autocomplete="off" placeholder="08:30" value="' + esc(s.run_times || '') + '"></div>' +
          '<div class="form-row"><label class="form-label" for="set-jitter">随机延迟上限（分钟）<small>每个时刻额外随机 0–该值分钟再执行，避免每天固定秒级时间；建议 10–60</small></label>' +
            '<input class="field" id="set-jitter" type="number" inputmode="numeric" min="0" max="120" step="1" value="' + esc(s.run_jitter_min) + '"></div>' +
          '<div class="form-row"><label class="form-label" for="set-retry-cooldown">失败重试间隔（分钟）<small>定时运行失败后等待多久自动重试；登录丢失与手动运行不会自动重试</small></label>' +
            '<input class="field" id="set-retry-cooldown" type="number" inputmode="numeric" min="5" max="720" step="1" value="' + esc(s.retry_cooldown_min) + '"></div>' +
          '<div class="form-row"><label class="form-label" for="set-max-retries">自动重试次数<small>每天定时任务最多自动重试几次，0 表示不重试；重试也失败后当天不再执行</small></label>' +
            '<input class="field" id="set-max-retries" type="number" inputmode="numeric" min="0" max="5" step="1" value="' + esc(s.max_retries) + '"></div>' +
        '</div>' +
        '<div class="list-section-header">接下来的计划运行</div>' +
        '<div class="card">' +
          (upcoming.length
            ? '<ul class="run-list" id="upcoming-run-list">' + upcoming.map((u, i) => '<li' + (i === 0 ? ' class="is-next"' : '') + '>' + esc(u.text) + '（计划 ' + esc(u.base) + '）</li>').join('') + '</ul>'
            : '<p class="form-hint">暂无计划运行，保存有效运行时间后会显示。</p>') +
          '<p class="form-hint">平台风控提示：建议每天只运行一次、只点击一次免费抽奖，不额外连抽或频繁重试。</p>' +
          '<div class="settings-inline-actions">' +
            switchRowForDryRun() +
          '</div>' +
        '</div>' +
      '</div>';

    const agentPanel = agentPanelHtml();
    const loginPanel =
      '<div class="settings-panel" data-panel="login"' + hiddenAttr('login') + '>' +
        '<div class="list-section-header">当前登录态</div>' +
        '<div class="card login-layout">' +
          '<div class="account-status-line"><span class="badge ' + li.cls + '">' + esc(li.text) + '</span><span class="t-footnote t-secondary">' + esc(login.time ? '最近检测 ' + login.time : '尚未检测') + '</span></div>' +
          '<p class="import-text">' + esc(login.detail || (login.state === 'logged_in' ? '已登录掘金账号' : '点击下方按钮探测飞牛 Chrome 浏览器中的掘金登录态。')) + '</p>' +
          '<div class="settings-inline-actions">' +
            '<button class="btn btn--tinted btn--compact" type="button" id="btn-settings-probe"' + (state.loginBusy ? ' disabled' : '') + '>' + (state.loginBusy ? '<span class="spinner" aria-hidden="true"></span>检测中…' : '重新检测登录态') + '</button>' +
          '</div>' +
        '</div>' +
        '<div class="list-section-header">导入掘金登录 Cookie</div>' +
        '<div class="card import-block">' +
          '<p class="import-text">如果飞牛「Chrome 浏览器」里还没有登录掘金，可在本机（Windows）用导出脚本从 Edge/Chrome 导出掘金 Cookie，再在这里导入。Cookie 只会通过 CDP 写入飞牛浏览器，不会保存到应用配置或日志。</p>' +
          '<ol class="import-steps">' +
            '<li>确保本机已安装 Python，并打开项目里的 <span class="code-inline">scripts/export_juejin_cookies.py</span> 所在目录。</li>' +
            '<li>运行：<span class="code-inline">python scripts/export_juejin_cookies.py --browser edge --cdp --fresh-profile --output juejin-cookies.json</span>（Chrome 把 <span class="code-inline">edge</span> 换成 <span class="code-inline">chrome</span>；需要已安装 pycryptodome 时可 pip install pycryptodome）。</li>' +
            '<li>在弹出的独立临时窗口中登录掘金（脚本会自动读取 Cookie 并写入 juejin-cookies.json，最长等 5 分钟）。</li>' +
            '<li>在下方选择 <span class="code-inline">juejin-cookies.json</span>，点击「导入登录态」。导入成功后请删除本机导出文件。</li>' +
          '</ol>' +
          '<div class="import-row">' +
            '<input class="field file-field" id="import-file" type="file" accept=".json,application/json" aria-label="选择 juejin-cookies.json">' +
            '<button class="btn btn--prominent btn--compact" type="button" id="btn-import-submit"' + (state.importBusy ? ' disabled' : '') + '>' + (state.importBusy ? '<span class="spinner" aria-hidden="true"></span>导入中…' : '导入登录态') + '</button>' +
          '</div>' +
          (state.importStatus ? '<p class="import-status ' + esc(state.importStatusCls || '') + '" id="import-status" role="status">' + esc(state.importStatus) + '</p>' : '<p class="import-status" id="import-status" role="status"></p>') +
          '<p class="form-hint">导入文件包含登录凭据，请勿提交到 git 或发送给他人；导出脚本不会把 Cookie 值打印到终端。</p>' +
        '</div>' +
      '</div>';

    const logsPanel =
      '<div class="settings-panel" data-panel="logs"' + hiddenAttr('logs') + '>' +
        '<div class="list-section-header">日志切割</div>' +
        '<div class="list">' +
          '<div class="form-row"><label class="form-label" for="set-log-rotate-hours">自动切割间隔（小时）<small>当前日志超过该时长（或大于 2 MB）会自动移动到归档；1–168 小时</small></label>' +
            '<input class="field" id="set-log-rotate-hours" type="number" inputmode="numeric" min="1" max="168" step="1" value="' + esc(s.log_rotate_hours) + '"></div>' +
          '<div class="form-row"><label class="form-label" for="set-log-keep">保留归档份数<small>超出后自动删除最旧的归档日志；1–100 份</small></label>' +
            '<input class="field" id="set-log-keep" type="number" inputmode="numeric" min="1" max="100" step="1" value="' + esc(s.log_keep_files) + '"></div>' +
        '</div>' +
        '<div class="list-section-header">每一步截图轨迹</div>' +
        '<div class="list">' +
          '<div class="form-row"><label class="form-label" for="set-journal-days">轨迹保留天数<small>0 表示不按天数清理（仍保留最近 30 次运行）；每次运行都会保存步骤说明、点击坐标与截图</small></label>' +
            '<input class="field" id="set-journal-days" type="number" inputmode="numeric" min="0" max="365" step="1" value="' + esc(s.journal_retention_days) + '"></div>' +
        '</div>' +
        '<div class="card">' +
          '<p class="form-hint">当前日志位于数据目录 <span class="code-inline">' + esc(s.data_dir || '—') + '</span> 下的 logs/claimer.log。日志页会自动刷新，左侧可切换当前日志与归档。</p>' +
          '<div class="settings-inline-actions"><button class="btn btn--danger btn--compact" type="button" id="btn-settings-rotate">立即切割当前日志</button></div>' +
        '</div>' +
      '</div>';

    const disclaimerPanel =
      '<div class="settings-panel" data-panel="disclaimer"' + hiddenAttr('disclaimer') + '>' +
        '<div class="list-section-header">免责声明（只读）</div>' +
        '<div class="card disclaimer-body">' +
          '<p class="disclaimer-lead">本项目为非掘金官方第三方工具，与掘金（juejin.cn）及其运营方无任何隶属、合作或授权关系，仅供个人学习与技术研究。</p>' +
          '<ol class="disclaimer-list">' +
            '<li><strong>账号风险</strong>：自动签到、自动抽奖可能违反掘金平台规则或其服务条款，可能导致账号被风控、限制、暂停或封禁。所有风险由使用者自行承担。</li>' +
            '<li><strong>不绕过安全验证</strong>：本应用不破解、不绕过验证码、滑块或人机验证；遇到安全验证会中断并通知，交由用户手动处理。</li>' +
            '<li><strong>仅免费抽奖</strong>：抽奖流程只识别并点击「免费」抽奖入口，不会点击 200 矿石付费抽奖或任何付费/十连入口；若未识别到免费入口则结束而不点击。</li>' +
            '<li><strong>登录凭据</strong>：管理界面不会回显完整 Webhook 地址与 Cookie 值；导入的 Cookie 只经本机 CDP 写入飞牛 Chrome 浏览器，不保存到应用配置或日志。请妥善保管导出的 Cookie 文件，导入后及时删除。</li>' +
            '<li><strong>页面改版</strong>：掘金前端改版可能导致按钮识别失效，届时需要更新本应用；请通过管理界面的步骤截图日志进行排查。</li>' +
            '<li><strong>使用即同意</strong>：使用本应用即表示你已阅读、理解并同意自行承担上述风险，并会遵守掘金最新规则；请优先使用官方客户端/网页手动完成签到与抽奖。</li>' +
          '</ol>' +
          '<p class="disclaimer-muted">本应用名称、界面仅用于描述功能，不代表与掘金存在任何关联。若权利人认为本项目存在问题，请联系维护者处理。</p>' +
        '</div>' +
      '</div>';

    return schedulePanel + loginPanel + logsPanel + agentPanel + disclaimerPanel;
  }

  function switchRowForDryRun() {
    // 试运行开关放在定时面板底部：避免与今日手动执行混淆
    return switchRowHtml('dry_run', '试运行模式（不点击签到/抽奖）', '只在页面里检查登录态、签到状态与免费次数，不点击任何按钮；调试时可临时开启');
  }

  function renderSettings() {
    const view = $('#view');
    if (!view) return;
    setPageSub(TAB_SUBS.settings);
    if (!state.settings) {
      view.innerHTML = state.settingsLoaded ? '<div class="empty">' + ICON.empty + '<div class="empty-title">无法读取设置</div><p class="t-footnote t-secondary">请稍后重试或查看日志。</p></div>' : '<div class="settings-loading"><span class="spinner" aria-hidden="true"></span> 正在读取设置…</div>';
      return;
    }
    const cat = state.settingsCat;
    const showSave = cat !== 'login' && cat !== 'disclaimer' && cat !== 'agent';
    view.innerHTML =
      '<div class="settings-workbench' + (state.settingsMobileDetail ? ' is-detail' : '') + '" id="settings-workbench">' +
        '<nav class="settings-nav card" id="settings-nav" aria-label="设置分类">' + settingsNavHtml() + '</nav>' +
        '<section class="settings-detail" id="settings-detail">' +
          '<button class="btn btn--plain btn--compact settings-back" type="button" id="settings-back">‹ 返回设置分类</button>' +
          settingsPanelsHtml() +
          '<div class="settings-savebar"' + (showSave ? '' : ' hidden') + '>' +
            '<button class="btn btn--prominent btn--block" type="button" id="btn-settings-save"' + (state.settingsSaving ? ' disabled' : '') + '>' + (state.settingsSaving ? '<span class="spinner" aria-hidden="true"></span>保存中…' : '保存设置') + '</button>' +
          '</div>' +
        '</section>' +
      '</div>';
    bindSettings();
    bindAgentKeys();
  }

  function bindSettings() {
    const view = $('#view');
    $$('[data-settings-cat]', view).forEach((btn) => btn.addEventListener('click', () => {
      state.settingsCat = btn.getAttribute('data-settings-cat');
      state.settingsMobileDetail = true;
      applySettingsCategory();
      setPageSub(TAB_SUBS.settings);
    }));
    const back = $('#settings-back');
    if (back) back.addEventListener('click', () => { state.settingsMobileDetail = false; const wb = $('#settings-workbench'); if (wb) wb.classList.remove('is-detail'); });
    $$('.switch', view).forEach((sw) => sw.addEventListener('click', () => {
      const on = sw.getAttribute('aria-checked') === 'true';
      sw.setAttribute('aria-checked', on ? 'false' : 'true');
    }));
    const save = $('#btn-settings-save');
    if (save) save.addEventListener('click', saveSettings);
    const probe = $('#btn-settings-probe');
    if (probe) probe.addEventListener('click', async () => { await checkLogin(false); });
    const imp = $('#btn-import-submit');
    if (imp) imp.addEventListener('click', importCookies);
    const rot = $('#btn-settings-rotate');
    if (rot) rot.addEventListener('click', async () => { await rotateLogs(); });
  }

  function applySettingsCategory() {
    const cat = state.settingsCat;
    $$('[data-settings-cat]').forEach((b) => b.classList.toggle('is-active', b.getAttribute('data-settings-cat') === cat));
    $$('.settings-panel').forEach((p) => { p.hidden = p.getAttribute('data-panel') !== cat; });
    const savebar = $('.settings-savebar');
    if (savebar) savebar.hidden = (cat === 'login' || cat === 'disclaimer' || cat === 'agent');
  }

  function readSettingsForm() {
    const body = {};
    const val = (id) => { const n = document.getElementById(id); return n ? n.value : null; };
    const num = (id, label) => {
      const v = val(id);
      if (v === null) return undefined;
      const n = Number(v);
      if (!Number.isFinite(n) || String(v).trim() === '') { throw new Error(label + ' 应为数字'); }
      return n;
    };
    if (document.getElementById('set-run-times')) body.run_times = val('set-run-times').trim();
    try {
      if (val('set-jitter') !== null) body.run_jitter_min = num('set-jitter', '随机延迟上限');
      if (val('set-retry-cooldown') !== null) body.retry_cooldown_min = num('set-retry-cooldown', '失败重试间隔');
      if (val('set-max-retries') !== null) body.max_retries = num('set-max-retries', '自动重试次数');
      if (val('set-notify-cooldown') !== null) body.notify_cooldown_hours = num('set-notify-cooldown', '告警冷却时间');
      if (val('set-heartbeat-interval') !== null) body.heartbeat_interval_min = num('set-heartbeat-interval', '心跳间隔');
      if (val('set-log-rotate-hours') !== null) body.log_rotate_hours = num('set-log-rotate-hours', '日志切割间隔');
      if (val('set-log-keep') !== null) body.log_keep_files = num('set-log-keep', '保留归档份数');
      if (val('set-journal-days') !== null) body.journal_retention_days = num('set-journal-days', '轨迹保留天数');
    } catch (err) {
      throw err;
    }
    const wh = val('set-webhook-url');
    if (wh && wh.trim()) body.webhook_url = wh.trim();
    const ws = val('set-webhook-special');
    if (ws && ws.trim()) body.webhook_special_url = ws.trim();
    $$('.switch[data-setting]', $('#view')).forEach((sw) => {
      body[sw.getAttribute('data-setting')] = sw.getAttribute('aria-checked') === 'true';
    });
    return body;
  }

  async function saveSettings() {
    if (state.settingsSaving) return;
    let body;
    try { body = readSettingsForm(); } catch (err) { toast(err.message, 'bad'); return; }
    state.settingsSaving = true;
    const save = $('#btn-settings-save');
    if (save) { save.disabled = true; save.innerHTML = '<span class="spinner" aria-hidden="true"></span>保存中…'; }
    try {
      const data = await api('api/settings', { method: 'POST', body: body });
      state.settings = data;
      state.settingsSaving = false;
      toast(data.message || '设置已保存', 'ok');
      await loadOverview(true);
      renderSettings();
    } catch (err) {
      state.settingsSaving = false;
      toast(err.message || '保存设置失败', 'bad');
      renderSettings();
    }
  }

  async function clearWebhookUrl(which) {
    const isSpecial = which === 'webhook_special_url';
    const label = isSpecial ? '特殊渠道 URL' : '统一渠道 URL';
    if (!window.confirm('确定清除已保存的' + label + '吗？清除后对应通知将不再推送。')) return;
    try {
      const body = {}; body[isSpecial ? 'clear_webhook_special_url' : 'clear_webhook_url'] = true;
      const data = await api('api/settings', { method: 'POST', body: body });
      state.settings = data;
      toast(label + '已清除', 'ok');
      await loadOverview(true);
      if (state.tab === 'notify') renderNotify();
      else if (state.tab === 'settings') renderSettings();
    } catch (err) { toast(err.message || '清除失败', 'bad'); }
  }

  async function refreshNotifyItems() {
    try {
      const data = await api('api/notifications');
      state.notifications = data.items || [];
      if (state.tab === 'notify') renderNotify();
    } catch (e) { /* 忽略刷新失败 */ }
  }

  async function testWebhook(event, btn) {
    if (btn) btn.disabled = true;
    try {
      const data = await api('api/actions/test-webhook', { method: 'POST', body: { event: event } });
      toast(data.message || (data.ok ? '测试通知已发送' : '测试通知未发送'), data.ok ? 'ok' : 'bad');
    } catch (err) {
      toast(err.message || '发送测试通知失败', 'bad');
    } finally {
      if (btn) btn.disabled = false;
      refreshNotifyItems();
    }
  }

  async function testHeartbeat(btn) {
    if (btn) btn.disabled = true;
    try {
      const data = await api('api/actions/heartbeat', { method: 'POST', body: {} });
      toast(data.message || (data.ok ? '心跳已发送' : '心跳未发送'), data.ok ? 'ok' : 'bad');
    } catch (err) {
      toast(err.message || '发送心跳失败', 'bad');
    } finally {
      if (btn) btn.disabled = false;
      refreshNotifyItems();
    }
  }

  async function importCookies() {
    if (state.importBusy) return;
    const input = $('#import-file');
    const status = $('#import-status');
    const setStatus = (msg, cls) => {
      state.importStatus = msg;
      state.importStatusCls = cls || '';
      if (status) { status.textContent = msg; status.className = 'import-status ' + (cls || ''); }
    };
    if (!input || !input.files || !input.files.length) {
      setStatus('请先选择导出的 juejin-cookies.json 文件。', 'is-bad');
      toast('请先选择 Cookie 导出文件', 'bad');
      return;
    }
    const file = input.files[0];
    if (file.size > 1024 * 1024) { setStatus('文件过大，正常导出文件应小于 1 MB。', 'is-bad'); toast('文件过大', 'bad'); return; }
    let parsed;
    try {
      const text = await file.text();
      parsed = JSON.parse(text);
    } catch (err) {
      setStatus('文件不是合法的 JSON，请确认选择的是导出脚本生成的 juejin-cookies.json。', 'is-bad');
      toast('文件解析失败', 'bad');
      return;
    }
    let cookies = null;
    if (Array.isArray(parsed)) cookies = parsed;
    else if (parsed && Array.isArray(parsed.cookies)) cookies = parsed.cookies;
    else if (parsed && Array.isArray(parsed.items)) cookies = parsed.items;
    if (!cookies || !cookies.length) {
      setStatus('文件中没有找到 Cookie 列表，请确认导出脚本输出的文件。', 'is-bad');
      toast('文件中没有 Cookie', 'bad');
      return;
    }
    state.importBusy = true;
    setStatus('正在通过飞牛 Chrome 浏览器写入 Cookie 并验证登录态…', 'is-busy');
    renderSettings();
    // 重新渲染后重新获取节点并恢复状态文案
    const busyStatus = $('#import-status');
    if (busyStatus) { busyStatus.textContent = state.importStatus; busyStatus.className = 'import-status ' + state.importStatusCls; }
    try {
      const data = await api('api/session/import', { method: 'POST', body: { cookies: cookies } });
      state.importBusy = false;
      state.importStatus = data.message || (data.ok ? '登录态导入成功' : 'Cookie 已写入，但仍未确认登录成功');
      state.importStatusCls = (data.login && data.login.state === 'logged_in') ? 'is-ok' : 'is-bad';
      if (state.overview) state.overview.login = data.login || {};
      toast(state.importStatus, state.importStatusCls === 'is-ok' ? 'ok' : 'bad');
      await loadOverview(true);
      renderSettings();
    } catch (err) {
      state.importBusy = false;
      state.importStatus = err.message || '导入失败';
      state.importStatusCls = 'is-bad';
      toast(state.importStatus, 'bad');
      renderSettings();
    }
  }

  // ---------------------------------------------------------------------
  // 通知（独立配置页）
  // ---------------------------------------------------------------------
  function notifySwitchRow(apiKey, title, desc) {
    const checked = !!(state.settings && state.settings[apiKey]);
    return '<div class="form-static">' +
      '<span class="static-label">' + esc(title) + '<small>' + esc(desc) + '</small></span>' +
      '<button class="switch" type="button" role="switch" data-notify-setting="' + esc(apiKey) + '" aria-label="' + esc(title) + '" aria-checked="' + (checked ? 'true' : 'false') + '"></button>' +
    '</div>';
  }

  function renderNotify() {
    const view = $('#view');
    if (!view) return;
    setPageSub(TAB_SUBS.notify);
    if (!state.notifyLoaded) {
      view.innerHTML = '<div class="settings-loading"><span class="spinner" aria-hidden="true"></span> 正在读取通知配置与记录…</div>';
      return;
    }
    const s = state.settings || {};
    const items = state.notifications || [];
    const rows = items.length
      ? items.map((n) => {
          const ok = !!n.ok;
          const badge = ok ? '<span class="badge is-ok">已发送</span>' : '<span class="badge is-muted">未发送</span>';
          const meta = [n.channel ? ('渠道：' + n.channel) : '', n.note || ''].filter(Boolean).join(' · ');
          return '<div class="result-row" role="listitem">' +
            '<div class="row-main">' +
              '<div class="row-title">' + esc(n.time || '') + ' ' + esc(n.label || n.event || '通知') + ' ' + badge + (n.test ? ' <span class="badge is-info">测试</span>' : '') + '</div>' +
              '<div class="row-sub">' + esc(meta || '—') + '</div>' +
              (n.message ? '<div class="row-sub">' + esc(n.message) + '</div>' : '') +
            '</div>' +
          '</div>';
        }).join('')
      : '<div class="empty">' + ICON.empty + '<div class="empty-title">还没有通知记录</div><p class="t-footnote t-secondary">配置 Webhook 后，可以点击上方测试按钮发送一条测试通知。</p></div>';

    view.innerHTML =
      '<div class="notify-page">' +
        '<div class="list-section-header">Webhook Hub 接收地址</div>' +
        '<div class="list">' +
          '<div class="form-row"><label class="form-label" for="set-webhook-url">统一渠道 URL<small>Webhook Hub 的 /hook/whk_… 地址。保存后不会回显明文；留空保持不变</small></label>' +
            '<input class="field" id="set-webhook-url" type="password" autocomplete="new-password" spellcheck="false" placeholder="' + esc(s.webhook_url_set ? '已配置：' + s.webhook_url_masked + '（留空保持不变）' : '未配置，粘贴 https://…/hook/whk_…') + '">' +
            '<p class="settings-field-note ' + (s.webhook_url_set ? 'is-ok' : 'is-warn') + '">' + (s.webhook_url_set ? '当前已配置：' + esc(s.webhook_url_masked) : '当前未配置：所有通知只会写入本地记录与日志，不会推送') + '</p>' +
            (s.webhook_url_set ? '<div class="settings-inline-actions"><button class="btn btn--danger btn--compact" type="button" id="btn-clear-webhook">清除统一渠道 URL</button></div>' : '') +
          '</div>' +
          '<div class="form-row"><label class="form-label" for="set-webhook-special">特殊渠道 URL（登录丢失 / 无法访问）<small>可选。登录失效、风控验证、CDP 不可达等告警优先发到该渠道；留空则仍发统一渠道（若已配置）</small></label>' +
            '<input class="field" id="set-webhook-special" type="password" autocomplete="new-password" spellcheck="false" placeholder="' + esc(s.webhook_special_set ? '已配置：' + s.webhook_special_masked + '（留空保持不变）' : '未配置') + '">' +
            '<p class="settings-field-note ' + (s.webhook_special_set ? 'is-ok' : '') + '">' + (s.webhook_special_set ? '当前已配置：' + esc(s.webhook_special_masked) : '当前未配置') + '</p>' +
            (s.webhook_special_set ? '<div class="settings-inline-actions"><button class="btn btn--danger btn--compact" type="button" id="btn-clear-webhook-special">清除特殊渠道 URL</button></div>' : '') +
          '</div>' +
        '</div>' +
        '<div class="list-section-header">通知事件</div>' +
        '<div class="list">' +
          notifySwitchRow('notify_success', '每日成功结果', '签到与免费抽奖成功（或今日免费次数已用完）时推送一条汇总') +
          notifySwitchRow('notify_failure', '任务失败', '签到失败、未找到免费抽奖按钮、抽奖结果未确认等失败') +
          notifySwitchRow('notify_login_lost', '登录丢失（统一渠道）', '未登录、登录失效或出现验证码/访问异常时中断并告警') +
          notifySwitchRow('notify_special_login_lost', '登录丢失（特殊渠道）', '需要特殊渠道 URL 已配置，且上方统一渠道登录丢失开关打开时才会发统一渠道') +
          notifySwitchRow('notify_unreachable', '无法访问（统一渠道）', '飞牛 Chrome 浏览器/CDP 网关不可达，或掘金页面打开失败') +
          notifySwitchRow('notify_special_unreachable', '无法访问（特殊渠道）', '需要特殊渠道 URL 已配置') +
          notifySwitchRow('heartbeat_enabled', '定时心跳', '按间隔发送心跳，便于确认应用仍在运行') +
        '</div>' +
        '<div class="list-section-header">推送频率与心跳</div>' +
        '<div class="list">' +
          '<div class="form-row"><label class="form-label" for="set-notify-cooldown">相同告警冷却时间（小时）<small>登录丢失、无法访问或相同失败在冷却期内不重复推送，0 表示不去重；成功运行后自动清除告警冷却</small></label>' +
            '<input class="field" id="set-notify-cooldown" type="number" inputmode="numeric" min="0" max="72" step="1" value="' + esc(s.notify_cooldown_hours) + '"></div>' +
          '<div class="form-row"><label class="form-label" for="set-heartbeat-interval">心跳间隔（分钟）<small>建议 30–720；仅在已配置统一渠道 URL 时发送</small></label>' +
            '<input class="field" id="set-heartbeat-interval" type="number" inputmode="numeric" min="1" max="1440" step="1" value="' + esc(s.heartbeat_interval_min) + '"></div>' +
        '</div>' +
        '<div class="settings-savebar">' +
          '<button class="btn btn--prominent btn--block" type="button" id="btn-notify-save"' + (state.notifySaving ? ' disabled' : '') + '>' + (state.notifySaving ? '<span class="spinner" aria-hidden="true"></span>保存中…' : '保存通知配置') + '</button>' +
        '</div>' +
        '<div class="list-section-header row-between"><span>测试通知</span><button class="btn btn--tinted btn--compact" type="button" id="btn-notify-refresh">刷新记录</button></div>' +
        '<div class="card">' +
          '<p class="form-hint">测试消息会标记为「测试」，不会写入签到历史；若未配置接收 URL 会提示失败。每个事件可单独测试页面展示。</p>' +
          '<div class="webhook-test-grid">' +
            '<button class="btn btn--tinted btn--compact" type="button" data-test-webhook="test">通用测试</button>' +
            '<button class="btn btn--tinted btn--compact" type="button" data-test-webhook="run_success">模拟成功</button>' +
            '<button class="btn btn--tinted btn--compact" type="button" data-test-webhook="run_failed">模拟失败</button>' +
            '<button class="btn btn--tinted btn--compact" type="button" data-test-webhook="login_lost">模拟登录丢失</button>' +
            '<button class="btn btn--tinted btn--compact" type="button" data-test-webhook="unreachable">模拟无法访问</button>' +
            '<button class="btn btn--tinted btn--compact" type="button" id="btn-test-heartbeat">发送心跳</button>' +
          '</div>' +
        '</div>' +
        '<div class="list-section-header">最近通知记录<small class="notify-count">最近 ' + items.length + ' 条（最多保留 100 条，只展示最近 60 条）</small></div>' +
        '<div class="list" role="list">' + rows + '</div>' +
      '</div>';
    bindNotify();
  }

  async function loadNotify() {
    if (state.notifyLoading) return;
    state.notifyLoading = true;
    renderNotify();
    try {
      const [settings, notifs] = await Promise.all([api('api/settings'), api('api/notifications')]);
      state.settings = settings;
      state.settingsLoaded = true;
      state.notifications = notifs.items || [];
      state.notifyLoaded = true;
    } catch (err) {
      toast(err.message || '加载通知配置失败', 'bad');
      if (!state.settings) state.notifyLoaded = true;
    } finally {
      state.notifyLoading = false;
      if (state.tab === 'notify') renderNotify();
    }
  }

  function readNotifyForm() {
    const body = {};
    const val = (id) => { const n = document.getElementById(id); return n ? n.value : null; };
    const num = (id, label) => {
      const v = val(id);
      if (v === null) return undefined;
      const n = Number(v);
      if (!Number.isFinite(n) || String(v).trim() === '') throw new Error(label + ' 应为数字');
      return n;
    };
    if (val('set-notify-cooldown') !== null) body.notify_cooldown_hours = num('set-notify-cooldown', '告警冷却时间');
    if (val('set-heartbeat-interval') !== null) body.heartbeat_interval_min = num('set-heartbeat-interval', '心跳间隔');
    const wh = val('set-webhook-url');
    if (wh && wh.trim()) body.webhook_url = wh.trim();
    const ws = val('set-webhook-special');
    if (ws && ws.trim()) body.webhook_special_url = ws.trim();
    $$('.switch[data-notify-setting]', $('#view')).forEach((sw) => {
      body[sw.getAttribute('data-notify-setting')] = sw.getAttribute('aria-checked') === 'true';
    });
    return body;
  }

  async function saveNotify() {
    if (state.notifySaving) return;
    let body;
    try { body = readNotifyForm(); } catch (err) { toast(err.message, 'bad'); return; }
    state.notifySaving = true;
    const save = $('#btn-notify-save');
    if (save) { save.disabled = true; save.innerHTML = '<span class="spinner" aria-hidden="true"></span>保存中…'; }
    try {
      const data = await api('api/settings', { method: 'POST', body: body });
      state.settings = data;
      state.notifySaving = false;
      toast(data.message || '通知配置已保存', 'ok');
      await loadOverview(true);
      renderNotify();
    } catch (err) {
      state.notifySaving = false;
      toast(err.message || '保存通知配置失败', 'bad');
      renderNotify();
    }
  }

  function bindNotify() {
    const view = $('#view');
    $$('.switch[data-notify-setting]', view).forEach((sw) => sw.addEventListener('click', () => {
      const on = sw.getAttribute('aria-checked') === 'true';
      sw.setAttribute('aria-checked', on ? 'false' : 'true');
    }));
    const save = $('#btn-notify-save');
    if (save) save.addEventListener('click', saveNotify);
    const clearWebhook = $('#btn-clear-webhook');
    if (clearWebhook) clearWebhook.addEventListener('click', () => clearWebhookUrl('webhook_url'));
    const clearSpecial = $('#btn-clear-webhook-special');
    if (clearSpecial) clearSpecial.addEventListener('click', () => clearWebhookUrl('webhook_special_url'));
    $$('[data-test-webhook]', view).forEach((btn) => btn.addEventListener('click', () => testWebhook(btn.getAttribute('data-test-webhook'), btn)));
    const hb = $('#btn-test-heartbeat');
    if (hb) hb.addEventListener('click', () => testHeartbeat(hb));
    const refresh = $('#btn-notify-refresh');
    if (refresh) refresh.addEventListener('click', () => loadNotify());
  }

  // ---------------------------------------------------------------------
  // Agent API 高权限 Key
  // ---------------------------------------------------------------------
  function agentApiBase(srv) {
    let host = (srv && srv.host) ? String(srv.host) : '0.0.0.0';
    const port = (srv && srv.port) ? srv.port : 8641;
    if (host === '0.0.0.0' || host === '::' || host === '') host = location.hostname || 'NAS-IP';
    return 'http://' + host + ':' + port;
  }

  function agentPanelHtml() {
    const ak = state.agentKeys;
    const hidden = state.settingsCat === 'agent' ? '' : ' hidden';
    if (!ak) {
      return '<div class="settings-panel" data-panel="agent"' + hidden + '>' +
        '<div class="list-section-header">Agent API 高权限密钥</div>' +
        '<div class="settings-loading"><span class="spinner" aria-hidden="true"></span> 正在读取 Agent Key 信息…</div>' +
      '</div>';
    }
    const keys = ak.keys || [];
    const srv = ak.server || { running: false, host: '0.0.0.0', port: ak.default_port || 8641, error: '' };
    const ttlMin = ak.min_ttl_minutes || 1, ttlMax = ak.max_ttl_minutes || 1440, ttlDefault = ak.default_ttl_minutes || 60;
    const base = state.agentKeyBase || agentApiBase(srv);
    let plain = '';
    if (state.agentKeyPlain) {
      const token = state.agentKeyPlain;
      plain =
        '<div class="list agent-key-plain">' +
          '<div class="import-block">' +
            '<p class="agent-key-plain-title">新 Key 明文只显示这一次，请立即复制保存（刷新或离开页面后不再显示）</p>' +
            '<code class="code-inline agent-key-code" id="agent-key-plain-text">' + esc(token) + '</code>' +
            '<div class="import-row">' +
              '<button type="button" class="btn btn--tinted btn--compact" id="btn-agent-copy">复制 Key</button>' +
              '<button type="button" class="btn btn--plain btn--compact" id="btn-agent-hide">我已保存，隐藏</button>' +
            '</div>' +
            '<p class="form-hint">API 地址：' + esc(base) + '/api/agent</p>' +
            '<code class="code-inline agent-key-code">curl -H "Authorization: Bearer ' + esc(token.slice(0, 12)) + '…" ' + esc(base) + '/api/agent/status</code>' +
          '</div>' +
        '</div>';
    }
    const keyRows = keys.length ? keys.map((k) => {
      const active = k.status === 'active';
      const stText = active ? '有效' : (k.status === 'expired' ? '已过期' : '已吊销');
      const cls = active ? 'is-ok' : (k.status === 'expired' ? 'is-warn' : 'is-muted');
      let sub = '前缀 ' + (k.prefix || '—') + ' · 有效期 ' + (k.ttl_minutes || '—') + ' 分钟 · 到期 ' + fmtDateTime(k.expires_at);
      if (active) sub += '（剩余 ' + formatRemaining(k.remaining_sec) + '）';
      sub += k.last_used_at ? (' · 最近使用 ' + fmtDateTime(k.last_used_at)) : ' · 尚未使用';
      const scopeText = (k.scope_labels && k.scope_labels.length) ? k.scope_labels.join(' + ') : (k.scopes || []).join(' + ');
      return '<div class="agent-key-row">' +
        '<div class="row-main">' +
          '<span class="row-title">' + esc(k.name || '未命名') + '</span>' +
          '<span class="row-sub">' + esc(sub) + '</span>' +
          '<span class="row-sub">权限：' + esc(scopeText || '—') + '</span>' +
        '</div>' +
        '<span class="badge ' + cls + '">' + stText + '</span>' +
        (active ? '<button type="button" class="btn btn--danger btn--compact" data-agent-revoke="' + esc(k.id) + '" data-agent-name="' + esc(k.name || '') + '">吊销</button>' : '') +
      '</div>';
    }).join('') : '<p class="form-hint agent-key-empty">暂无 Agent Key 记录。</p>';

    return '<div class="settings-panel" data-panel="agent"' + hidden + '>' +
      '<div class="list-section-header">Agent API 高权限密钥</div>' +
      '<div class="list">' +
        '<div class="import-block">' +
          '<p class="import-text">生成带有效期的高权限临时 Key，让 Agent 通过独立 API 实时读取运行状态、运行轨迹与每步截图、日志，并可触发立即执行（含试运行）、检测登录态、测试通知与切割日志。明文只显示一次，服务端只保存 SHA-256；到期或吊销后立即返回 401。</p>' +
          '<p class="form-hint">' + (srv.running
            ? ('Agent API 正在监听 ' + esc((srv.host || '0.0.0.0') + ':' + (srv.port || 8641)) + '（请求头 Authorization: Bearer &lt;Key&gt; 或 X-API-Key）。若从其他设备访问，请把地址中的 0.0.0.0 换成飞牛 NAS 的局域网 / Tailscale 地址；当前页面给出的示例地址：' + esc(base) + '/api/agent')
            : ('Agent API 尚未监听：生成第一个有效 Key 后会自动监听独立端口 ' + esc(srv.port || ak.default_port || 8641) + '；管理页面本身仍只走飞牛统一网关，不占页面端口。')) + '</p>' +
          (srv.error ? '<p class="agent-key-error">监听异常：' + esc(srv.error) + '</p>' : '') +
          '<p class="form-hint">常用接口：GET /api/agent/status · /journal/latest · /journal/file?run=&amp;name= · /logs · /notifications · POST /api/agent/actions/run-now（实时轮询建议 1–2 秒）。</p>' +
        '</div>' +
      '</div>' +
      plain +
      '<div class="list-section-header">生成新的 Key</div>' +
      '<div class="list">' +
        '<div class="form-row"><label class="form-label" for="agent-key-name">用途 / 调试人<small>会写入日志，用来区分是哪位 Agent 在调用</small></label>' +
          '<input class="field" id="agent-key-name" type="text" maxlength="60" placeholder="例如：调试免费抽奖 / Trae Agent" autocomplete="off"></div>' +
        '<div class="form-row"><label class="form-label" for="agent-key-ttl">有效期（分钟）<small>默认 ' + ttlDefault + ' 分钟，范围 ' + ttlMin + '–' + ttlMax + ' 分钟（最长 24 小时）；到期自动失效</small></label>' +
          '<input class="field" id="agent-key-ttl" type="number" min="' + ttlMin + '" max="' + ttlMax + '" step="1" value="' + ttlDefault + '" inputmode="numeric"></div>' +
        '<div class="form-static">' +
          '<span class="static-label">权限范围<small>高权限：读取全部监控数据 + 触发立即执行 / 试运行 / 登录检测 / 测试通知 / 心跳 / 切割日志；不能管理其他 Key</small></span>' +
          '<span class="static-value">读取 + 触发</span>' +
        '</div>' +
        '<div class="form-static">' +
          '<span class="static-label">已生成的 Key<small>' + (keys.length ? '共 ' + keys.length + ' 条记录（含已过期 / 已吊销）' : '暂无') + '</small></span>' +
          '<button type="button" class="btn btn--tinted btn--compact" id="btn-agent-create"' + (state.agentKeyBusy ? ' disabled' : '') + '>生成高权限 Key</button>' +
        '</div>' +
      '</div>' +
      (keys.length ? '<div class="list-section-header">Key 列表</div><div class="list agent-key-list">' + keyRows + '</div>' : '') +
      '<p class="form-hint">Key 保存在数据目录 agent_keys.json（只存 SHA-256 摘要）；Agent 调用时带 Authorization: Bearer jjk_… 或 X-API-Key。Agent API 默认监听 0.0.0.0:8641，可用环境变量 AGENT_API_HOST / AGENT_API_PORT 修改。</p>' +
    '</div>';
  }

  async function loadAgentKeys() {
    try {
      const data = await api('api/agent-keys');
      state.agentKeys = data;
      state.agentKeysLoaded = true;
    } catch (err) {
      state.agentKeys = { ok: false, keys: [], server: { running: false, error: err.message || '读取失败' } };
      state.agentKeysLoaded = true;
      toast(err.message || '加载 Agent Key 信息失败', 'bad');
    }
    if (state.tab === 'settings' && state.settingsLoaded) renderSettings();
  }

  function bindAgentKeys() {
    const createBtn = $('#btn-agent-create');
    if (createBtn) createBtn.addEventListener('click', () => createAgentKey(createBtn));
    const copyBtn = $('#btn-agent-copy');
    if (copyBtn) copyBtn.addEventListener('click', () => copyText(state.agentKeyPlain || '', copyBtn));
    const hideBtn = $('#btn-agent-hide');
    if (hideBtn) hideBtn.addEventListener('click', () => { state.agentKeyPlain = ''; renderSettings(); });
    $$('[data-agent-revoke]', $('#view')).forEach((btn) => btn.addEventListener('click', () => {
      if (btn.dataset.armed !== '1') {
        btn.dataset.armed = '1';
        btn.textContent = '确认吊销';
        toast('再次点击将吊销「' + (btn.dataset.agentName || '') + '」的 Key', 'info');
        setTimeout(() => { if (btn && btn.dataset.armed === '1') { btn.dataset.armed = ''; btn.textContent = '吊销'; } }, 4000);
        return;
      }
      revokeAgentKey(btn, btn.dataset.agentRevoke, btn.dataset.agentName || '');
    }));
  }

  async function createAgentKey(btn) {
    if (state.agentKeyBusy) return;
    const nameInput = $('#agent-key-name');
    const ttlInput = $('#agent-key-ttl');
    const ak = state.agentKeys || {};
    const ttlMin = ak.min_ttl_minutes || 1, ttlMax = ak.max_ttl_minutes || 1440;
    const name = nameInput ? (nameInput.value || '').trim() : '';
    if (!name) { toast('请填写用途 / 调试人名称', 'bad'); if (nameInput) nameInput.focus(); return; }
    const ttl = parseInt(ttlInput ? ttlInput.value : '', 10);
    if (isNaN(ttl) || ttl < ttlMin || ttl > ttlMax) {
      toast('有效期应为 ' + ttlMin + '–' + ttlMax + ' 分钟的整数', 'bad');
      if (ttlInput) ttlInput.focus();
      return;
    }
    state.agentKeyBusy = true;
    if (btn) { btn.disabled = true; btn.textContent = '生成中…'; }
    try {
      const res = await api('api/agent-keys', { method: 'POST', body: { name: name, ttl_minutes: ttl } });
      state.agentKeyPlain = res.key || '';
      state.agentKeyBase = agentApiBase(res.server || (state.agentKeys && state.agentKeys.server) || {});
      state.agentKeys = Object.assign({}, state.agentKeys || {}, {
        keys: res.keys || [],
        server: res.server || (state.agentKeys && state.agentKeys.server) || {}
      });
      state.agentKeyBusy = false;
      toast(res.message || '已生成高权限 Key', 'ok');
      renderSettings();
      const plain = $('.agent-key-plain');
      if (plain && plain.scrollIntoView) plain.scrollIntoView({ block: 'nearest' });
    } catch (err) {
      state.agentKeyBusy = false;
      toast(err.message || '生成 Key 失败', 'bad');
      renderSettings();
    }
  }

  async function revokeAgentKey(btn, id, name) {
    if (!id) return;
    if (btn) btn.disabled = true;
    try {
      const res = await api('api/agent-keys/revoke', { method: 'POST', body: { id: id } });
      state.agentKeys = Object.assign({}, state.agentKeys || {}, {
        keys: res.keys || [],
        server: res.server || (state.agentKeys && state.agentKeys.server) || {}
      });
      toast('已吊销「' + (name || '') + '」的 Key；如它在页面里显示过，请同时刷新', 'ok');
      renderSettings();
    } catch (err) {
      if (btn) btn.disabled = false;
      toast(err.message || '吊销失败', 'bad');
    }
  }

  // ---------------------------------------------------------------------
  // 页面切换 / 启动
  // ---------------------------------------------------------------------
  function switchTab(tab) {
    if (TABS.indexOf(tab) < 0) tab = 'today';
    if (state.tab === tab && tab !== 'settings' && tab !== 'logs') {
      // 重复点击：刷新当前页
    }
    state.tab = tab;
    clearTimers();
    if (tab === 'history') { state.historyLoaded = false; }
    if (tab === 'logs') { state.logsMobileDetail = false; }
    if (tab === 'notify') { state.notifyLoaded = false; }
    if (tab === 'settings') { state.settingsLoaded = false; state.settingsMobileDetail = false; state.agentKeys = null; state.agentKeysLoaded = false; }
    updateNav();
    renderToolbar();
    if (tab === 'today') {
      setPageSub((state.overview && state.overview.today_date) ? (state.overview.today_date + ' · 自动签到 + 签到后免费抽奖') : '自动签到 + 签到后免费抽奖');
      renderToday();
      loadOverview(false);
      addInterval(() => { if (!document.hidden) loadOverview(true); }, 3000);
    } else if (tab === 'history') {
      setPageSub(TAB_SUBS.history);
      renderHistory();
      loadHistory();
    } else if (tab === 'logs') {
      setPageSub(TAB_SUBS.logs);
      if (!state.logsLoaded) {
        $('#view').innerHTML = '<div class="settings-loading"><span class="spinner" aria-hidden="true"></span> 正在读取日志…</div>';
        Promise.all([loadLogsData(), loadJournalRuns()]).then(() => {
          renderLogs();
          if (state.logsMode === 'journal' && isWide() && !state.journalSelected && state.journalRuns.length) {
            state.journalSelected = state.journalRuns[0].run_id;
            loadJournalRun(state.journalSelected, true);
          }
        });
      } else {
        renderLogs();
        if (state.logsMode === 'journal' && isWide() && !state.journalSelected && state.journalRuns.length) {
          state.journalSelected = state.journalRuns[0].run_id;
          loadJournalRun(state.journalSelected, true);
        }
        if (state.logsMode === 'raw' && state.logsSelected === 'current') refreshRawTerminal(true);
      }
      startLogsPolling();
    } else if (tab === 'notify') {
      setPageSub(TAB_SUBS.notify);
      if (!state.overview) loadOverview(true);
      renderNotify();
      loadNotify();
    } else if (tab === 'settings') {
      setPageSub(TAB_SUBS.settings);
      if (!state.overview) loadOverview(true);
      if (!state.settingsLoaded) {
        $('#view').innerHTML = '<div class="settings-loading"><span class="spinner" aria-hidden="true"></span> 正在读取设置…</div>';
      }
      loadSettings();
      loadAgentKeys();
    }
    // 滚动回页面顶部
    window.scrollTo({ top: 0, behavior: 'auto' });
  }

  function init() {
    initShotViewer();
    $$('[data-tab]').forEach((btn) => btn.addEventListener('click', () => switchTab(btn.getAttribute('data-tab'))));
    const more = $('#disclaimer-more');
    if (more) more.addEventListener('click', () => { state.settingsCat = 'disclaimer'; state.settingsMobileDetail = true; switchTab('settings'); });
    const hashParts = (location.hash || '').replace(/^#\/?/, '').split('/');
    const hash = hashParts[0] || '';
    const initial = TABS.indexOf(hash) >= 0 ? hash : 'today';
    if (initial === 'logs') {
      state.tab = 'logs';
      state.logsMode = hashParts[1] === 'raw' ? 'raw' : 'journal';
      state.logsSelected = 'current';
    }
    updateNav();
    renderToolbar();
    if (initial === 'today') {
      setPageSub('自动签到 + 签到后免费抽奖');
      renderToday();
      loadOverview(false);
    }
    switchTab(initial);
    window.addEventListener('hashchange', () => {
      const parts = (location.hash || '').replace(/^#\/?/, '').split('/');
      const tab = parts[0];
      if (TABS.indexOf(tab) < 0) return;
      if (tab === 'logs' && (parts[1] === 'raw' || parts[1] === 'journal')) state.logsMode = parts[1];
      switchTab(tab);
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();