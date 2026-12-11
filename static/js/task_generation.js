/* Starting is an explicit continuation from the approved specification. */
(() => {
  const form = document.getElementById('generation-form');
  const status = document.getElementById('generation-status');
  const button = document.getElementById('generation-retry');
  const requestId = form.querySelector('[name="request_id"]');
  const source = form.querySelector('[name="source"]').value;
  const design = form.querySelector('[name="design_version"]')?.value || '';
  const key = 'task-generation:' + source + ':' + design;
  let saved;
  try { saved = JSON.parse(sessionStorage.getItem(key)); } catch (_) { /* Storage may be disabled. */ }
  if (saved?.requestId) requestId.value = saved.requestId;
  function remember(status, url) {
    try { sessionStorage.setItem(key, JSON.stringify({status, url, requestId:requestId.value})); } catch (_) { /* Keep page usable without storage. */ }
  }
  let busy = false;
  async function start(event) {
    event?.preventDefault();
    if (busy) return;
    if (saved && !confirm('确认前一次请求已经结束，再重新尝试生成。')) return;
    busy = true; button.hidden = true;
    remember('running');
    status.textContent = '正在生成任务计划并计算编排。完成后自动展示任务分解结果，请勿重复提交。';
    try {
      const response = await fetch(form.action, {method:'POST',body:new FormData(form)});
      if (response.ok && response.redirected && new URL(response.url).pathname.startsWith('/result/')) {
        const target = response.url.split('#')[0] + '#decompose';
        remember('completed',target);
        location.replace(target);
        return;
      }
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const message = page.querySelector('[role="alert"], .notice, .message-body');
      throw Error(message?.textContent.trim() || `请求未完成（${response.status}），请检查服务端记录后再尝试。`);
    } catch (error) {
      document.getElementById('generation-title').textContent = '任务计划尚未生成';
      status.textContent = error.message + ' 网络中断时后台可能仍在处理，请先核对结果，避免重复调用。';
      button.hidden = false;
      button.textContent = '重新尝试生成';
      saved = {status: 'uncertain'};
      remember('uncertain');
    } finally { busy = false; }
  }
  form.addEventListener('submit', start);
  if (saved?.status === 'completed' && saved.url && new URL(saved.url,location.href).origin === location.origin && new URL(saved.url,location.href).pathname.startsWith('/result/')) {
    location.replace(saved.url);
  } else if (saved) {
    document.getElementById('generation-title').textContent = '这份规格已发起过任务分解';
    status.textContent = '之前的请求可能仍在处理中。确认结束后，可以重新尝试生成。';
    button.hidden = false;
    button.textContent = '重新尝试生成';
  }
})();
