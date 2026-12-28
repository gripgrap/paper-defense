"""색인할 논문 목록. 화면에서 논문을 올리면 data/library.json의 목록을 대신 씁니다."""
import json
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
