let view;           // 서버가 준 지금 질문
let selected = 0;   // 근거를 보고 있는 답변

function bubble(who, text, me = false) {
  const turn = el('div', me ? 'turn me' : 'turn');
  turn.append(el('div', 'small', who), el('div', 'bubble', text));
  return turn;
}

// 다시 물은 말 앞에 붙이는 이름. 참고문헌과만 다르면 추궁이 아니라 이유를 묻는 것입니다.
function askedAs(previous, count) {
  return previous.verdict === '모순' ? `심문관 · 추궁 ${count}/2` : '심문관 · 이유 확인';
}

function renderTurns() {
  const nodes = [];
  view.turns.forEach((turn, i) => {
    if (i) nodes.push(bubble(askedAs(view.turns[i - 1], i), turn.prompt));
    const mine = bubble('나', turn.answer, true);
    const button = el('button', `verdict ${VERDICT_CLASS[turn.verdict]}`, `${turn.verdict} · 근거 보기`);
    button.type = 'button';
    button.onclick = () => { selected = i; renderEvidence(); };
    mine.append(button);
    nodes.push(mine);
  });
  if (view.finished) {
    nodes.push(bubble('심문관', view.closing + (view.last ? '' : ' 다음 질문으로 넘어가겠습니다.')));
  } else if (view.turns.length) {
    nodes.push(bubble(askedAs(view.turns.at(-1), view.turns.length), view.prompt));
  }
  $('#turns').replaceChildren(...nodes);
}

function renderEvidence() {
  const nodes = [el('h2', '', '논문 근거')];
  const turn = view.turns[selected];
  if (!turn) {
    nodes.push(el('p', 'muted', '답변을 보내면 대조한 문장과 쪽수가 여기에 나옵니다. 답하기 전에는 힌트를 주지 않습니다.'));
  } else {
    nodes.push(el('div', `head ${VERDICT_CLASS[turn.verdict]}`, turn.head));
    for (const f of turn.findings) {
      if (turn.findings.length > 1) nodes.push(el('div', 'small', `주장: ${f.claim} (${f.relation})`));
      const box = el('div', 'quote');
      box.append(el('div', 'strong', f.location || '올린 문서 전체'),
        el('div', '', f.quote ? `“${f.quote}”` : '이 주장을 뒷받침하거나 반박하는 문장이 없습니다.'));
      nodes.push(box);
      if (f.reason) nodes.push(el('div', '', f.reason));
    }
    if (turn.note) nodes.push(el('div', '', turn.note));
    const steps = el('div', 'stack');
    const list = el('ol', 'trace');
    list.append(...turn.trace.map((step) => el('li', '', step)));
    steps.append(el('div', 'strong', '이렇게 확인했습니다'), list);
    nodes.push(steps);
  }
  $('#evidence').replaceChildren(...nodes);
}

function render(next) {
  view = next;
  selected = Math.max(0, view.turns.length - 1);
  $('#question').hidden = $('#columns').hidden = false;
  $('#progress').textContent = `질문 ${view.total}개 중 ${view.number}번째`;
  const last = view.turns.at(-1);
  $('#status').textContent = !view.finished ? '진행 중'
    : last.verdict === '일치' && view.turns.length > 1 ? '고쳐서 일치' : last.verdict;
  $('#question-text').textContent = view.question;
  $('#composer').hidden = view.finished;
  $('#finished').hidden = !view.finished;
  $('#next').hidden = view.last;
  $('#to-report').hidden = !view.last;
  $('#restart').disabled = !view.turns.length;
  renderTurns();
  renderEvidence();
}

const updateSend = () => { $('#send').disabled = !$('#answer').value.trim(); };

async function run(action) {
  const buttons = document.querySelectorAll('#columns button');
  buttons.forEach((b) => { b.disabled = true; });
  showError('');
  try {
    render(await action());
  } catch (error) {
    renderTurns();
    showError(error.message);
  }
  buttons.forEach((b) => { b.disabled = false; });
  $('#restart').disabled = !view.turns.length;
  updateSend();
}

const post = (path, json) => api(`/sessions/${session.id}/${path}`, { json });

$('#composer').onsubmit = (event) => {
  event.preventDefault();
  const answer = $('#answer').value.trim();
  if (!answer || $('#send').disabled) return;
  run(async () => {
    $('#turns').append(bubble('나', answer, true), bubble('심문관', '논문과 대조하는 중입니다.'));
    const next = await post('answers', { answer, number: view.number, turns: view.turns.length });
    $('#answer').value = '';
    return next;
  });
};
$('#answer').oninput = updateSend;
$('#restart').onclick = $('#again').onclick = () => run(() => post('restart', { number: view.number }));
$('#next').onclick = () => run(() => api(`/sessions/${session.id}`));

async function load() {
  try {
    if (!session.id) throw new Error('아직 시작한 심문이 없습니다.');
    render(await api(`/sessions/${session.id}`));
  } catch (error) {
    showError(error.message);
    $('#empty').hidden = false;
  }
}
load();
