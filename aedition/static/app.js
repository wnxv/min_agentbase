const chatEl = document.getElementById('chat');
const formEl = document.getElementById('form');
const inputEl = document.getElementById('input');
const sendEl = document.getElementById('send');
const resetEl = document.getElementById('reset');
const emptyEl = document.getElementById('empty');

const TIMEOUT_MS = 120000;
let busy = false;

function hideEmpty() {
  if (emptyEl) emptyEl.hidden = true;
}

function scrollToBottom() {
  chatEl.scrollTo({ top: chatEl.scrollHeight, behavior: 'smooth' });
}

// 一律用 textContent 写入，模型输出属于外部内容，避免 XSS
function addMessage(role, text) {
  hideEmpty();
  const row = document.createElement('div');
  row.className = `msg ${role}`;

  if (role !== 'user') {
    const avatar = document.createElement('div');
    avatar.className = 'avatar-sm';
    avatar.textContent = '🐋';
    row.appendChild(avatar);
  }

  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  bubble.textContent = text;
  row.appendChild(bubble);

  chatEl.appendChild(row);
  scrollToBottom();
  return row;
}

function addTyping() {
  hideEmpty();
  const row = document.createElement('div');
  row.className = 'msg bot typing';

  const avatar = document.createElement('div');
  avatar.className = 'avatar-sm';
  avatar.textContent = '🐋';

  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  const dots = document.createElement('span');
  dots.className = 'dots';
  for (let i = 0; i < 3; i += 1) dots.appendChild(document.createElement('i'));
  bubble.appendChild(dots);

  row.append(avatar, bubble);
  chatEl.appendChild(row);
  scrollToBottom();
  return row;
}

function setBusy(value) {
  busy = value;
  sendEl.disabled = value;
  resetEl.disabled = value;
  sendEl.classList.toggle('busy', value);
  inputEl.setAttribute('aria-busy', String(value));
}

function autoResize() {
  inputEl.style.height = 'auto';
  inputEl.style.height = `${Math.min(inputEl.scrollHeight, 160)}px`;
}

async function readError(res) {
  try {
    const data = await res.json();
    if (data && data.detail) return data.detail;
  } catch {
    /* 忽略非 JSON 响应 */
  }
  return `HTTP ${res.status}`;
}

async function sendMessage() {
  const text = inputEl.value.trim();
  if (!text || busy) return;

  setBusy(true);
  addMessage('user', text);
  inputEl.value = '';
  autoResize();

  const typing = addTyping();
  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text }),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (!res.ok) throw new Error(await readError(res));

    const data = await res.json();
    typing.remove();
    addMessage('bot', data.reply || '（她没说话，大概懒得理你）');
  } catch (err) {
    typing.remove();
    const msg = err.name === 'TimeoutError'
      ? '等太久啦，模型一直没回话…'
      : `出错了：${err.message}`;
    addMessage('error', msg);
  } finally {
    setBusy(false);
    inputEl.focus();
  }
}

formEl.addEventListener('submit', (event) => {
  event.preventDefault();
  sendMessage();
});

inputEl.addEventListener('input', autoResize);

inputEl.addEventListener('keydown', (event) => {
  // isComposing：中文输入法选词时的回车不算发送
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    formEl.requestSubmit();
  }
});

resetEl.addEventListener('click', async () => {
  if (busy) return;
  try {
    await fetch('/api/reset', { method: 'POST' });
  } catch {
    /* 后端不可达时也清掉本地视图 */
  }
  chatEl.querySelectorAll('.msg').forEach((node) => node.remove());
  if (emptyEl) emptyEl.hidden = false;
  inputEl.focus();
});
