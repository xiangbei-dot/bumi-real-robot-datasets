(() => {
  const form = document.querySelector('form');
  const status = document.querySelector('#draft');
  const count = document.querySelector('#count');
  const selects = [...form.querySelectorAll('select')];
  const field = name => form.elements.namedItem(name);
  let dirty = false, saving = null, timer, submitting = false;
  function progress() {
    count.textContent = '已选择 ' + selects.filter(x => x.value).length + ' / ' + selects.length;
    for (const select of selects) field(select.name.replace('result:', 'note:')).required = select.value === 'fail';
  }
  async function postDraft(body) {
    let reply = await fetch('/draft', {method:'POST', body});
    if (reply.status === 403) {
      // A restarted local service may have issued a new token. Never switch batches.
      const current = await fetch('/session', {cache:'no-store'}).then(r => r.json());
      if (current.batch_id !== field('batch_id').value || current.dataset_hash !== field('dataset_hash').value
        || current.run_key !== field('run_key').value) throw new Error('批次已变化，请打开新链接。');
      field('token').value = current.token;
      body.set('token', current.token);
      reply = await fetch('/draft', {method:'POST', body});
    }
    if (!reply.ok) throw new Error(await reply.text());
    field('revision').value = (await reply.text()).trim();
  }
  async function save() {
    if (saving) await saving;
    if (!dirty) return;
    dirty = false;
    status.textContent = '正在保存草稿…';
    saving = postDraft(new URLSearchParams(new FormData(form)));
    try {
      await saving;
      status.textContent = dirty ? '有待保存的修改' : '草稿已保存在本机，尚未提交';
    } catch (e) {
      dirty = true;
      status.textContent = '草稿未保存。请保留本页并重试。' + e.message;
      throw e;
    } finally {
      saving = null;
    }
  }
  function change() {
    dirty = true;
    progress();
    clearTimeout(timer);
    timer = setTimeout(() => save().catch(() => {}), 250);
  }
  form.addEventListener('input', change);
  document.querySelector('#retry').onclick = () => save().catch(() => {});
  window.addEventListener('beforeunload', e => {
    if (dirty || saving) { e.preventDefault(); e.returnValue = ''; }
  });
  form.addEventListener('submit', async e => {
    e.preventDefault();
    if (submitting) return;
    submitting = true;
    clearTimeout(timer);
    try {
      do { await save(); } while (dirty);
      if (!form.reportValidity()) return;
      const reply = await fetch('/submit', {method:'POST',body:new URLSearchParams(new FormData(form))});
      if (!reply.ok) throw new Error(await reply.text());
      const done = document.createElement('h2');
      done.textContent = (await reply.text()).replace(/<\/?p>/g, '');
      document.body.replaceChildren(done);
    } catch (e) {
      status.textContent = '提交未确认，请核对状态后重试。' + e.message;
      dirty = true;
    } finally {
      submitting = false;
    }
  });
  progress();
})();
