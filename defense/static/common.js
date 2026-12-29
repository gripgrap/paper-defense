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
    throw Object.assign(new Error('서버에 연결하지 못했습니다. 터미널에서 서버가 켜져 있는지 확인해 주세요.'), { status: 0 });
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = typeof body.detail === 'string' ? body.detail : '요청을 처리하지 못했습니다.';
    throw Object.assign(new Error(message), { status: response.status });
  }
  return body;
}

const session = {
  get id() { return sessionStorage.getItem('session'); },
  set id(value) { sessionStorage.setItem('session', value); },
};

const ICONS = { bad: 'M4 4l8 8M12 4l-8 8', ok: 'M3 8.5l3.5 3.5L13 4.5', none: 'M3 8h10' };

function icon(kind) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'icon');
  svg.setAttribute('viewBox', '0 0 16 16');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '2.2');
  const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  path.setAttribute('d', ICONS[kind]);
  svg.append(path);
  return svg;
}

// 판정마다 색과 표시. 근거 없음은 디자인대로 붉은 색에 가로줄을 씁니다
const VERDICT = {
  '모순': { cls: 'v-bad', icon: 'bad' }, '모순이 남음': { cls: 'v-bad', icon: 'bad' },
  '참고문헌과 다름': { cls: 'v-ref', icon: 'bad' }, '근거 없음': { cls: 'v-bad', icon: 'none' },
  '일치': { cls: 'v-ok', icon: 'ok' }, '고쳐서 일치': { cls: 'v-ok', icon: 'ok' },
  '답변하지 못함': { cls: 'v-bad', icon: 'none' },
};

function mark(verdict, text, tag = 'span', className = '') {
  const style = VERDICT[verdict];
  const node = el(tag, `${className} ${style.cls}`.trim());
  node.append(icon(style.icon), text);
  return node;
}

function progress(number, total) {
  const box = el('div', 'progress');
  const steps = el('div', 'steps');
  steps.setAttribute('role', 'img');
  steps.setAttribute('aria-label', `질문 ${total}개 중 ${number}번째`);
  for (let i = 1; i <= total; i += 1) steps.append(el('span', i < number ? 'done' : i === number ? 'now' : ''));
  box.append(steps, el('span', '', `질문 ${number} / ${total}`));
  return box;
}

// 같은 그림을 여러 번 부르지 않게 주소마다 한 번만 받습니다
const images = new Map();

function loadImage(params) {
  const url = `/sessions/${session.id}/page-image?${new URLSearchParams(params)}`;
  if (!images.has(url)) {
    images.set(url, fetch(url).then(async (response) => {
      if (!response.ok) throw new Error(String(response.status));
      return {
        src: URL.createObjectURL(await response.blob()),
        found: response.headers.get('X-Quote-Found') === 'true',
        top: Number(response.headers.get('X-Quote-Top')) || 0,
      };
    }).catch((error) => { images.delete(url); throw error; }));
  }
  return images.get(url);
}

// 논문 쪽 전체를 칸 안에서 위아래로 넘겨 봅니다. 줄을 못 찾으면 인용문 글자를 남기고 쪽을 맨 위부터 보여 줍니다
function paperFigure(finding, tone) {
  const box = el('div');
  const text = el('div', 'quote-text', `“${finding.quote}”`);
  box.append(text);
  if (!finding.paper_id || !finding.page) return box;
  const params = { paper_id: finding.paper_id, page: finding.page, quote: finding.quote, tone };
  loadImage(params).then(({ src, found, top }) => {
    const frame = el('div', 'page-scroll');
    frame.tabIndex = 0;
    frame.setAttribute('role', 'region');
    frame.setAttribute('aria-label', `논문 ${finding.page}쪽`);
    const image = el('img', 'page-image');
    image.alt = found ? `${finding.location} 원문. 근거 문장에 색이 칠해져 있음: ${finding.quote}` : `논문 ${finding.page}쪽 전체`;
    // 그림 높이를 알아야 해서 다 불러온 뒤에 색칠한 줄을 칸 가운데로 옮깁니다. 페이지는 움직이지 않습니다
    image.onload = () => { frame.scrollTop = Math.max(0, top * image.offsetHeight - frame.clientHeight / 2); };
    image.src = src;
    frame.append(image);
    if (found) text.replaceWith(frame);
    else box.append(frame);
  }).catch(() => {});
  return box;
}

// 원문 PDF에서 그 쪽을 엽니다. 직접 올린 논문은 주소가 없어서 링크를 두지 않습니다
function sourceLink(papers, finding) {
  const paper = papers.find((p) => p.id === finding.paper_id);
  if (!paper || !paper.url || !finding.page) return null;
  const link = el('a', '', '원문에서 보기');
  link.href = `${paper.url}#page=${finding.page + paper.page_offset}`;
  link.target = '_blank';
  link.rel = 'noopener';
  return link;
}

async function loadPapers() {
  try {
    return (await api('/papers')).papers;
  } catch {
    return [];
  }
}

// 질문을 만드는 데 시간이 걸려서, 끝날 때까지 버튼에 알립니다.
async function startSession(button, onError, body = {}) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = body.retry_from ? '준비하는 중' : '논문을 읽고 질문을 만드는 중';
  onError('');
  try {
    session.id = (await api('/sessions', { json: body })).id;
    location.href = 'interview.html';
  } catch (error) {
    onError(error.message);
    button.disabled = false;
    button.textContent = label;
  }
}
