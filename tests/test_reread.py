"""결과 화면 '다시 읽을 쪽': 질문마다 내 논문 쪽 하나를 정하고, 같은 쪽이어도 글자가 겹치지 않게 놓는지 봅니다."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from test_api import answer, client  # noqa: F401  (client는 pytest fixture)
from test_graph import MAIN

from defense import llm, questions
from defense.report import reread_page

REPORT_JS = Path(__file__).parents[1] / "defense" / "static" / "report.js"


def _evidence(role: str, page: int) -> dict:
    return {"role": role, "page": page, "title": "T", "quote": "q", "text": "q", "place": "", "paper_id": "p", "chunk_id": "c"}


def test_page_comes_from_the_verdict_then_the_guide_then_the_basis():
    turn = {"findings": [{"relation": "일치", "evidence": _evidence("main", 30)},
                         {"relation": "어긋남", "evidence": _evidence("main", 47)}]}
    assert reread_page(turn, None, None) == 47          # 판정을 이끈 어긋난 근거가 먼저입니다
    guide = {"sentences": [{"where": "참고문헌 T", "page": 3}, {"where": "논문", "page": 90}, {"where": "논문", "page": 8}]}
    blank = {"findings": []}
    assert reread_page(blank, guide, _evidence("main", 12)) == 90     # 참고문헌 쪽은 건너뛰고 첫 번째 내 논문 문장
    assert reread_page(blank, None, _evidence("main", 12)) == 12
    assert reread_page(blank, {"sentences": []}, _evidence("main", 12)) == 12
    # 참고문헌으로만 가린 판정은 쓰지 않고 다음 순서로 갑니다
    ref = {"findings": [{"relation": "어긋남", "evidence": _evidence("core", 6)}]}
    assert reread_page(ref, None, _evidence("core", 2)) is None


def test_two_no_evidence_and_one_fixed_question_all_get_a_page(client, monkeypatch):  # noqa: F811
    # 근거 없음은 처음과 다시 찾은 두 번, 세 번 판정합니다. 마지막 질문은 모순 뒤 고쳐서 일치입니다
    fake, c = client(["없음"] * 6 + ["어긋남", "일치"])
    fake.picks = llm.LLMFormatError("x")        # 문장을 고르지 못하면 질문을 만든 근거 문장의 쪽을 씁니다
    basis = {**_evidence("main", 12), "quote": MAIN, "text": MAIN}
    monkeypatch.setattr(questions, "make_questions", lambda: [
        {"kind": "연구 기여", "topic": f"주제{i}", "question": f"질문{i}", "basis": basis} for i in (1, 2, 3)])
    s = c.post("/sessions", json={}).json()
    for _ in range(4):
        answer(c, s["id"])
    report = c.get(f"/sessions/{s['id']}/report").json()
    marks = {i["number"]: (i["tag"], i["reread_page"]) for i in report["to_fix"]}
    assert marks == {1: ("근거 없음", 12), 2: ("근거 없음", 12), 3: ("고쳐서 일치", 47)}


NODE_SCRIPT = r"""
const fs = require('fs');
class Node {
  constructor(cls = '', text = '') { this.cls = cls; this.textContent = text; this.children = []; this.style = {}; this.hidden = true; }
  append(...kids) { this.children.push(...kids); }
  replaceChildren(...kids) { this.children = kids; }
  setAttribute() {}
}
const nodes = { '#marks': new Node(), '#pages': new Node(), '#reread': new Node(), '#last-page': new Node() };
global.$ = (s) => nodes[s];
global.el = (tag, cls, text) => new Node(cls || '', text || '');
eval(fs.readFileSync(process.argv[1], 'utf8').replace(/\nload\(\);\s*$/, '\n') + '\nglobal.renderReread = renderReread;');
renderReread(JSON.parse(process.argv[2]), { pages: 125 });
console.log(JSON.stringify({
  hidden: nodes['#reread'].hidden, last: nodes['#last-page'].textContent,
  ticks: nodes['#pages'].children.map((n) => ({ left: n.style.left, red: n.style.background === 'var(--bad)' })),
  cards: nodes['#marks'].children.map((n) => [n.children[0].textContent, n.children[1].textContent, n.cls]) }));
"""


def _render(items: list[dict]) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node가 없어 화면 그리기를 확인하지 못했습니다")
    out = subprocess.run([node, "-e", NODE_SCRIPT, str(REPORT_JS), json.dumps(items, ensure_ascii=False)],
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out)


def test_cards_go_by_page_and_the_same_page_is_one_tick():
    view = _render([{"number": 4, "tag": "근거 없음", "reread_page": 61},
                    {"number": 1, "tag": "고쳐서 일치", "reread_page": 61},
                    {"number": 2, "tag": "모순이 남음", "reread_page": 8},
                    {"number": 3, "tag": "고쳐서 일치", "reread_page": 115},
                    {"number": 5, "tag": "처음부터 일치", "reread_page": None}])
    assert not view["hidden"] and view["last"] == "125쪽"
    assert view["cards"] == [["8쪽", "질문 2", "v-bad"], ["61쪽", "질문 4", "v-bad"],
                             ["61쪽", "질문 1 (고침)", "v-ok"], ["115쪽", "질문 3 (고침)", "v-ok"]]
    # 61쪽은 두 질문이 가리켜도 막대 표시는 하나이고, 추가 연습 필요가 있어 빨간색입니다
    assert [t["red"] for t in view["ticks"]] == [True, True, False] and len(view["ticks"]) == 3


def test_box_is_hidden_without_pages():
    assert _render([{"number": 1, "tag": "고쳐서 일치", "reread_page": None}])["hidden"]
