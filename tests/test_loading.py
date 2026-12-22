from docx import Document as Docx

from docsrag.loading import Block, clean_markdown, load_file, load_folder, table_to_text


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return load_file(path, name)


def test_markdown_structure(tmp_path):
    document = write(
        tmp_path, "a.md", "---\ntitle: 'Travel'\n---\n## Hotels\n\nBook early.\n\n- one\n- two\n"
    )
    assert document.title == "Travel"
    assert document.blocks == [
        Block("heading", "Hotels", 2),
        Block("text", "Book early."),
        Block("list", "one"),
        Block("list", "two"),
    ]


def test_text_inside_details_is_not_lost(tmp_path):
    """The Markdown parser skips the contents of raw HTML blocks. 37 chunks of the sample
    handbook, including the pension rate, were missing before this was handled."""
    document = write(
        tmp_path,
        "a.md",
        "# Pension\n\n<details>\n<summary>Rates</summary>\n\n- We pay 4%\n</details>\n",
    )
    assert Block("list", "We pay 4%") in document.blocks


def test_site_generator_syntax_is_removed():
    text, title = clean_markdown(
        '---\ntitle: "T"\n---\n{{< label name="x" >}}\n## Red{.danger #red}\n<!-- todo -->\nBody'
    )
    assert title == "T"
    assert text.split() == ["##", "Red", "Body"]


def test_table_keeps_rows_and_columns():
    html = "<table><tr><th>Level</th><th>Days</th></tr><tr><td>High</td><td>30</td></tr></table>"
    assert table_to_text(html) == "Level | Days\nHigh | 30"


def test_docx(tmp_path):
    docx = Docx()
    docx.add_heading("Leave", level=1)
    docx.add_paragraph("Everyone receives twenty five days of paid leave each year.")
    docx.save(tmp_path / "leave.docx")
    document = load_file(tmp_path / "leave.docx", "leave.docx")
    assert document.title == "Leave"
    assert "twenty five days" in document.blocks[-1].text


def test_pdf(tmp_path):
    (tmp_path / "policy.pdf").write_bytes(minimal_pdf("Laptops are replaced every 3 years."))
    document = load_file(tmp_path / "policy.pdf", "policy.pdf")
    assert document.blocks == [
        Block("heading", "Page 1", 1),
        Block("text", "Laptops are replaced every 3 years."),
    ]


def test_folder_skips_other_files(tmp_path):
    (tmp_path / "a.md").write_text("# A\n\nText here.")
    (tmp_path / "image.png").write_bytes(b"")
    assert [document.doc_id for document in load_folder(tmp_path)] == ["a.md"]


def minimal_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    output, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(output)
    output += b"xref\n0 6\n0000000000 65535 f \n"
    output += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return output + b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % start
