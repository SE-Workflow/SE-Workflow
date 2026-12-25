/* 提醒逻辑行为测试夹具（Node.js，无外部依赖）。
 *
 * 目的：在真实执行 static/app.js 的前提下，验证 FR-003 的「页面打开时到点只触发
 * 一次页内提醒并尝试浏览器通知」与「重新打开不补发过期提醒」。
 *
 * 做法：用最小 DOM 桩 + 内存版服务端（复刻 docs/design/02-api-contract.md §4 语义）
 * 驱动 app.js，然后断言横幅文案、通知调用次数、ack 调用次数。
 *
 * 用法：node tests/js/reminder_harness.js   （由 tests/test_reminder_frontend.py 调用）
 */

'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const APP_JS = path.join(__dirname, '..', '..', 'static', 'app.js');
const SOURCE = fs.readFileSync(APP_JS, 'utf8');

/* ------------------------------------------------------------------ *
 * 最小 DOM 桩
 * ------------------------------------------------------------------ */
class ClassList {
  constructor(el) { this.el = el; this.set = new Set(); }
  add(name) { this.set.add(name); this.el.className = Array.from(this.set).join(' '); }
  remove(name) { this.set.delete(name); this.el.className = Array.from(this.set).join(' '); }
  contains(name) { return this.set.has(name); }
}

class Element {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.dataset = {};
    this.attributes = {};
    this.listeners = {};
    this.classList = new ClassList(this);
    this._className = '';
    this.textContent = '';
    this.hidden = false;
    this.value = '';
    this.checked = false;
    this.disabled = false;
    this.type = '';
  }
  get className() { return this._className; }
  set className(value) {
    this._className = value;
    this.classList.set = new Set(String(value).split(/\s+/).filter(Boolean));
  }
  get firstChild() { return this.children[0] || null; }
  appendChild(child) { child.parentNode = this; this.children.push(child); return child; }
  removeChild(child) {
    const i = this.children.indexOf(child);
    if (i >= 0) { this.children.splice(i, 1); child.parentNode = null; }
    return child;
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name]; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  dispatch(type, event) {
    (this.listeners[type] || []).forEach((fn) => fn(event || { preventDefault() {} }));
  }
  focus() {}
  reset() {}
  querySelector(selector) {
    const all = this.querySelectorAll(selector);
    return all[0] || null;
  }
  querySelectorAll(selector) {
    const out = [];
    const match = (el) => {
      if (selector.startsWith('.')) { return el.classList.contains(selector.slice(1)); }
      const m = /^(\w+)\[type="(\w+)"\]$/.exec(selector);
      if (m) { return el.tagName === m[1].toUpperCase() && el.type === m[2]; }
      return el.tagName === selector.toUpperCase();
    };
    const walk = (el) => {
      el.children.forEach((child) => {
        if (match(child)) { out.push(child); }
        walk(child);
      });
    };
    walk(this);
    return out;
  }
}

/* ------------------------------------------------------------------ *
 * 内存版服务端（复刻契约 §4 语义）
 * ------------------------------------------------------------------ */
function createServer(initialTasks) {
  const tasks = initialTasks.map((t) => Object.assign({ reminded_at: null, completed: false, note: '' }, t));
  const calls = [];
  let nextId = 1000;

  function nowMinute() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
  }
  function nowStamp() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }
  const json = (data, status) => ({
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(data),
  });

  function handle(method, url, body) {
    calls.push({ method, url, body });
    const now = nowMinute();

    if (method === 'GET' && url === '/api/tasks') {
      return json({ ok: true, data: tasks.map((t) => Object.assign({}, t)) }, 200);
    }
    if (method === 'POST' && url === '/api/reminders/consume-expired') {
      let consumed = 0;
      tasks.forEach((t) => {
        if (t.remind_at && !t.reminded_at && t.remind_at <= now) { t.reminded_at = nowStamp(); consumed += 1; }
      });
      return json({ ok: true, data: { consumed } }, 200);
    }
    if (method === 'GET' && url === '/api/reminders/due') {
      const due = tasks
        .filter((t) => t.remind_at && !t.reminded_at && !t.completed && t.remind_at <= now)
        .sort((a, b) => (a.remind_at < b.remind_at ? -1 : a.remind_at > b.remind_at ? 1 : a.id - b.id))
        .map((t) => ({ id: t.id, title: t.title, note: t.note, remind_at: t.remind_at }));
      return json({ ok: true, data: due }, 200);
    }
    const ack = /^\/api\/tasks\/(\d+)\/remind-ack$/.exec(url);
    if (method === 'POST' && ack) {
      const task = tasks.find((t) => t.id === Number(ack[1]));
      if (!task) { return json({ ok: false, error: { code: 'NOT_FOUND', message: '任务不存在' } }, 404); }
      if (!task.reminded_at) { task.reminded_at = nowStamp(); }
      return json({ ok: true, data: Object.assign({}, task) }, 200);
    }
    if (method === 'POST' && url === '/api/tasks') {
      const task = {
        id: nextId++, title: body.title, note: body.note || '', remind_at: body.remind_at || null,
        completed: false, reminded_at: null,
      };
      tasks.push(task);
      return json({ ok: true, data: Object.assign({}, task) }, 201);
    }
    return json({ ok: false, error: { code: 'NOT_FOUND', message: '接口不存在' } }, 404);
  }

  return { tasks, calls, handle };
}

/* ------------------------------------------------------------------ *
 * 运行 app.js
 * ------------------------------------------------------------------ */
function boot({ tasks, pollMs = 20, notificationPermission = 'granted', withNotification = true,
  consumeExpired = true }) {
  const server = createServer(tasks);
  const notifications = [];
  const timers = [];
  const intervals = [];

  const ids = ['reminder-banner', 'task-list', 'list-empty', 'task-form', 'title', 'note',
    'remind_at', 'cancel-edit', 'form-error'];
  const byId = {};
  ids.forEach((id) => { byId[id] = new Element(id === 'task-list' ? 'ul' : 'div'); });
  byId['task-form'].appendChild(Object.assign(new Element('button'), { type: 'submit' }));
  byId['reminder-banner'].hidden = true;

  const document = {
    readyState: 'complete',
    hidden: false,
    getElementById: (id) => byId[id] || null,
    createElement: (tag) => new Element(tag),
    addEventListener: () => {},
  };

  function Notification(title, options) {
    notifications.push({ title, options: options || {} });
  }
  Notification.permission = notificationPermission;
  Notification.requestPermission = () => Promise.resolve(notificationPermission);

  const window = { __TODO_CONFIG__: { reminderPollMs: pollMs } };
  const sandbox = {
    window,
    document,
    Notification: withNotification ? Notification : undefined,
    fetch: (url, options) => {
      const method = (options && options.method) || 'GET';
      const body = options && options.body ? JSON.parse(options.body) : undefined;
      /* consumeExpired=false 用于模拟「页面一直开着」：跳过页面加载时的静默消费，
       * 以便验证到点提醒的触发路径（真实页面加载时过期提醒会被静默消费，不补发）。 */
      if (!consumeExpired && url === '/api/reminders/consume-expired') {
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true, data: { consumed: 0 } }) });
      }
      return Promise.resolve(server.handle(method, url, body));
    },
    setTimeout: (fn, ms) => { const id = timers.length; timers.push({ fn, ms }); return id; },
    clearTimeout: () => {},
    setInterval: (fn, ms) => { intervals.push({ fn, ms }); return intervals.length; },
    clearInterval: () => {},
    console,
  };
  sandbox.globalThis = sandbox;

  vm.createContext(sandbox);
  vm.runInContext(SOURCE, sandbox, { filename: 'static/app.js' });

  return { server, notifications, timers, intervals, byId, sandbox };
}

const flush = () => new Promise((resolve) => setImmediate(resolve));
async function settle(rounds = 12) {
  for (let i = 0; i < rounds; i += 1) { await flush(); }
}

/* ------------------------------------------------------------------ *
 * 断言
 * ------------------------------------------------------------------ */
const results = [];
function check(name, condition, detail) {
  results.push({ name, ok: !!condition, detail: detail === undefined ? '' : String(detail) });
}

function pastMinute(minutesAgo) {
  const d = new Date(Date.now() - minutesAgo * 60000);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}
function futureMinute(minutesAhead) {
  return pastMinute(-minutesAhead);
}

async function main() {
  /* 场景 1：页面保持打开时到点 → 只触发一次页内提醒 + 一次浏览器通知 + 一次 ack
   * （consumeExpired=false 模拟页面一直开着：提醒在页面打开期间到点） */
  {
    const env = boot({
      tasks: [{ id: 1, title: '写周报', note: '周五前提交', remind_at: pastMinute(1) }],
      consumeExpired: false,
    });
    await settle();
    const banner = env.byId['reminder-banner'];
    check('S1 页内横幅显示中文提醒文案', banner.hidden === false && banner.textContent === '提醒：写周报',
      `hidden=${banner.hidden} text=${banner.textContent}`);
    check('S1 浏览器通知被调用一次', env.notifications.length === 1, `count=${env.notifications.length}`);
    check('S1 通知标题与正文正确',
      env.notifications[0] && env.notifications[0].title === '提醒：写周报'
        && env.notifications[0].options.body === '周五前提交',
      JSON.stringify(env.notifications[0] || null));
    const acks = env.server.calls.filter((c) => /remind-ack$/.test(c.url));
    check('S1 remind-ack 只调用一次', acks.length === 1, `count=${acks.length}`);
    check('S1 服务端 reminded_at 已写入', !!env.server.tasks[0].reminded_at, env.server.tasks[0].reminded_at);

    /* 再跑 3 轮轮询：不得重复触发 */
    for (let i = 0; i < 3; i += 1) { env.intervals[0].fn(); await settle(); }
    check('S1 多轮轮询后通知仍只触发一次', env.notifications.length === 1, `count=${env.notifications.length}`);
    check('S1 多轮轮询后 ack 仍只调用一次',
      env.server.calls.filter((c) => /remind-ack$/.test(c.url)).length === 1);
    check('S1 轮询间隔取自 __TODO_CONFIG__', env.intervals[0] && env.intervals[0].ms === 20,
      env.intervals[0] && env.intervals[0].ms);
  }

  /* 场景 2：未到点不触发 */
  {
    const env = boot({
      tasks: [{ id: 2, title: '未来任务', note: '', remind_at: futureMinute(30) }],
      consumeExpired: false,
    });
    await settle();
    check('S2 未到点不弹横幅', env.byId['reminder-banner'].hidden === true);
    check('S2 未到点不发通知', env.notifications.length === 0, `count=${env.notifications.length}`);
    check('S2 未到点不 ack', env.server.calls.filter((c) => /remind-ack$/.test(c.url)).length === 0);
  }

  /* 场景 3：关闭页面期间到点 → 重新打开不补发 */
  {
    const env = boot({ tasks: [{ id: 3, title: '过期任务', note: '', remind_at: pastMinute(180) }] });
    await settle();
    const consumed = env.server.calls.filter((c) => c.url === '/api/reminders/consume-expired');
    check('S3 页面加载先调用 consume-expired', consumed.length === 1, `count=${consumed.length}`);
    check('S3 过期提醒不弹横幅', env.byId['reminder-banner'].hidden === true,
      env.byId['reminder-banner'].textContent);
    check('S3 过期提醒不发通知', env.notifications.length === 0, `count=${env.notifications.length}`);
    check('S3 过期提醒被静默消费', !!env.server.tasks[0].reminded_at, env.server.tasks[0].reminded_at);
    check('S3 未对过期提醒 ack', env.server.calls.filter((c) => /remind-ack$/.test(c.url)).length === 0);
  }

  /* 场景 4：浏览器不支持 Notification → 静默降级为仅页内提醒 */
  {
    const env = boot({
      tasks: [{ id: 4, title: '无通知权限', note: '', remind_at: pastMinute(1) }],
      withNotification: false,
      consumeExpired: false,
    });
    await settle();
    check('S4 无 Notification 时仍显示页内横幅',
      env.byId['reminder-banner'].hidden === false
        && env.byId['reminder-banner'].textContent === '提醒：无通知权限');
    check('S4 无 Notification 时不抛错且已 ack',
      env.server.calls.filter((c) => /remind-ack$/.test(c.url)).length === 1);
  }

  /* 场景 5：通知权限未授予 → 只做页内提醒，不调用 Notification */
  {
    const env = boot({
      tasks: [{ id: 5, title: '权限被拒', note: '', remind_at: pastMinute(1) }],
      notificationPermission: 'denied',
      consumeExpired: false,
    });
    await settle();
    check('S5 权限被拒时不发通知', env.notifications.length === 0, `count=${env.notifications.length}`);
    check('S5 权限被拒时仍有页内提醒', env.byId['reminder-banner'].hidden === false);
  }

  /* 场景 6：已完成任务到点不提醒 */
  {
    const env = boot({
      tasks: [{ id: 6, title: '已完成任务', note: '', remind_at: pastMinute(1), completed: true }],
    });
    await settle();
    check('S6 已完成任务不弹横幅', env.byId['reminder-banner'].hidden === true);
    check('S6 已完成任务不发通知', env.notifications.length === 0, `count=${env.notifications.length}`);
  }

  /* 场景 7：任务行高亮 */
  {
    const env = boot({
      tasks: [{ id: 7, title: '高亮任务', note: '', remind_at: pastMinute(1) }],
      consumeExpired: false,
    });
    await settle();
    const items = env.byId['task-list'].querySelectorAll('.task-item');
    const hit = items.filter((el) => el.classList.contains('reminding'));
    check('S7 到点任务行被高亮', hit.length === 1 && hit[0].dataset.id === '7',
      `hit=${hit.length}`);
  }

  const failed = results.filter((r) => !r.ok);
  results.forEach((r) => {
    console.log(`${r.ok ? 'PASS' : 'FAIL'} | ${r.name}${r.detail ? ' | ' + r.detail : ''}`);
  });
  console.log(`\n共 ${results.length} 项断言，失败 ${failed.length} 项`);
  process.exit(failed.length === 0 ? 0 : 1);
}

main().catch((err) => {
  console.error('夹具运行失败：', err && err.stack ? err.stack : err);
  process.exit(2);
});
