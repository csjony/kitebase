from kitebase.chunk import chunk_markdown

DOC = """---
title: Deploys
---
# Deploys

Intro line.

## Rolling back

Run redeploy.

```sh
# not a heading
make undo
```

### Migrations

Keep the schema.
"""


def test_heading_paths_and_title():
    p = chunk_markdown(DOC)
    assert p.title == "Deploys"
    assert [c.heading for c in p.chunks] == [
        "Deploys",
        "Deploys > Rolling back",
        "Deploys > Rolling back > Migrations",
    ]


def test_code_fence_comment_is_not_a_heading():
    p = chunk_markdown(DOC)
    assert "# not a heading" in p.chunks[1].text


def test_line_numbers_point_at_the_file():
    lines = DOC.splitlines()
    for c in chunk_markdown(DOC).chunks:
        body_first = c.text.split("\n\n", 1)[1].splitlines()[0]
        assert lines[c.line_start - 1] == body_first
        assert lines[c.line_end - 1].strip() == c.text.splitlines()[-1].strip()


def test_long_sections_split_on_paragraphs():
    long = "# T\n\n" + "\n\n".join(f"Paragraph {i} " + "word " * 40 for i in range(12))
    chunks = chunk_markdown(long, max_chars=600).chunks
    assert len(chunks) > 2
    assert all(c.heading == "T" for c in chunks)
    assert all(len(c.text) < 1200 for c in chunks)


def test_every_kind_of_code_fence_hides_its_comments():
    tildes = "~~~sh\n# one\n```\n# two\n~~~"
    indented = "  ```py\n  # three\n  ```"
    nested = "````md\n```\n# four\n```\n````"
    doc = f"# T\n\n{tildes}\n\n{indented}\n\n{nested}\n\n## Real\n\nx\n"
    assert [c.heading for c in chunk_markdown(doc).chunks] == ["T", "T > Real"]


def test_a_long_table_is_split_too():
    table = "# T\n\n" + "\n".join(f"| row {i} | {'x' * 60} |" for i in range(400))
    chunks = chunk_markdown(table).chunks
    assert max(len(c.text) for c in chunks) < 3000
    assert chunks[-1].line_end == 402
