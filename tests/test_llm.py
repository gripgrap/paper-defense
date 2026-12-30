"""단계마다 생각하는 길이를 바르게 고르는지 확인합니다. API 키가 필요 없습니다."""
import pytest
from langchain_core.messages import AIMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from defense import llm
from defense.config import settings


class Answer(BaseModel):
    ok: bool


@pytest.mark.parametrize("fast_evidence", [False, True])
@pytest.mark.parametrize("fast_mode, step, model, effort", [
    (True, "주장 추출", settings.llm_model, "low"),
    (True, "근거 확인", settings.llm_model, None),
    (False, "근거 확인", settings.llm_model, None),
    (True, "근거 확인", "다른 모델", None),
    (True, "판정", settings.llm_model, None),
    (True, "주장 추출", "다른 모델", None),
    (False, "주장 추출", settings.llm_model, None),
])
def test_fast_mode_shortens_only_simple_steps(monkeypatch, tmp_path, fast_mode, step, model, effort, fast_evidence):
    monkeypatch.setattr(llm, "fast_evidence", fast_evidence)
    if fast_evidence and fast_mode and step == "근거 확인" and model == settings.llm_model:
        effort = "low"
    used = []

    def fake_get_llm(name, chosen):
        used.append(chosen)
        return RunnableLambda(lambda _: AIMessage('{"ok": true}'))

    monkeypatch.setattr(llm, "fast_mode", fast_mode)
    monkeypatch.setattr(llm, "get_llm", fake_get_llm)
    monkeypatch.setattr(llm, "LOG_PATH", tmp_path / "logs" / "calls.csv")
    assert llm.call_json(step, model, ChatPromptTemplate.from_messages([("human", "질문")]), Answer).ok
    assert used == [effort]
    assert ("(low)" in llm.LOG_PATH.read_text(encoding="utf-8-sig")) == (effort == "low")
