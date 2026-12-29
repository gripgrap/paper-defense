const PARTIAL = '중요한 내용만 확인했습니다. 나머지는 직접 확인하세요.';
const FIXED = '고쳐서 일치';
const FRAME_NOTE = '빈칸은 내 말로 채우세요. 이미 위 문장에 있는 내용이면 지워도 됩니다.';
const TRANSLATION_NOTE = '답변 틀의 논문 내용은 아래 원문의 자동 번역입니다.';

function showError(message) {
  $('#error').replaceChildren();
  if (message) $('#error').append(icon('bad'), el('div', '', message));
  $('#error').hidden = !message;
}

const byNumber = (a, b) => a.number - b.number;
const quoted = (label, text) => {
  const box = el('div');
  box.append(el('div', 'label', label), el('div', 'say', `“${text}”`));
  return box;
};

// 본문 전체 쪽 가운데 근거가 나온 쪽을 표시합니다
function renderReread(items, main) {
  const marks = new Map();
  for (const item of items) {
    const e = item.evidence;
    if (!e || !main || e.paper_id !== main.id || !e.page || marks.has(e.page)) continue;
    marks.set(e.page, { fixed: item.tag === FIXED, label: item.tag === FIXED ? '고친 답변' : item.tag });
  }
  if (!marks.size) return;
  const total = Math.max(main.pages, ...marks.keys());
  const bars = [];
  for (let page = 1; page <= total; page += 1) {
    const bar = el('span');
    if (marks.has(page)) bar.style.background = marks.get(page).fixed ? 'var(--accent)' : 'var(--bad)';
    bars.push(bar);
  }
  $('#pages').replaceChildren(...bars);
  $('#pages').setAttribute('aria-label', `본문 ${total}쪽 가운데 ${[...marks.keys()].map((p) => `${p}쪽`).join(', ')}`);
  // 가까운 두 쪽은 앞의 표시를 왼쪽으로 붙여 글자가 겹치지 않게 합니다. 오른쪽 끝에 가까우면 늘 왼쪽입니다
  const placed = [...marks].sort(([a], [b]) => a - b).map(([page, m]) => ({ page, m, left: ((page - 0.5) / total) * 100 }));
  placed.forEach((p, i) => { p.flip = p.left > 70 || (i + 1 < placed.length && placed[i + 1].left - p.left < 16); });
  $('#marks').replaceChildren(...placed.map(({ page, m, left, flip }) => {
    const node = el('div', `${m.fixed ? 'v-ok' : 'v-bad'}${flip ? ' flip' : ''}`);
    node.style.left = `${left}%`;
    node.append(el('strong', '', `${page}쪽`), el('span', 'label', m.label));
    return node;
  }));
  $('#reread').hidden = false;
}

function renderGroups(needs, fixed, correct) {
  const groups = [['추가 연습 필요', needs, 'g-bad'], [FIXED, fixed, 'g-ok'], ['처음부터 일치', correct, 'g-first']];
  $('#groups').replaceChildren(...groups.filter(([, items]) => items.length).map(([title, items, cls]) => {
    const group = el('div', `group ${cls}`);
    group.style.flexGrow = items.length;
    const head = el('div', 'group-head', title);
    head.append(el('span', '', String(items.length)));
    const list = el('ul');
    list.append(...items.map((item) => {
      // 같은 붉은 색 안에서 모순이 남은 질문과 근거가 없는 질문을 선 모양으로 나눕니다
      const row = el('li', cls === 'g-bad' && item.tag !== '모순이 남음' ? 'double' : '');
      row.append(el('div', 'label', `질문 ${item.number}`), el('div', 'topic', item.topic));
      return row;
    }));
    group.append(head, list);
    return group;
  }));
}

function evidenceColumn(item, papers, tone) {
  const column = el('div');
  const e = item.evidence;
  const row = el('div', 'source-row');
  if (!e) {
    row.append(el('strong', '', '제출한 자료'));
    column.append(row, el('div', 'say', '제출한 자료에서 확인하지 못했습니다.'));
    return column;
  }
  row.append(el('strong', '', e.location));
  const link = sourceLink(papers, e);
  if (link) row.append(link);
  column.append(row, paperFigure(e, tone));
  return column;
}

// 보고서 md, PDF와 같은 내용입니다. 아직 만들지 않은 예전 기록은 advice를 그대로 보여 줍니다
function guideBox(item) {
  const box = el('div', 'advice');
  box.append(el('strong', '', '이렇게 답하세요'));
  const guide = item.guide;
  if (!guide) {
    box.append(item.advice);
    return box;
  }
  const tips = el('ol', 'points');
  tips.append(...guide.tips.map((tip) => el('li', '', tip)));
  box.append(tips);
  if (guide.correction) {
    const c = guide.correction;
    // 판정 때 쓴 이유를 그대로 씁니다. 이유를 쓸 수 없으면 서버가 비워 두고 원문을 보여 줍니다
    const text = c.reason ? `${c.reason} (${c.location})` : `“${c.quote}” (${c.location})`;
    box.append(el('div', 'label', '바로잡을 부분'), el('p', 'frame', text));
  }
  if (guide.frame.length) {
    const frame = el('p', 'frame');
    guide.frame.forEach((part, i) => frame.append(i ? ' ' : '', part.blank ? el('mark', 'blank', part.text) : part.text));
    box.append(el('div', 'label', '답변 틀'), frame, el('p', 'note', FRAME_NOTE));
  }
  if (guide.sentences.length) {
    box.append(el('div', 'label', '답변에 쓸 논문 문장'));
    if (guide.frame.length) box.append(el('p', 'note', TRANSLATION_NOTE));
    box.append(...guide.sentences.map((s) => {
      const row = el('p', 'source', `“${s.quote}” `);
      row.append(el('span', 'muted', `(${s.location})`));
      return row;
    }));
  }
  return box;
}

function needsItem(item, papers) {
  const li = el('li', 'item');
  const head = el('div', 'item-head');
  head.append(el('h3', '', item.question), mark(item.tag, item.tag, 'span', 'tag'));
  const two = el('div', 'two');
  two.append(quoted('마지막 답변', item.last_answer));
  if (item.tag !== '답변하지 못함') two.append(evidenceColumn(item, papers, 'bad'));     // 확인할 내용이 없어 찾지 않았습니다
  li.append(head, two, guideBox(item));
  if (item.partial) li.append(el('p', 'note', PARTIAL));
  return li;
}

function fixedItem(item, papers) {
  const box = el('div', 'item');
  const first = quoted('', item.first_answer);
  first.firstChild.replaceWith(mark('모순', '처음 답변', 'div', 'tag'));
  const last = quoted('', item.last_answer);
  last.firstChild.replaceWith(mark('일치', '고친 답변', 'div', 'tag'));
  const answers = el('div', 'two');
  answers.append(first, last);
  const proof = el('div', 'two');
  proof.append(evidenceColumn(item, papers, 'good'), el('div'));
  box.append(el('h3', '', item.question), answers, proof, guideBox(item));
  return box;
}

function correctItem(item) {
  const box = el('div', 'item');
  const two = el('div', 'two');
  const where = el('div');
  where.append(el('div', 'label', '근거'), el('div', 'say', item.locations.join(', ') || '뒷받침하는 문장을 찾지 못함'));
  two.append(quoted('답변', item.first_answer), where);
  box.append(el('h3', '', item.question), two);
  if (item.partial) box.append(el('p', 'note', PARTIAL));
  return box;
}

function folder(title, items, open, make) {
  const details = el('details', 'folder');
  details.open = open;
  details.append(el('summary', '', `${title} ${items.length}개`), ...items.map(make));
  return details;
}

// PDF는 서버에서 만들어 바로 내려받습니다. 실패하면 위쪽 오류 표시로 알립니다
async function savePdf(button) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'PDF를 만드는 중';
  showError('');
  try {
    let response;
    try {
      response = await fetch(`/sessions/${session.id}/report.pdf`);
    } catch {
      throw new Error('서버에 연결하지 못했습니다. 터미널에서 서버가 켜져 있는지 확인해 주세요.');
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(typeof body.detail === 'string' ? body.detail : '보고서 PDF를 만들지 못했습니다.');
    }
    const link = el('a');
    link.href = URL.createObjectURL(await response.blob());
    link.download = '진단보고서.pdf';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);    // 내려받기가 시작된 뒤에 지웁니다
  } catch (error) {
    showError(error.message);
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

async function load() {
  try {
    if (!session.id) throw new Error('아직 시작한 심문이 없습니다.');
    const [report, papers] = await Promise.all([api(`/sessions/${session.id}/report`), loadPapers()]);
    const needs = report.to_fix.filter((i) => i.tag !== FIXED);
    const fixed = report.to_fix.filter((i) => i.tag === FIXED).sort(byNumber);
    const correct = [...report.correct].sort(byNumber);
    $('#paper').textContent = report.paper;
    $('#headline').textContent = report.needs_work ? `질문 ${report.needs_work}개를 다시 준비하세요`
      : [...report.to_fix, ...report.correct].some((i) => i.partial) ? '확인한 내용은 모두 논문과 맞습니다'
        : `답변 ${report.total}개가 모두 논문과 맞습니다`;
    $('#summary').textContent = `답변 ${report.total}개 가운데 ${report.total - report.needs_work}개는 논문과 일치합니다.`;
    renderReread(report.to_fix, papers.find((p) => p.role === 'main'));
    renderGroups([...needs].sort(byNumber), fixed, correct);
    $('#needs-list').replaceChildren(...needs.map((item) => needsItem(item, papers)));
    $('#needs').hidden = !needs.length;
    const folders = [];
    if (fixed.length) folders.push(folder('고쳐서 일치한 질문', fixed, true, (item) => fixedItem(item, papers)));
    if (correct.length) folders.push(folder('처음부터 일치한 질문', correct, false, correctItem));
    $('#folders').replaceChildren(...folders);
    $('#retry').hidden = !report.needs_work;
    $('#retry').onclick = (event) => startSession(event.target, showError, { retry_from: session.id });
    $('#save').onclick = (event) => savePdf(event.target);
    $('#result').hidden = false;
  } catch (error) {
    $('#empty-error').replaceChildren(icon('bad'), el('div', '', error.message));
    $('#empty').hidden = false;
  } finally {
    $('#loading').hidden = true;
  }
}
load();
