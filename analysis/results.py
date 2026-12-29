"""eval_answers 상세 CSV를 읽어 기존 채점과 같은 기준으로 집계한다."""
import csv
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, median


@dataclass(frozen=True)
class Item:
    expected: str
    pages: tuple[int, ...]
    verdict: str
    passed: bool
    seconds: float
    calls: int
    quotes: int
    verified: int

    @property
    def status(self) -> str:
        if self.verdict == "오류":
            return "오류"
        if self.verdict != self.expected:
            return "오판"
        return "정답" if self.passed else "근거 미달"


Run = dict[int, Item]
VERDICTS = {"모순", "일치", "근거 없음", "참고문헌과 다름"}


def read_run(path: Path) -> Run:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return parse_rows(csv.DictReader(stream), path.name)


def parse_rows(rows: Iterable[dict], name: str) -> Run:
    run = {}
    for line, row in enumerate(rows, 2):
        try:
            number = int(row["id"])
            if number <= 0 or number in run:
                raise ValueError("잘못되거나 중복된 문항 번호")
            pages = json.loads(row["answer_pages"])
            if not isinstance(pages, list) or any(type(p) is not int or p < 1 for p in pages):
                raise ValueError("정답 페이지 형식 오류")
            item = Item(row["expected"], tuple(sorted(pages)), row["verdict"],
                        {"True": True, "False": False}[row["correct_with_page"]],
                        float(row["seconds"]), int(row["calls"]), int(row["quotes"]),
                        int(row["quotes_on_page"]))
            if item.expected not in VERDICTS or item.verdict not in VERDICTS | {"오류"}:
                raise ValueError("알 수 없는 판정")
            if None in row or row["error"] is None:
                raise ValueError("CSV 열 개수 오류")
            if not math.isfinite(item.seconds) or item.seconds < 0 or item.calls < 0:
                raise ValueError("시간 또는 호출 수 오류")
            if not 0 <= item.verified <= item.quotes:
                raise ValueError("인용 수 오류")
            if bool(row["error"]) != (item.verdict == "오류"):
                raise ValueError("오류 표시 불일치")
            correct = item.expected == item.verdict
            if row["correct"] != str(correct):
                raise ValueError("판정 정답 표시 불일치")
            if bool(pages) == (item.expected == "근거 없음"):
                raise ValueError("기대 판정과 정답 쪽수 불일치")
            page_matches = {"True": True, "False": False}[row["page_matches"]]
            if page_matches and not item.verified:
                raise ValueError("인용 확인 없이 근거가 적중한 것으로 표시됨")
            if item.passed != (correct and (not pages or page_matches)):
                raise ValueError("종합 정답 표시 불일치")
            run[number] = item
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{name} {line}행 확인 필요 ({exc})") from exc
    if not run:
        raise ValueError(f"{name}에 문항이 없습니다")
    return run


def validate_runs(runs: dict[str, Run]) -> None:
    if not runs:
        raise ValueError("비교할 실행이 없습니다")
    first = next(iter(runs.values()))
    for label, run in runs.items():
        if first.keys() != run.keys():
            raise ValueError(f"{label} 문항 번호가 다릅니다")
        for i, item in run.items():
            if (item.expected, item.pages) != (first[i].expected, first[i].pages):
                raise ValueError(f"{label} {i}번 정답 기준이 다릅니다. 동일 기준으로 재채점하세요.")


def summarize(run: Run) -> dict[str, str]:
    rows = list(run.values())
    times = [r.seconds for r in rows if r.verdict != "오류"]

    def count(expected: str, verdict: str) -> str:
        group = [r for r in rows if r.expected == expected]
        return f"{sum(r.verdict == verdict for r in group)}/{len(group)}" if group else "—"

    quotes = sum(r.quotes for r in rows)
    return {
        "판정과 근거 정답": f"{sum(r.passed for r in rows)}/{len(rows)}",
        "판정 정답": f"{sum(r.verdict == r.expected for r in rows)}/{len(rows)}",
        "모순 탐지": count("모순", "모순"),
        "잘못된 추궁": count("일치", "모순"),
        "근거 없음 판별": count("근거 없음", "근거 없음"),
        "인용문 존재": f"{sum(r.verified for r in rows)}/{quotes}" if quotes else "—",
        "평균 시간": f"{mean(times):.2f}초" if times else "—",
        "중앙 시간": f"{median(times):.2f}초" if times else "—",
        "10초 내 정상 완료": f"{sum(t <= 10 for t in times)}/{len(rows)}",
        "평균 호출 횟수": f"{mean(r.calls for r in rows):.1f}",
        "오류": str(len(rows) - len(times)),
    }
