/* 每日待办 · 前端交互（原生 JavaScript，无外部依赖）
 * 契约来源：docs/design/02-api-contract.md §3（任务接口）、§4（提醒接口）、§5（提醒流程）
 * 已实现：FR-001（列表渲染、新增、编辑、删除）、FR-002（完成状态勾选与恢复）、
 *         FR-003（一次性提醒：页内横幅 + 浏览器通知 + 服务端 ack 去重）。
 */
(function () {
  'use strict';

  var API = '/api/tasks';
  var REMINDERS_DUE = '/api/reminders/due';
  var CONSUME_EXPIRED = '/api/reminders/consume-expired';

  /* 轮询间隔：可被测试通过 window.__TODO_CONFIG__.reminderPollMs 覆盖（契约 §5）。 */
  var DEFAULT_REMINDER_POLL_MS = 5000;
  var REMINDER_POLL_MS = (function () {
    var cfg = (typeof window !== 'undefined' && window.__TODO_CONFIG__) || {};
    var value = Number(cfg.reminderPollMs);
    return value > 0 ? value : DEFAULT_REMINDER_POLL_MS;
  })();

  var state = {
    tasks: [],
    editingId: null,
    /* 本页已展示过的提醒任务 id（仅用于避免同一页面内重复渲染横幅；
     * 真正的「一次性」由服务端 reminded_at 裁决）。 */
    shownReminders: {},
    bannerTimer: null
  };

  var els = {};

  function $(id) { return document.getElementById(id); }

  /* ---------------- HTTP 封装 ---------------- */
  function request(method, url, body) {
    var options = { method: method, headers: {} };
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    return fetch(url, options).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (payload) {
        if (!res.ok || !payload || payload.ok !== true) {
          var message = (payload && payload.error && payload.error.message) || '操作失败，请重试';
          var err = new Error(message);
          err.code = payload && payload.error && payload.error.code;
          err.status = res.status;
          throw err;
        }
        return payload.data;
      });
    });
  }

  /* ---------------- 渲染 ---------------- */
  function formatRemind(remindAt) {
    if (!remindAt) { return ''; }
    return remindAt.replace('T', ' ');
  }

  function renderTask(task) {
    var li = document.createElement('li');
    li.className = 'task-item' + (task.completed ? ' done' : '');
    li.dataset.id = String(task.id);

    var checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.className = 'task-checkbox';
    checkbox.checked = !!task.completed;
    checkbox.setAttribute('aria-label', '标记完成：' + task.title);
    checkbox.addEventListener('change', function () {
      toggleCompleted(task, checkbox.checked, checkbox);
    });

    var body = document.createElement('div');
    body.className = 'task-body';

    var title = document.createElement('div');
    title.className = 'task-title';
    title.textContent = task.title;
    body.appendChild(title);

    var status = document.createElement('span');
    status.className = 'task-status';
    status.textContent = task.completed ? '已完成' : '未完成';
    body.appendChild(status);

    if (task.note) {
      var note = document.createElement('div');
      note.className = 'task-note';
      note.textContent = task.note;
      body.appendChild(note);
    }

    var meta = document.createElement('div');
    meta.className = 'task-meta';
    meta.textContent = task.remind_at
      ? '提醒时间：' + formatRemind(task.remind_at)
      : '未设置提醒';
    body.appendChild(meta);

    var actions = document.createElement('div');
    actions.className = 'task-actions';

    var editBtn = document.createElement('button');
    editBtn.type = 'button';
    editBtn.textContent = '编辑';
    editBtn.addEventListener('click', function () { startEdit(task); });

    var delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'danger';
    delBtn.textContent = '删除';
    delBtn.addEventListener('click', function () { removeTask(task); });

    actions.appendChild(editBtn);
    actions.appendChild(delBtn);

    li.appendChild(checkbox);
    li.appendChild(body);
    li.appendChild(actions);
    return li;
  }

  function render() {
    while (els.list.firstChild) {
      els.list.removeChild(els.list.firstChild);
    }
    state.tasks.forEach(function (task) {
      els.list.appendChild(renderTask(task));
    });
    els.empty.hidden = state.tasks.length > 0;
  }

  /* ---------------- 数据加载 ---------------- */
  function loadTasks() {
    return request('GET', API).then(function (tasks) {
      state.tasks = tasks || [];
      render();
    }).catch(function (err) {
      showError(err.message);
    });
  }

  /* ---------------- 表单 ---------------- */
  function showError(message) {
    els.formError.textContent = message || '';
    els.formError.hidden = !message;
  }

  function readForm() {
    return {
      title: els.title.value,
      note: els.note.value,
      remind_at: els.remindAt.value ? els.remindAt.value : null
    };
  }

  function resetForm() {
    els.form.reset();
    state.editingId = null;
    els.submit.textContent = '添加任务';
    els.cancelEdit.hidden = true;
    showError('');
  }

  function startEdit(task) {
    state.editingId = task.id;
    els.title.value = task.title;
    els.note.value = task.note || '';
    els.remindAt.value = task.remind_at || '';
    els.submit.textContent = '保存修改';
    els.cancelEdit.hidden = false;
    showError('');
    els.title.focus();
  }

  function submitForm(event) {
    event.preventDefault();
    var payload = readForm();
    var promise = state.editingId === null
      ? request('POST', API, payload)
      : request('PUT', API + '/' + state.editingId, payload);

    promise.then(function () {
      resetForm();
      return loadTasks();
    }).catch(function (err) {
      showError(err.message);
      if (err.status === 404) { resetForm(); loadTasks(); }
    });
  }

  /* ---------------- 完成状态（FR-002） ----------------
   * 勾选 → PATCH /api/tasks/<id>/completion {completed:true} → 回读列表刷新
   * 再次点击 → {completed:false} 恢复未完成
   * 服务端为唯一权威：请求失败时回读列表，把复选框还原为真实状态。
   */
  function toggleCompleted(task, completed, checkbox) {
    if (checkbox) { checkbox.disabled = true; }
    request('PATCH', API + '/' + task.id + '/completion', { completed: completed })
      .then(function () {
        showError('');
        return loadTasks();
      })
      .catch(function (err) {
        showError(err.message);
        return loadTasks();
      });
  }

  /* ---------------- 提醒（FR-003） ----------------
   * 流程（docs/design/02-api-contract.md §5）：
   *   页面加载 → consume-expired（静默消费过期提醒，不补发）
   *            → 请求通知权限 → 每 5 秒 GET /api/reminders/due
   *   到点任务 → 页内横幅 + 任务行高亮 → 浏览器通知（若已授权）→ remind-ack
   * 页面关闭时没有轮询，因此不会触发；重新打开时过期提醒已被静默消费。
   */
  function requestNotificationPermission() {
    try {
      if (typeof Notification === 'undefined') { return; }
      if (Notification.permission === 'default' && typeof Notification.requestPermission === 'function') {
        var result = Notification.requestPermission();
        if (result && typeof result.catch === 'function') { result.catch(function () {}); }
      }
    } catch (err) {
      /* 浏览器不支持或被禁用时静默降级为仅页内提醒 */
    }
  }

  function showBanner(text) {
    if (!els.banner) { return; }
    els.banner.textContent = text;
    els.banner.hidden = false;
    if (state.bannerTimer) { clearTimeout(state.bannerTimer); }
    state.bannerTimer = setTimeout(function () {
      els.banner.hidden = true;
      els.banner.textContent = '';
      state.bannerTimer = null;
    }, 15000);
  }

  function highlightTask(taskId) {
    if (!els.list) { return; }
    var nodes = els.list.querySelectorAll('.task-item');
    for (var i = 0; i < nodes.length; i++) {
      if (nodes[i].dataset.id === String(taskId)) {
        nodes[i].classList.add('reminding');
      }
    }
  }

  function notifyBrowser(reminder) {
    try {
      if (typeof Notification === 'undefined') { return; }
      if (Notification.permission !== 'granted') { return; }
      new Notification('提醒：' + reminder.title, { body: reminder.note || '' });
    } catch (err) {
      /* 通知失败不影响页内提醒 */
    }
  }

  function fireReminder(reminder) {
    var key = String(reminder.id);
    if (state.shownReminders[key]) { return; }
    state.shownReminders[key] = true;

    showBanner('提醒：' + reminder.title);
    highlightTask(reminder.id);
    notifyBrowser(reminder);

    /* 展示之后立刻 ack：服务端 reminded_at 保证同一次提醒不重复触发 */
    request('POST', API + '/' + reminder.id + '/remind-ack', {}).catch(function () {
      /* ack 失败时允许下一轮轮询重试（服务端仍为唯一权威） */
      delete state.shownReminders[key];
    });
  }

  function pollReminders() {
    return request('GET', REMINDERS_DUE).then(function (reminders) {
      (reminders || []).forEach(fireReminder);
    }).catch(function () {
      /* 轮询失败静默忽略，下一轮重试 */
    });
  }

  function startReminderPolling() {
    pollReminders();
    setInterval(pollReminders, REMINDER_POLL_MS);
  }

  /* ---------------- 删除 ---------------- */
  function removeTask(task) {
    request('DELETE', API + '/' + task.id).then(function () {
      if (state.editingId === task.id) { resetForm(); }
      return loadTasks();
    }).catch(function (err) {
      showError(err.message);
      loadTasks();
    });
  }

  /* ---------------- 启动 ---------------- */
  function init() {
    els.list = $('task-list');
    els.empty = $('list-empty');
    els.form = $('task-form');
    els.title = $('title');
    els.note = $('note');
    els.remindAt = $('remind_at');
    els.submit = els.form.querySelector('button[type="submit"]');
    els.cancelEdit = $('cancel-edit');
    els.formError = $('form-error');
    els.banner = $('reminder-banner');

    els.form.addEventListener('submit', submitForm);
    els.cancelEdit.addEventListener('click', resetForm);

    /* 1. 先静默消费过期提醒（关闭页面期间到点的提醒不补发），
     * 2. 再渲染列表，
     * 3. 请求通知权限，
     * 4. 启动轮询。 */
    request('POST', CONSUME_EXPIRED, {})
      .catch(function () { /* 消费失败不阻塞页面 */ })
      .then(function () { return loadTasks(); })
      .then(function () {
        requestNotificationPermission();
        startReminderPolling();
      });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
