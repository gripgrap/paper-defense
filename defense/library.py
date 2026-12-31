"""논문을 올리고 색인을 새로 만듭니다. 색인은 시간이 걸려서 뒤에서 돌립니다."""
import hashlib
import threading
from dataclasses import replace
from pathlib import Path

import pymupdf

from .build_index import save_chunks
from .config import settings
from .ingest import find_page_offset, load_all
from .models import get_vector_store
from .papers import Paper, current_papers, save_papers

MIN_REFERENCES, MAX_REFERENCES = 2, 5
CORE_REFERENCES = 2
MAX_FILE_BYTES = 50 * 1024 * 1024


class UploadError(ValueError):
    pass


class Library:
    def __init__(self):
        self._lock = threading.Lock()
        self.indexing = False
        self.error = ""

    def status(self) -> dict:
        """state: indexing(만드는 중), ready(심문 가능), empty(색인이 없거나 목록과 다름)"""
        papers = current_papers()
        # 색인을 만드는 동안에는 저장소가 비었다가 채워지므로 읽지 않습니다
        metadatas = [] if self.indexing else get_vector_store().get(include=["metadatas"])["metadatas"]
        pages: dict[str, set[int]] = {}
        for m in metadatas:
            pages.setdefault(m["paper_id"], set()).add(m["pdf_page"])
        ready = set(pages) == {p.id for p in papers}
        return {
            "state": "indexing" if self.indexing else "ready" if ready else "empty",
            "error": self.error,
            "papers": [{"id": p.id, "title": p.title, "role": p.role, "label": p.label, "url": p.url,
                        "page_offset": p.page_offset, "pages": len(pages.get(p.id, ()))} for p in papers],
        }

    def replace(self, main: tuple[str, bytes] | None, references: list[tuple[str, bytes]]) -> None:
        """올린 파일로 바꾸고 색인을 시작합니다. 올리지 않은 쪽은 그대로 둡니다."""
        if len(references) > MAX_REFERENCES:
            raise UploadError(f"참고문헌은 {MAX_REFERENCES}편까지 올릴 수 있습니다.")
        if not self._lock.acquire(blocking=False):
            raise UploadError("논문을 읽는 중입니다. 끝난 뒤에 다시 올려 주세요.")
        try:
            papers = current_papers()
            new_main = [_save(*main, role="main")] if main else [p for p in papers if p.role == "main"]
            if references:
                new_references = [_save(name, data, role="core" if i < CORE_REFERENCES else "extra")
                                  for i, (name, data) in enumerate(references)]
            else:
                new_references = [p for p in papers if p.role != "main"]
            new = new_main + new_references
            if len({p.id for p in new}) != len(new):
                raise UploadError("같은 PDF가 두 번 들어 있습니다.")
            save_papers(new)
            self.indexing, self.error = True, ""
            threading.Thread(target=self._index, args=(papers, new), daemon=True).start()
        except BaseException:
            self.indexing = False
            self._lock.release()
            raise

    def _index(self, old: list[Paper], new: list[Paper]) -> None:
        try:
            _, chunks = load_all()
            empty = [p.title for p in new if not any(c.metadata["paper_id"] == p.id for c in chunks)]
            if empty:
                raise UploadError(f"글자를 읽을 수 없는 PDF입니다: {', '.join(empty)}")
            save_chunks(chunks)
        except Exception as e:      # 뒤에서 도는 작업이라 화면에 보여 줄 수 있게 남겨 둡니다
            save_papers(old)
            self.error = str(e) if isinstance(e, UploadError) else f"논문을 읽지 못했습니다: {type(e).__name__}: {e}"
        finally:
            self.indexing = False
            self._lock.release()


def _save(name: str, data: bytes, role: str) -> Paper:
    title = Path(name.replace("\\", "/")).stem or "제목 없는 논문"
    if len(data) > MAX_FILE_BYTES:
        raise UploadError(f"50MB보다 큰 파일입니다: {title}")
    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass or not len(pdf):
                raise UploadError(f"열 수 없는 PDF입니다: {title}")
    except pymupdf.FileDataError as e:
        raise UploadError(f"PDF 파일이 아닙니다: {title}") from e
    paper = Paper(f"up-{hashlib.sha256(data).hexdigest()[:12]}", title, title, role)
    settings.papers_dir.mkdir(parents=True, exist_ok=True)
    path = settings.papers_dir / paper.filename
    path.write_bytes(data)
    return replace(paper, page_offset=find_page_offset(path)) if role == "main" else paper
