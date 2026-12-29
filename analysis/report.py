"""실행별 지표와 문항별 결과를 오프라인 HTML로 비교한다."""
import argparse
from html import escape
from pathlib import Path

from .results import Run, read_run, summarize, validate_runs


STYLE = """
body{font:16px/1.6 system-ui,sans-serif;background:#f5f7fa;color:#162b44;margin:4% auto;
     width:min(94%,1050px);font-variant-numeric:tabular-nums}
h1,h2{letter-spacing:-.04em;margin-bottom:.3em} p,small{color:#486079}
section{overflow:auto}table{background:white;width:100%;border-collapse:collapse}
th,td{padding:9px 15px;text-align:left;border-bottom:1px solid #dfe5ec;white-space:nowrap}
thead{background:#183652;color:white}th{font-weight:600}
.track{background:#e2e9ed;height:8px;border-radius:4px;overflow:hidden}
.bar{height:100%;background:#107468}
.bad{color:#932f28;background:#fff2ee}.warn{color:#885113;background:#fff8dd}
@media print{body{font-size:11px;width:100%}tr{break-inside:avoid}*{print-color-adjust:exact}}
"""


def render(runs: dict[str, Run], title: str) -> str:
    validate_runs(runs)
    first = next(iter(runs.values()))
    stats = [summarize(run) for run in runs.values()]
    headers = "".join(f"<th>{escape(name)}</th>" for name in runs)
    rows = []
    for key in stats[0]:
        cells = []
        for stat in stats:
            value = stat[key]
            bar = ""
            if "/" in value:
                hits, total = map(int, value.split("/"))
                color = "#b54833" if key == "잘못된 추궁" else "#107468"
                bar = (f'<div class="track"><div class="bar" style="width:{hits/total:.2%};'
                       f'background:{color}"></div></div>')
            cells.append(f"<td>{value}{bar}</td>")
        rows.append(f"<tr><th>{key}</th>{''.join(cells)}</tr>")

    detail = []
    for number in sorted(first):
        item = first[number]
        cells = []
        for run in runs.values():
            result = run[number]
            style = "bad" if not result.passed else "warn" if result.seconds > 10 else ""
            cells.append(f'<td class="{style}">{result.status} · {escape(result.verdict)}'
                         f' · {result.seconds:g}초</td>')
        detail.append(f"<tr><th>{number} · {escape(item.expected)}</th>{''.join(cells)}</tr>")

    return f"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><style>{STYLE}</style><body>
<strong>논문 디펜스 심문관　/　평가 분석</strong>
<h1>{escape(title)}</h1>
<p>{len(runs)}개 실행 · 각 {len(first)}문항 · 문항 번호, 기대 판정, 허용 쪽수 일치 확인</p>
<section><table><thead><tr><th>평가 지표</th>{headers}</tr></thead>
<tbody>{''.join(rows)}</tbody></table></section>
<small>잘못된 추궁은 일치를 모순으로 판정한 건수입니다. 시간 평균과 중앙값에서만 오류를 제외합니다.
인용문 존재는 해당 쪽에서 일치한 인용 수이며, 주장과의 관련성은 별도 검토합니다.</small>
<h2>문항별 판정과 소요 시간</h2>
<p>붉은색은 오답·오류, 노란색은 10초를 넘긴 정답입니다. 근거 미달은 판정만 맞은 경우입니다.</p>
<section><table><thead><tr><th>번호 · 기대 판정</th>{headers}</tr></thead>
<tbody>{''.join(detail)}</tbody></table></section></body></html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", nargs=2, action="append", required=True, metavar=("실행명", "상세CSV"))
    parser.add_argument("--title", default="실행별 판정 품질과 응답 속도")
    parser.add_argument("--out", type=Path, default=Path("logs/analysis/report.html"))
    args = parser.parse_args()
    try:
        runs = {}
        for name, path in args.run:
            if name in runs:
                raise ValueError("실행명이 중복됩니다")
            runs[name] = read_run(Path(path))
        if args.out.suffix.lower() != ".html":
            raise ValueError("출력 파일은 .html이어야 합니다")
        report = render(runs, args.title)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
        print(args.out.resolve())
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
