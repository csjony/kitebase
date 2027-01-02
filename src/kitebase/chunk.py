"""Split Markdown into chunks that keep their heading path and line numbers, for citations."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)


@dataclass
class Chunk:
    ordinal: int
    heading: str  # "Deploys > Rolling back"
    text: str
    line_start: int  # 1-based, inclusive
    line_end: int


@dataclass
class Parsed:
    title: str
    meta: dict[str, str] = field(default_factory=dict)
    chunks: list[Chunk] = field(default_factory=list)


def parse_front_matter(text: str) -> tuple[dict[str, str], str, int]:
    m = FRONT_MATTER.match(text)
    if not m:
        return {}, text, 0
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"')
    return meta, text[m.end() :], m.group(0).count("\n")


def chunk_markdown(text: str, max_chars: int = 900, overlap_lines: int = 1) -> Parsed:
    """Chunk by section; long sections are split on paragraph boundaries, or between two lines
    when a paragraph (a long table, a log in a code block) has none for a while.

    Each chunk starts with its heading path, so a retrieved chunk reads on its own and the
    keyword index sees the section title.
    """
    meta, body, offset = parse_front_matter(text)
    lines = body.splitlines()
    title = meta.get("title", "")
    path: list[str] = []
    sections: list[tuple[str, int, list[str]]] = []  # heading path, first line, lines
    current: list[str] = []
    start = 1
    fence = ""  # what the open code block was opened with

    def flush() -> None:
        if any(line.strip() for line in current):
            sections.append((" > ".join(path), start, current.copy()))

    for i, line in enumerate(lines, start=1):
        f = FENCE.match(line)
        if f and not fence:
            fence = f.group(1)
        elif f and f.group(1).startswith(fence) and not line.strip(" " + fence[0]):
            fence = ""
        m = None if fence or f else HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            if level == 1 and not title:
                title = m.group(2)
            path[:] = [*path[: level - 1], m.group(2)]
            current = []
            start = i + 1
        else:
            current.append(line)
    flush()

    chunks: list[Chunk] = []
    for heading, first, sec_lines in sections:
        buf: list[str] = []
        buf_start = first
        size = 0
        for j, line in enumerate(sec_lines):
            buf.append(line)
            size += len(line) + 1
            para_end = j + 1 == len(sec_lines) or not sec_lines[j + 1].strip()
            if size >= max_chars * 3 or (size >= max_chars and para_end):
                chunks.append(_make(len(chunks), heading, buf, buf_start, offset))
                keep = buf[-overlap_lines:] if overlap_lines else []
                buf_start = first + j + 1 - len(keep)
                buf = list(keep)
                size = sum(len(x) + 1 for x in buf)
        if any(x.strip() for x in buf):
            chunks.append(_make(len(chunks), heading, buf, buf_start, offset))
    return Parsed(title=title or "Untitled", meta=meta, chunks=chunks)


def _make(ordinal: int, heading: str, buf: list[str], first: int, offset: int) -> Chunk:
    # Trim blank lines but keep line numbers honest.
    lo, hi = 0, len(buf)
    while lo < hi and not buf[lo].strip():
        lo += 1
    while hi > lo and not buf[hi - 1].strip():
        hi -= 1
    body = "\n".join(buf[lo:hi])
    text = f"{heading}\n\n{body}" if heading else body
    return Chunk(ordinal, heading, text, first + lo + offset, first + hi - 1 + offset)
