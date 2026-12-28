"""LLM을 불러 JSON으로 답을 받고, 걸린 시간을 CSV에 남깁니다."""
import csv
import json
import os
import re
import time
from datetime import datetime

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, ValidationError

from .config import PROJECT_DIR, settings
from .models import get_llm

LOG_PATH = PROJECT_DIR / "logs" / "calls.csv"
# 짧게 생각하게 할 수 있는 단순한 단계. 근거 확인을 짧게 하면 맞는 근거를 놓쳐서, 판정과 함께 뺐습니다
FAST_STEPS = frozenset({"주장 추출", "검색어 바꾸기"})
# 지금 짧게 생각하는 단계. .env에 RNGD_FAST=1을 넣으면 화면에서도 켜집니다
low_steps: frozenset[str] = FAST_STEPS if os.getenv("RNGD_FAST") == "1" else frozenset()
_LOG_FIELDS = ["time", "step", "model", "seconds", "input_tokens", "output_tokens"]


class LLMFormatError(RuntimeError):
    pass


def log_call(step: str, model: str, seconds: float, usage: dict | None = None) -> None:
    LOG_PATH.parent.mkdir(exist_ok=True)
    is_new = not LOG_PATH.exists()
    with LOG_PATH.open("a", newline="", encoding="utf-8-sig" if is_new else "utf-8") as f:
        writer = csv.writer(f)
        if is_new:
            writer.writerow(_LOG_FIELDS)
        usage = usage or {}
        writer.writerow([datetime.now().isoformat(timespec="seconds"), step, model, f"{seconds:.2f}",
                         usage.get("input_tokens", ""), usage.get("output_tokens", "")])


def parse_json(text: str, schema: type[BaseModel]) -> BaseModel:
    """생각하는 과정이나 코드 블록이 앞뒤에 붙어도, 형식에 맞는 마지막 JSON을 찾습니다."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    decoder = json.JSONDecoder()
    found = None
    position = text.find("{")
    while position != -1:
        try:
            value, end = decoder.raw_decode(text, position)
            found = schema.model_validate(value)
            position = text.find("{", end)
        except (json.JSONDecodeError, ValidationError):
            position = text.find("{", position + 1)
    if found is None:
        raise LLMFormatError(f"모델이 정해진 JSON 형식으로 답하지 않았습니다: {text[:200]!r}")
    return found


def call_json(step: str, model: str, prompt: ChatPromptTemplate, schema: type[BaseModel], **values) -> BaseModel:
    """형식이 틀리면 한 번 더 부릅니다."""
    effort = "low" if step in low_steps and model == settings.llm_model else None

    def record(message):
        # 서버가 요청과 다른 모델로 답할 수 있어서 응답에 적힌 이름을 남깁니다
        answered = message.response_metadata.get("model_name") or model
        log_call(step, f"{answered} (low)" if effort else answered, time.perf_counter() - start, message.usage_metadata)
        return message.text

    llm = get_llm(model, effort) if effort else get_llm(model)
    chain = prompt | llm | RunnableLambda(record) | RunnableLambda(lambda text: parse_json(text, schema))
    for attempt in range(2):
        start = time.perf_counter()
        try:
            return chain.invoke(values)
        except LLMFormatError:
            if attempt:
                raise
