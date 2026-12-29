"""12월 28~29일 공유 기록의 상세 CSV와 단계별 호출을 연결한다."""
import argparse
import csv
import io
import json
import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .results import Run, read_run, summarize, validate_runs


@dataclass
class Trial:
    time: str
    model: str
    mode: str
    items: Run
    calls: dict[int, list[dict]]
    pages: dict[int, list[int]]

    def steps(self, name: str) -> list[float]:
        return [float(c["seconds"]) for batch in self.calls.values() for c in batch if c["step"] == name]


def link_calls(start: datetime, items: Run, calls: list[dict]) -> dict[int, list[dict]]:
    # 상세 CSV 순서와 호출 횟수로 나눈 후 각 문항의 시작 단계와 종료 시각을 교차 검증한다.
    stream = iter(c for c in calls if c["time"] >= start.isoformat())
    elapsed = 0
    groups = {}
    for number, item in items.items():
        batch = [next(stream, None) for _ in range(item.calls)]
        elapsed += item.seconds
        if not batch or None in batch or batch[0]["step"] != "주장 추출":
            raise ValueError(f"{start} {number}번 호출 경계 확인 필요")
        end = datetime.fromisoformat(batch[-1]["time"])
        if abs((end - start).total_seconds() - elapsed) > 3:
            raise ValueError(f"{start} {number}번 호출 시각 불일치")
        groups[number] = batch
    return groups


def classify(groups: dict[int, list[dict]]) -> tuple[str, str]:
    calls = [c for batch in groups.values() for c in batch]
    primary = {"주장 추출", "검색어 바꾸기", "근거 확인", "판정"}
    models = {c["model"].removesuffix(" (low)").split("/")[-1] for c in calls if c["step"] in primary}
    if models == {"gpt-oss-20b"}:
        return "20B", "미확인"
    if models != {"gpt-oss-120b"}:
        raise ValueError(f"주 모델 확인 필요 {models}")
    flags = {step: {c["model"].endswith(" (low)") for c in calls if c["step"] == step}
             for step in primary}
    if (flags["주장 추출"] != {True} or flags["검색어 바꾸기"] != {True}
            or flags["판정"] != {False} or len(flags["근거 확인"]) != 1):
        raise ValueError("공유 실험과 다른 추론 설정")
    return "120B", "Low" if True in flags["근거 확인"] else "기본"


def load_trials(path: Path) -> list[Trial]:
    trials = []
    with ZipFile(path) as archive, TemporaryDirectory() as tmp:
        def records(name: str) -> list[dict]:
            return list(csv.DictReader(io.StringIO(archive.read(name).decode("utf-8-sig"))))

        calls = records("calls.csv")
        summary = records("eval_summary.csv")
        for name in sorted(archive.namelist()):
            if not name.startswith("eval_12") or not name.endswith(".csv"):
                continue
            start = datetime.strptime("2026" + name[5:16], "%Y%m%d_%H%M%S")
            if datetime(2026, 12, 28, 17, 12) <= start < datetime(2026, 12, 28, 17, 26):
                continue
            detail = Path(tmp) / "detail.csv"
            detail.write_bytes(archive.read(name))
            items = read_run(detail)
            if set(items) != set(range(1, 16)):
                raise ValueError(f"{name} 문항 확인 필요")
            groups = link_calls(start, items, calls)
            model, mode = classify(groups)
            matches = [r for r in summary if r["시각"] == start.strftime("%Y-%m-%d %H:%M")]
            score = summarize(items)["판정과 근거 정답"]
            if (len(matches) != 1 or not matches[0]["모델"].lower().endswith("-" + model.lower())
                    or matches[0]["판정과 근거 쪽이 모두 맞음"].replace(" of ", "/") != score):
                raise ValueError(f"{name} 요약과 상세 기록 불일치")
            pages = {int(r["id"]): json.loads(r["found_pages"]) for r in records(name)}
            trials.append(Trial(start.strftime("%m/%d %H:%M"), model, mode, items, groups, pages))
    return trials


def compare(trials: list[Trial]) -> list[list[Trial]]:
    # 사후 선택한 교대 실험 구간만 비교한다. 나머지는 이력으로 남긴다.
    paired = [t for t in trials if t.time in {"12/29 10:38", "12/29 10:40", "12/29 10:43", "12/29 10:45"}]
    if len(paired) != 4 or [t.mode for t in paired] != ["Low", "기본"] * 2:
        raise ValueError("12/29 교대 실행 4건과 근거 확인 설정을 확인하세요")
    validate_runs({str(i): t.items for i, t in enumerate(paired)})
    if any(x.verdict == "오류" for t in paired for x in t.items.values()):
        raise ValueError("오류 발생 실행은 별도 검토가 필요합니다")
    return [paired[1::2], paired[::2]]


def aggregate(group: list[Trial]) -> dict:
    items = [x for t in group for x in t.items.values()]
    times = [x.seconds for x in items]
    return {"근거 확인": group[0].mode, "문항 수": len(items), "판정과 근거 정답": sum(x.passed for x in items),
            "모순 탐지": sum(x.expected == x.verdict == "모순" for x in items),
            "오추궁": sum(x.expected == "일치" and x.verdict == "모순" for x in items),
            "평균 초": round(mean(times), 3), "중앙값 초": median(times),
            "10초 이내": sum(t <= 10 for t in times)}

STEPS = ["주장 추출", "검색", "근거 확인", "검색어 바꾸기", "판정", "내 논문 확인", "모순 재확인"]


def export(path: Path, out: Path) -> None:
    # 해설에는 원문 검수와 팀의 실행 메모도 포함되므로 다른 실험에 자동으로 붙이지 않는다.
    if hashlib.sha256(path.read_bytes()).hexdigest() != "a02633927b20fdcbfbe497dc5bd9a56d8d85ddf0137b7c52a83ac528c705b66a":
        raise ValueError("다른 압축본입니다. 이 해설은 원본 평가기록.zip 전용입니다.")
    trials = load_trials(path)
    groups = compare(trials)
    out.mkdir(parents=True, exist_ok=True)
    metrics = [aggregate(group) for group in groups]
    stages = []
    for step in STEPS:
        for group in groups:
            times = [v for t in group for v in t.steps(step)]
            stages.append({"단계": step, "근거 확인 설정": group[0].mode, "호출 수": len(times),
                           "호출당 초": round(mean(times), 3) if times else None,
                           "문항당 초": round(sum(times) / sum(len(t.items) for t in group), 3)})
    runs, matrix = [], []
    for t in trials:
        runs.append({"실행": t.time, "모델": t.model, "근거 확인": t.mode,
                     "단계 로그 수": sum(map(len, t.calls.values())), **summarize(t.items)})
        for number, x in t.items.items():
            matrix.append({"실행": t.time, "문항": number, "기대": x.expected, "판정": x.verdict,
                           "결과": x.status, "초": x.seconds, "쪽": str(t.pages[number]),
                           "단계": " → ".join(f"{r['step']} {float(r['seconds']):g}초" for r in t.calls[number])})
    for name, rows in [("comparison", metrics), ("steps", stages), ("runs", runs), ("items", matrix)]:
        with (out / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    source = {"metrics": metrics, "stages": stages, "runs": runs, "items": matrix}
    html = Path(__file__).with_name("archive.html").read_text(encoding="utf-8")
    data = json.dumps(source, ensure_ascii=False).replace("<", "\\u003c")
    (out / "report.html").write_text(html.replace("/*DATA*/", data), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path, default=Path("logs/analysis/1229"))
    args = parser.parse_args()
    export(args.archive, args.out)
    print((args.out / "report.html").resolve())


if __name__ == "__main__":
    main()
