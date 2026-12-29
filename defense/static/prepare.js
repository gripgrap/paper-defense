let timer;
let coverFor = '';      // 지금 표지를 그린 주 논문. 논문이 바뀔 때만 다시 받습니다

function showAlert(box, message) {
  box.replaceChildren();
  if (message) box.append(icon('bad'), el('div', '', message));
  box.hidden = !message;
}

const showError = (message) => showAlert($('#error'), message);

function renderCover(main, ready) {
  const key = ready ? `${main.id}:${main.pages}` : '';
  if (key === coverFor) return;
  coverFor = key;
  const empty = el('div', 'cover-empty', ready ? '표지를 불러오는 중입니다.' : '논문을 읽은 뒤에 표지가 나옵니다.');
  $('#cover').replaceChildren(empty);
  if (!ready) return;
  const image = el('img');
  image.width = 841;
  image.height = 1059;
  image.alt = `논문 표지. ${main.title}`;
  image.onload = () => empty.replaceWith(image);
  image.onerror = () => { empty.textContent = main.title; };
  image.src = `/papers/cover?v=${encodeURIComponent(key)}`;
}

function render(status) {
  const main = status.papers.find((p) => p.role === 'main');
  const references = status.papers.filter((p) => p.role !== 'main');
  const indexing = status.state === 'indexing';
  const ready = status.state === 'ready';
  const done = indexing ? '읽는 중' : ready ? '읽기 완료' : '읽기 전';
  $('#main-title').textContent = main.title;
  $('#main-pages').textContent = indexing ? '논문을 읽는 중입니다. 몇 분 걸릴 수 있습니다.'
    : ready ? `본문 ${main.pages}쪽, 읽기 완료`
      : '아직 읽지 않았습니다. 터미널에서 build_index를 먼저 실행해 주세요.';
  $('#reference-count').textContent = `${references.length}편, ${done}`;
  $('#references').replaceChildren(...references.map((p) => el('li', '', p.title)));
  renderCover(main, ready);
  $('#start').disabled = !ready;
  $('#change').disabled = indexing;
  clearTimeout(timer);
  if (indexing) timer = setTimeout(() => load(), 3000);
}

async function load() {
  try {
    const status = await api('/papers');
    showError(status.error);
    render(status);
  } catch (error) {
    showError(error.message);
  }
}

const updateReplace = () => {
  $('#replace').disabled = !$('#main-file').files.length && !$('#reference-files').files.length;
};

$('#change').onclick = () => {
  $('#papers-form').reset();
  showAlert($('#upload-error'), '');
  updateReplace();
  $('#papers-dialog').showModal();
};
$('#cancel').onclick = () => $('#papers-dialog').close();
$('#main-file').onchange = updateReplace;
$('#reference-files').onchange = updateReplace;
$('#papers-form').onsubmit = async (event) => {
  event.preventDefault();
  const form = new FormData();
  for (const file of $('#main-file').files) form.append('main', file);
  for (const file of $('#reference-files').files) form.append('references', file);
  $('#replace').disabled = true;
  showAlert($('#upload-error'), '');
  try {
    const status = await api('/papers', { method: 'POST', body: form });
    $('#papers-dialog').close();
    showError('');
    render(status);
  } catch (error) {
    showAlert($('#upload-error'), error.message);
    updateReplace();
  }
};
$('#start').onclick = (event) => startSession(event.target, showError);
load();
