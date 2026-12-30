"""색인할 논문 목록. 화면에서 논문을 올리면 data/library.json의 목록을 대신 씁니다."""
import json
import re
from dataclasses import asdict, dataclass

from .config import settings


@dataclass(frozen=True)
class Paper:
    id: str            # 파일 이름과 메타데이터에 쓰는 짧은 이름
    title: str
    cite: str          # 근거를 보여 줄 때 쓰는 이름
    role: str          # main: 주 논문, core: 핵심 참고문헌, extra: 추가 참고문헌
    label: str = ""    # 화면에 보여 줄, 논문에서 맡은 역할
    url: str = ""
    page_offset: int = 0         # PDF 쪽수 - 인쇄 쪽수
    first_pdf_page: int = 1      # 색인할 범위 (차례와 참고문헌 목록은 뺍니다)
    last_pdf_page: int | None = None

    @property
    def filename(self) -> str:
        return f"{self.id}.pdf"


DEFAULT_PAPERS = [
    Paper("chen2018", "Neural Reading Comprehension and Beyond", "Chen(2018)", "main",
          url="https://www.cs.princeton.edu/~danqic/papers/thesis.pdf",
          page_offset=16, first_pdf_page=17, last_pdf_page=141),
    Paper("drqa2017", "Reading Wikipedia to Answer Open-Domain Questions", "DrQA(2017)", "core", "5장의 바탕",
          "https://arxiv.org/pdf/1704.00051"),
    Paper("cnn2016", "A Thorough Examination of the CNN/Daily Mail Task", "CNN/Daily Mail 분석(2016)", "core",
          "3장의 바탕", "https://arxiv.org/pdf/1606.02858"),
    Paper("coqa2018", "CoQA: A Conversational Question Answering Challenge", "CoQA(2018)", "extra", "6장의 바탕",
          "https://arxiv.org/pdf/1808.07042"),
    Paper("squad2016", "SQuAD: 100,000+ Questions for Machine Comprehension", "SQuAD(2016)", "extra", "평가 데이터",
          "https://arxiv.org/pdf/1606.05250"),
    Paper("bert2018", "BERT: Pre-training of Deep Bidirectional Transformers", "BERT(2018)", "extra", "비교 대상",
          "https://arxiv.org/pdf/1810.04805"),
]


def current_papers() -> list[Paper]:
    if settings.library_path.exists():
        return [Paper(**item) for item in json.loads(settings.library_path.read_text(encoding="utf-8"))]
    return DEFAULT_PAPERS


def save_papers(papers: list[Paper]) -> None:
    settings.library_path.parent.mkdir(parents=True, exist_ok=True)
    # 다 쓴 파일로 한 번에 바꿔서, 쓰는 도중의 파일을 읽지 않게 합니다
    temporary = settings.library_path.with_suffix(".tmp")
    temporary.write_text(json.dumps([asdict(p) for p in papers], ensure_ascii=False, indent=1), encoding="utf-8")
    temporary.replace(settings.library_path)


def question_paper(question: str, papers: list[Paper]) -> Paper | None:
    """질문에 명시된 단일 문헌만 고정한다. 연도나 답변 내용만으로 고르지 않는다."""
    if re.search(r"비교|차이|대비|서로|compare|versus", question, re.I):
        return None
    main = bool(re.search(r"학위\s*논문|내\s*논문|본\s*논문|이\s*논문", question))
    ref = bool(re.search(r"(?<![가-힣])원\s*논문|참고\s*문헌|원저|original paper", question, re.I))
    if main and ref:
        return None
    if main:
        return next((p for p in papers if p.role == "main"), None)
    explicit = [p for p in papers if any(len(x) >= 5 and x.casefold() in question.casefold()
                                        for x in (p.title, p.cite))]
    if explicit:
        return explicit[0] if len(explicit) == 1 and not (ref and explicit[0].role == "main") else None
    if not ref:
        return None
    years = set(re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", question))
    matches = []
    for paper in papers:
        if paper.role == "main":
            continue
        label = paper.cite + " " + paper.title
        if years and not any(year in label for year in years):
            continue
        names = re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", paper.cite)
        if any(re.search(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", question, re.I) for name in names):
            matches.append(paper)
    return matches[0] if len(matches) == 1 else None
