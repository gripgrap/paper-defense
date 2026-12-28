"""모델마다 생각하는 길이를 맞게 정해 보내는지 확인합니다."""
from dataclasses import replace

import pytest

from defense import models


@pytest.fixture(autouse=True)
def fake_key(monkeypatch):
    monkeypatch.setattr(models, "settings", replace(models.settings, api_key="test"))
    models.get_llm.cache_clear()
    yield
    models.get_llm.cache_clear()


def test_gpt_oss_20b_always_uses_low_effort():
    assert models.get_llm("furiosa-ai/gpt-oss-20b").reasoning_effort == "low"


def test_gpt_oss_120b_uses_low_effort_only_when_asked():
    assert models.get_llm("furiosa-ai/gpt-oss-120b").reasoning_effort is None
    assert models.get_llm("furiosa-ai/gpt-oss-120b", "low").reasoning_effort == "low"


def test_exaone_answers_without_thinking():
    assert models.get_llm("furiosa-ai/EXAONE-4.5-33B-FP8").extra_body == {
        "chat_template_kwargs": {"enable_thinking": False}}


@pytest.mark.parametrize("served, stops", [("furiosa-ai/gpt-oss-20b", True), ("furiosa-ai/gpt-oss-120b", False)])
def test_wrong_model_on_own_server_stops_the_run(monkeypatch, served, stops):
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"data": [{"id": served}]}

    monkeypatch.setattr(models, "settings", replace(models.settings, llm_model="furiosa-ai/gpt-oss-120b",
                                                    llm_base_url="http://127.0.0.1:8001/v1"))
    monkeypatch.setattr(models.requests, "get", lambda *a, **k: Response())
    if stops:
        with pytest.raises(SystemExit, match="gpt-oss-20b"):
            models.check_served_model()
    else:
        models.check_served_model()
