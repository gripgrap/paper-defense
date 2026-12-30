let view;           // 서버가 준 지금 질문
let selected = 0;   // 근거를 보고 있는 답변
let papers = [];    // 원문 링크와 참고문헌 수에 씁니다

const SHORT = { '일치': '논문과 일치', '근거 없음': '근거 없음', '참고문헌과 다름': '참고문헌과 다름' };

// 왼쪽 대화에 붙는 짧은 판정 이름. 앞선 답변과 어긋난 경우는 서버가 준 제목으로 가립니다
function shortVerdict(turn) {
  if (turn.no_claim) return '확인할 내용 없음';
  if (turn.vague) return '구체적이지 않음';
  if (turn.verdict === '모순') return turn.head.startsWith('앞선') ? '앞선 답변과 어긋남' : '논문과 어긋남';
  return SHORT[turn.verdict];
}

// 다시 물은 말 앞에 붙이는 이름. 참고문헌과만 다르면 추궁이 아니라 이유를 묻는 것입니다.
// 확인할 내용이 없던 답변 뒤에는 같은 말을 다시 묻고, 추궁 횟수에도 넣지 않습니다
function askedAs(turns, upto) {
  const previous = turns[upto - 1];
  if (previous.no_claim || previous.vague) return '심문관';
  const pressed = turns.slice(0, upto).filter((t) => t.verdict === '모순' && !t.no_claim).length;
  return previous.verdict === '모순' ? `심문관 · 추궁 ${pressed}/2` : '심문관 · 이유 확인';
}

function said(who, text) {
  const box = el('div');
  box.append(el('div', 'label', who), el('div', 'say', text));
  return box;
}

function showAlert(title, message) {
  const box = $('#error');
  box.replaceChildren();
  if (message) {
    const body = el('div');
    body.append(el('strong', '', title), el('div', '', message));
    box.append(icon('bad'), body);
  }
  box.hidden = !message;
}

function renderTurns() {
  const nodes = [];
  view.turns.forEach((turn, i) => {
    if (i) nodes.push(said(askedAs(view.turns, i), turn.prompt));
    const mine = said('나', turn.answer);
    const button = mark(turn.verdict, shortVerdict(turn), 'button', 'verdict');
    button.type = 'button';
    // 답변이 하나면 고를 것이 없으므로 선택 표시를 두지 않습니다
    if (view.turns.length > 1) button.setAttribute('aria-pressed', String(i === selected));
    button.setAttribute('aria-controls', 'evidence');
    button.onclick = () => { selected = i; renderTurns(); renderEvidence(); };
    mine.append(button);
    nodes.push(mine);
  });
  const last = view.turns.at(-1);
  if (view.finished && last.verdict !== '일치') {
    nodes.push(said('심문관', view.closing));
  } else if (!view.finished && last) {
    nodes.push(said(askedAs(view.turns, view.turns.length), view.prompt));
  }
  $('#turns').replaceChildren(...nodes);
}

function evidenceBlock(turn, finding) {
  const block = el('div');
  if (turn.findings.length > 1) block.append(el('div', 'claim', `주장: ${finding.claim}`));
  if (!finding.quote) {
    block.append(el('p', 'muted', '이 주장을 뒷받침하거나 반박하는 문장이 없습니다.'));
    return block;
  }
  const row = el('div', 'source-row');
  row.append(el('strong', '', finding.location || '올린 문서'));
  const link = sourceLink(papers, finding);
  if (link) row.append(link);
  block.append(row, paperFigure(finding, finding.relation === '일치' ? 'good' : 'bad'));
  return block;
}

function renderEvidence() {
  const turn = view.turns[selected];
  $('#evidence').hidden = !turn;
  if (!turn) return;
  const answer = el('div');
  answer.append(el('div', 'label', '내 답변'), el('div', 'say', `“${turn.answer}”`));
  const nodes = [mark(turn.verdict, turn.head, 'h2', 'head'), answer];
  if (turn.no_claim || turn.vague) {
    // 검색하지 않았거나 모호한 답변이라 근거나 쪽수 이야기는 하지 않고 다시 답하는 방법만 보여 줍니다
    nodes.push(el('p', '', turn.note));
  } else if (turn.verdict === '근거 없음') {
    const count = papers.filter((p) => p.role !== 'main').length;
    nodes.push(el('p', '', `내 논문과 참고문헌${count ? ` ${count}편` : ''}에서 이 말을 뒷받침하는 문장을 찾지 못했습니다. 답변이 틀렸다는 뜻은 아닙니다.`));
    if (turn.note) nodes.push(el('p', '', turn.note));
    const prepare = el('div', 'prepare');
    const list = el('ul');
    list.append(el('li', '', '근거가 있다면 적힌 쪽을 찾아 두세요.'), el('li', '', '없다면 논문에서 확인한 범위까지만 답하세요.'));
    prepare.append(el('strong', '', '이렇게 준비하세요'), list);
    nodes.push(prepare);
  } else {
    for (const f of turn.findings) {
      nodes.push(evidenceBlock(turn, f));
      if (f.reason) nodes.push(el('p', '', f.reason));
    }
    if (turn.note) nodes.push(el('p', '', turn.note));
    const steps = el('details', 'steps-taken');
    const list = el('ol');
    list.append(...turn.trace.map((step) => el('li', '', step)));
    steps.append(el('summary', '', '확인한 과정 보기'), list);
    nodes.push(steps);
  }
  $('#evidence').replaceChildren(...nodes);
  $('#evidence').scrollTop = 0;
}

function setComposer() {
  const first = !view.turns.length;
  $('#answer-label').textContent = first ? '내 답변' : '다시 답하기';
  $('#answer').rows = first ? 6 : 4;
  const last = view.turns[view.turns.length - 1];
  // 확인할 내용이 없거나 모호해서 다시 묻는 화면에는 근거가 열리지 않습니다
  const blank = !first && (last.no_claim || last.vague);
  $('#hint').textContent = first ? '답한 뒤에 논문 근거가 열립니다.'
    : blank ? '논문의 내용이나 결과를 넣어 답하세요.' : '오른쪽 근거를 보고 고쳐 답하세요.';
  $('#send').textContent = first ? '답변 보내기' : '고친 답변 보내기';
}

function render(next) {
  view = next;
  selected = Math.max(0, view.turns.length - 1);
  $('#stage').hidden = false;
  $('#stage').classList.toggle('focus', !view.turns.length);
  $('#progress').replaceChildren(progress(view.number, view.total));
  $('#question-text').textContent = view.question;
  $('#composer').hidden = view.finished;
  $('#finished').hidden = !view.finished;
  $('#next').hidden = view.last;
  $('#to-report').hidden = !view.last;
  setComposer();
  renderTurns();
  $('#talk').scrollTop = $('#talk').scrollHeight;     // 대화가 길면 마지막 말이 보이게 합니다
  renderEvidence();
}

const updateSend = () => { $('#send').disabled = !$('#answer').value.trim(); };

function setBusy(busy) {
  document.querySelectorAll('#stage button').forEach((b) => { b.disabled = busy; });
  if (!busy) updateSend();
}

const post = (path, json) => api(`/sessions/${session.id}/${path}`, { json });

async function run(action, failTitle) {
  setBusy(true);
  showAlert('', '');
  try {
    render(await action());
  } catch (error) {
    showAlert(failTitle, error.message);
  }
  setBusy(false);
}

$('#composer').onsubmit = async (event) => {
  event.preventDefault();
  const answer = $('#answer').value.trim();
  if (!answer || $('#send').disabled) return;
  setBusy(true);
  showAlert('', '');
  $('#turns').append(said('나', answer));
  $('#composer').hidden = true;
  $('#checking').hidden = false;
  try {
    const next = await post('answers', { answer, number: view.number, turns: view.turns.length });
    $('#answer').value = '';
    render(next);
  } catch (error) {
    // 쓴 답변은 그대로 두고 다시 보낼 수 있게 합니다
    renderTurns();
    $('#composer').hidden = false;
    const lost = error.status === 0 || error.status >= 500;
    showAlert('답변을 확인하지 못했습니다', lost
      ? '모델 서버에서 답이 오지 않았습니다. 쓴 답변은 그대로 있으니 잠시 뒤에 다시 보내 주세요.' : error.message);
    $('#hint').textContent = '';
    $('#send').textContent = '다시 보내기';
  }
  $('#checking').hidden = true;
  setBusy(false);
};
$('#answer').oninput = updateSend;
$('#again').onclick = () => run(() => post('restart', { number: view.number }), '질문을 다시 시작하지 못했습니다');
$('#next').onclick = () => run(() => api(`/sessions/${session.id}`), '다음 질문을 불러오지 못했습니다');

async function load() {
  try {
    if (!session.id) throw new Error('아직 시작한 심문이 없습니다.');
    papers = await loadPapers();
    render(await api(`/sessions/${session.id}`));
  } catch (error) {
    $('#empty-error').replaceChildren(icon('bad'), el('div', '', error.message));
    $('#empty').hidden = false;
  }
}
load();
