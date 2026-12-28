const PARTIAL = '중요한 내용만 확인했습니다. 나머지는 직접 확인하세요.';

function card(item) {
  const [left, middle, right] = [el('div'), el('div'), el('div')];
  left.append(el('span', `tag ${VERDICT_CLASS[item.tag]}`, item.tag), el('h3', '', item.topic));
  middle.append(el('div', 'small', '처음 답변'), el('div', '', item.first_answer),
    el('div', 'small place', '근거 위치'),
    el('div', 'strong', item.locations.join(', ') || '뒷받침하는 문장을 찾지 못함'));
  right.append(el('div', 'small', '이렇게 답하세요'), el('div', 'advice', item.advice));
  if (item.partial) right.append(el('div', 'small', PARTIAL));
  const article = el('article', 'card item');
  article.append(left, middle, right);
  return article;
}

function correctRow(item) {
  const row = el('li');
  const answer = el('span', '', item.first_answer);
  if (item.partial) answer.append(el('div', 'small', PARTIAL));
  row.append(el('strong', '', item.topic), answer, el('span', '', item.locations.join(', ')));
  return row;
}

function save(markdown) {
  const link = el('a');
  link.href = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown' }));
  link.download = '진단보고서.md';
  link.click();
  URL.revokeObjectURL(link.href);
}

async function load() {
  try {
    if (!session.id) throw new Error('아직 시작한 심문이 없습니다.');
    const report = await api(`/sessions/${session.id}/report`);
    $('#headline').textContent = report.needs_work
      ? `답변 ${report.total}개 중 ${report.needs_work}개를 더 준비해야 합니다`
      : [...report.to_fix, ...report.correct].some((i) => i.partial) ? '확인한 내용은 모두 논문과 맞습니다'
        : `답변 ${report.total}개가 모두 논문과 맞습니다`;
    $('#paper').textContent = `${report.paper} 심문 결과입니다.${report.needs_work ? ' 급한 것부터 나옵니다.' : ''}`;
    $('#to-fix').replaceChildren(...report.to_fix.map(card));
    $('#correct-list').replaceChildren(...report.correct.map(correctRow));
    $('#summary').hidden = $('#actions').hidden = false;
    $('#correct').hidden = !report.correct.length;
    $('#retry').hidden = !report.needs_work;
    $('#retry').onclick = (event) => startSession(event.target, { retry_from: session.id });
    $('#save').onclick = () => save(report.markdown);
  } catch (error) {
    showError(error.message);
    $('#empty').hidden = false;
  }
}
load();
