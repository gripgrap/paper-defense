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
