let timer;

function render(status) {
  const main = status.papers.find((p) => p.role === 'main');
  const references = status.papers.filter((p) => p.role !== 'main');
  const indexing = status.state === 'indexing';
  $('#main-title').textContent = main.title;
  $('#main-pages').textContent = indexing ? '논문을 읽는 중입니다. 몇 분 걸릴 수 있습니다'
    : status.state === 'ready' ? `본문 ${main.pages}쪽을 모두 읽었습니다`
      : '아직 읽지 않았습니다. 터미널에서 build_index를 먼저 실행해 주세요';
  $('#reference-note').textContent = references.some((p) => p.label)
    ? '논문에서 맡은 역할과 인용된 장 수로 골랐습니다. 바꿀 수 있습니다.'
    : '앞의 2편에서 먼저 근거를 찾고, 없으면 나머지에서 찾습니다.';
  $('#references').replaceChildren(...references.map((p) => {
    const item = el('li');
    item.append(el('span', '', p.title), el('span', '', p.label || (p.role === 'core' ? '핵심' : '추가')));
    return item;
  }));
  $('#start').disabled = status.state !== 'ready';
  $('#change-main').disabled = $('#change-references').disabled = indexing;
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

async function upload(input, field) {
  if (!input.files.length) return;
  const form = new FormData();
  for (const file of input.files) form.append(field, file);
  input.value = '';
  showError('');
  try {
    render(await api('/papers', { method: 'POST', body: form }));
  } catch (error) {
    showError(error.message);
  }
}

$('#change-main').onclick = () => $('#main-file').click();
$('#change-references').onclick = () => $('#reference-files').click();
$('#main-file').onchange = (event) => upload(event.target, 'main');
$('#reference-files').onchange = (event) => upload(event.target, 'references');
$('#start').onclick = (event) => startSession(event.target);
load();
