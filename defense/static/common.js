// 세 화면이 함께 쓰는 함수입니다.
const $ = (selector) => document.querySelector(selector);

function el(tag, className = '', text = '') {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;      // 논문과 답변의 글은 항상 글자로만 넣습니다
  return node;
}

async function api(path, options = {}) {
  if (options.json !== undefined) {
    options = { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(options.json) };
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error('서버에 연결하지 못했습니다. 터미널에서 서버가 켜져 있는지 확인해 주세요.');
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof body.detail === 'string' ? body.detail : '요청을 처리하지 못했습니다.');
  }
  return body;
}

function showError(message) {
  $('#error').textContent = message;
  $('#error').hidden = !message;
}

const session = {
  get id() { return sessionStorage.getItem('session'); },
  set id(value) { sessionStorage.setItem('session', value); },
};

const VERDICT_CLASS = {
  '모순': 'v-bad', '모순이 남음': 'v-bad', '참고문헌과 다름': 'v-ref', '근거 없음': 'v-none',
  '일치': 'v-ok', '고쳐서 일치': 'v-ok',
};

// 질문을 만드는 데 시간이 걸려서, 끝날 때까지 버튼에 알립니다.
async function startSession(button, body = {}) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = body.retry_from ? '준비하는 중' : '논문을 읽고 질문을 만드는 중';
  showError('');
  try {
    session.id = (await api('/sessions', { json: body })).id;
    location.href = 'interview.html';
  } catch (error) {
    showError(error.message);
    button.disabled = false;
    button.textContent = label;
  }
}
