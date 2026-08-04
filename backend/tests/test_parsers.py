from backend.rag.document_loader import _split_heading_sections, parse_document


def test_markdown_parser_recognizes_headings():
    parsed = parse_document("demo.md", "# 总则\n这是总则。\n## 请假\n提前申请。".encode("utf-8"))
    assert len(parsed.sections) == 2
    assert parsed.sections[0].heading == "总则"
    assert parsed.sections[1].heading == "请假"


def test_affiliation_and_page_header_are_not_headings():
    sections = _split_heading_sections(
        "2．福建农林大学机电工程学院，福建省 福州市 350028)\n"
        "作者单位信息\n"
        "2 Journal of Frontiers 2025\n"
        "页眉信息\n"
        "2.1 系统架构设计\n"
        "系统使用状态机存储文档处理状态。"
    )
    assert len(sections) == 2
    assert sections[0].heading is None
    assert sections[1].heading == "2.1 系统架构设计"
    assert "福建农林大学" in sections[0].text


def test_percentage_metric_is_not_a_heading():
    sections = _split_heading_sections("91.92%\n0.335\n10.13335/j.1000-3673.pst.2025.1205\n这是实验准确率。")
    assert len(sections) == 1
    assert sections[0].heading is None
