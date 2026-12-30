"""LLM을 불러 JSON으로 답을 받고, 걸린 시간을 CSV에 남깁니다."""
import csv
import json
import os
import re
import threading
import time
from datetime import datetime

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, ValidationError

from .config import PROJECT_DIR, settings
from .models import get_llm

LOG_PATH = PROJECT_DIR / "logs" / "calls.csv"
# 모순을 판정 전에 놓칠 수 있어 근거 확인은 별도 옵션으로 둡니다.
FAST_STEPS = frozenset({"주장 추출", "검색어 바꾸기"})
fast_evidence = os.getenv("RNGD_FAST_EVIDENCE") == "1"
fast_mode = os.getenv("RNGD_FAST") == "1"      # .env로 켜거나, eval_answers의 --fast가 켭니다
# 늘 짧게 생각하는 단계. 일치 재확인은 시험 16개에서 EXAONE보다 덜 막고 빨라서 120b low로 정했습니다
LOW_STEPS = frozenset({"일치 재확인"})
_LOG_FIELDS = ["time", "step", "model", "seconds", "input_tokens", "output_tokens"]


class LLMFormatError(RuntimeError):
    pass


_log_lock = threading.Lock()      # 보고서의 답변 방향을 두 개씩 동시에 만들 때 줄이 섞이지 않게 합니다


def log_call(step: str, model: str, seconds: float, usage: dict | None = None) -> None:
    LOG_PATH.parent.mkdir(exist_ok=True)
    usage = usage or {}
    with _log_lock:
        is_new = not LOG_PATH.exists()
        with LOG_PATH.open("a", newline="", encoding="utf-8-sig" if is_new else "utf-8") as f:
            writer = csv.writer(f)
            if is_new:
                writer.writerow(_LOG_FIELDS)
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
    simple = step in FAST_STEPS or (fast_evidence and step == "근거 확인")
    low = step in LOW_STEPS or (fast_mode and simple)
    effort = "low" if low and model == settings.llm_model else None

    def record(message):
        # 서버가 요청과 다른 모델로 답할 수 있어서 응답에 적힌 이름을 남깁니다
        answered = message.response_metadata.get("model_name") or model
        log_call(step, f"{answered} (low)" if effort else answered, time.perf_counter() - start, message.usage_metadata)
        return message.text

    chain = prompt | get_llm(model, effort) | RunnableLambda(record) | RunnableLambda(lambda text: parse_json(text, schema))
    for attempt in range(2):
        start = time.perf_counter()
        try:
            return chain.invoke(values)
        except LLMFormatError:
            if attempt:
                raise
