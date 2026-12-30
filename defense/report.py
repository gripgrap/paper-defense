"""진단 보고서를 만듭니다."""
from .evidence import location, plain_reason, shown_reason
from .judge import CONTRADICTION, NO_EVIDENCE, REFERENCE_DIFFERS, SUPPORTED

FIXED = "고쳐서 일치"
FIRST_TRY = "처음부터 일치"
NO_ANSWER = "답변하지 못함"
FRAME_NOTE = "빈칸은 내 말로 채우세요. 이미 위 문장에 있는 내용이면 지워도 됩니다."
TRANSLATION_NOTE = "답변 틀의 논문 내용은 아래 원문의 자동 번역입니다."
_TAGS = {CONTRADICTION: "모순이 남음", REFERENCE_DIFFERS: REFERENCE_DIFFERS, NO_EVIDENCE: NO_EVIDENCE}
_ORDER = ["모순이 남음", REFERENCE_DIFFERS, NO_EVIDENCE, NO_ANSWER, FIXED, FIRST_TRY]     # 급한 것부터


def describe_turn(turn: dict) -> list[str]:
    # 확인할 내용이 없던 답변은 내부 판정이 '근거 없음'이지만, 찾지 않았으므로 기록에는 답하지 못했다고 씁니다
    lines = [f"판정: {NO_ANSWER if turn.get('no_claim') else turn['verdict']}"]
    for f in turn["findings"]:
        lines.append(f"- 주장: {f['claim']} ({f['relation']})")
        if f["evidence"]:
            lines.append(f"  - {location(f['evidence'])}: “{f['evidence']['quote']}”")
            if shown_reason(f):
                lines.append(f"  - {shown_reason(f)}")
    if turn["note"]:
        lines.append(f"- {turn['note']}")
    return lines


def _locations(turns: list[dict]) -> list[str]:
    found = [location(f["evidence"]) for turn in turns for f in turn["findings"] if f["evidence"]]
    return list(dict.fromkeys(found))


def lead_evidence(turn: dict) -> dict | None:
    """판정을 이끈 근거 하나. 결과 화면이 논문 그림을 그릴 때 씁니다."""
    order = {"어긋남": 0, "일치": 1}
    found = sorted((f for f in turn["findings"] if f["evidence"]), key=lambda f: order.get(f["relation"], 2))
    if not found:
        return None
    evidence = found[0]["evidence"]
    return {"relation": found[0]["relation"], "paper_id": evidence.get("paper_id", ""), "page": evidence["page"],
            "quote": evidence["quote"], "location": location(evidence)}


def reread_page(turn: dict, guide: dict | None, basis: dict | None) -> int | None:
    """결과 화면 '다시 읽을 쪽'에 표시할 내 논문 쪽 하나. 판정 근거 → 답변에 쓸 논문 문장의 첫 번째 → 질문을 만든 근거 문장 순서입니다.
    근거 없음으로 끝난 질문은 판정 근거가 없어서 뒤의 둘을 씁니다. 참고문헌 쪽은 쓰지 않습니다."""
    order = {"어긋남": 0, "일치": 1}
    found = sorted((f for f in turn["findings"] if f["evidence"] and f["evidence"]["role"] == "main"),
                   key=lambda f: order.get(f["relation"], 2))
    if found:
        return found[0]["evidence"]["page"]
    page = next((s["page"] for s in guide["sentences"] if s.get("where") == "논문" and s.get("page")), None) if guide else None
    if page:
        return page
    if basis and basis.get("role") == "main":
        return basis["page"]
    return None


def report_items(history: list[dict]) -> list[dict]:
    items = []
    for number, item in enumerate(history, 1):
        # 분류는 확인할 내용이 있던 마지막 답변으로 정합니다. 모순 뒤에 '모르겠어'라고 해도 모순이 남습니다
        answered = [t for t in item["turns"] if not t.get("no_claim")] or item["turns"]
        first, last = item["turns"][0], answered[-1]
        if last.get("no_claim"):
            tag = NO_ANSWER
        else:
            tag = _TAGS.get(last["verdict"]) or (FIRST_TRY if len(item["turns"]) == 1 else FIXED)
        items.append({"number": number, "topic": item["topic"], "question": item["question"], "tag": tag,
                      "first_answer": first["answer"], "last_answer": last["answer"], "evidence": lead_evidence(last),
                      "locations": _locations(item["turns"]),
                      "reread_page": reread_page(last, item.get("guide"), item.get("basis")),
                      "advice": item.get("advice", ""), "guide": item.get("guide"), "partial": last["partial"]})
    return sorted(items, key=lambda i: _ORDER.index(i["tag"]))


def needs_work(item: dict) -> bool:
    return item["tag"] not in (FIXED, FIRST_TRY)


def where(item: dict) -> str:
    """보고서 md와 PDF의 '근거 위치'."""
    if item["tag"] == NO_ANSWER:
        return "답변에 확인할 내용이 없어 찾지 않음"
    return ", ".join(item["locations"]) or "뒷받침하는 문장을 찾지 못함"


def correction_text(correction: dict) -> str:
    """판정 때 쓴 이유와 위치. 이유를 쓸 수 없으면 원문과 위치입니다."""
    if correction["reason"]:
        return f"{plain_reason(correction['reason'])} ({correction['location']})"
    return f"“{correction['quote']}” ({correction['location']})"


def guide_lines(item: dict) -> list[str]:
    """'이렇게 답하세요', 답변 틀, 답변에 쓸 논문 문장. 결과 화면, PDF와 같은 순서입니다.
    아직 만들지 않은 예전 기록은 advice를 그대로 씁니다."""
    guide = item.get("guide")
    if guide is None:
        return [f"**이렇게 답하세요:** {item['advice']}", ""]
    lines = ["**이렇게 답하세요**", ""] + [f"{n}. {tip}" for n, tip in enumerate(guide["tips"], 1)] + [""]
    if guide.get("correction"):
        lines += ["**바로잡을 부분**", "", f"{correction_text(guide['correction'])}", ""]
    if guide["frame"]:
        lines += ["**답변 틀**", "", " ".join(part["text"] for part in guide["frame"]), "", FRAME_NOTE, ""]
    if guide["sentences"]:
        lines += ["**답변에 쓸 논문 문장**", ""] + ([TRANSLATION_NOTE, ""] if guide["frame"] else [])
        lines += [f"- “{s['quote']}” ({s['location']})" for s in guide["sentences"]] + [""]
    return lines


def make_report(history: list[dict]) -> str:
    items = report_items(history)
    lines = ["# 진단 보고서", "", f"답변 {len(items)}개 중 {sum(map(needs_work, items))}개를 더 준비해야 합니다.", ""]
    for i in items:
        lines += [f"## {i['topic']}: {i['tag']}", "", f"**질문:** {i['question']}", "",
                  f"**처음 답변:** {i['first_answer']}", "",
                  f"**근거 위치:** {where(i)}", ""]
        if i["partial"]:
            lines += ["중요한 내용만 확인했습니다. 답변의 나머지는 직접 확인하세요.", ""]
        if i["tag"] != FIRST_TRY:
            lines += guide_lines(i)
    lines += ["# 심문 기록", ""]
    for number, item in enumerate(history, 1):
        lines += [f"## {number}. {item['question']}", ""]
        for n, turn in enumerate(item["turns"]):
            if n:
                lines += [f"**심문관:** {turn['prompt']}", ""]
            lines += [f"**{'처음 답변' if n == 0 else f'다시 한 답변 {n}'}:** {turn['answer']}", ""]
            lines += describe_turn(turn) + [""]
    return "\n".join(lines)
