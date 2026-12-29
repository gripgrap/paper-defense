import pymupdf

from defense.page_image import find_words, lost_exponents, render


def make_pdf(path):
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 200), "The gap is small and our perfor-")
    page.insert_text((72, 220), "mance is not far behind.")
    page.insert_text((72, 400), "No aligned")
    page.insert_text((300, 400), "59.4 (-19.4)")
    pdf.save(path)
    return str(path)


def test_finds_quote_across_lines_and_table_cells(tmp_path):
    page = pymupdf.open(make_pdf(tmp_path / "a.pdf"))[0]
    assert len(find_words(page, "our performance is not far behind")) == 2
    assert len(find_words(page, "No aligned / 59.4 (-19.4)")) == 1
    assert find_words(page, "논문에 없는 문장") == [] and find_words(page, "") == []


def test_page_keeps_full_height_and_reports_where_the_quote_is(tmp_path):
    path = make_pdf(tmp_path / "a.pdf")
    page, found, top = render(path, 0, "our performance is not far behind", "bad", False)
    plain, missing, start = render(path, 0, "논문에 없는 문장", "bad", False)
    cover, *_ = render(path, 0, "", "bad", True)
    assert found and not missing and start == 0
    # 좌우만 글까지 잘라서 표지보다 좁고 글자가 큽니다. 위아래는 자르지 않습니다
    image, whole = pymupdf.Pixmap(page), pymupdf.Pixmap(cover)
    assert abs(image.width - whole.width) <= 1 and image.height > whole.height
    assert image.height == pymupdf.Pixmap(plain).height
    assert 0.2 < top < 0.3      # 210pt 근처의 두 줄, 쪽 높이 842pt


def test_exponent_read_as_part_of_the_number(tmp_path):
    page = pymupdf.open().new_page()
    page.insert_text((72, 100), "map the bigrams to 2", fontsize=11)
    page.insert_text((72 + pymupdf.get_text_length("map the bigrams to 2", fontsize=11), 95), "24", fontsize=7)
    page.insert_text((72, 140), "F1 is 78.8 on 2016 data", fontsize=11)
    assert lost_exponents(page) == {"224"}
