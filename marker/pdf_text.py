"""Text extraction from exam PDFs.

Exam PDFs exported from a browser viewer carry several overlapping text layers,
with each character drawn three or five times. Plain text extraction returns
garbage for them. This extractor reads every word with its position, keeps one
word per position, and rebuilds the lines.

Needs PyMuPDF (`pip install pymupdf`), which is an optional dependency used only
by marker.import_papers.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import List


@dataclass
class ExtractedPdf:
    pages: list[list[str]]      # the lines of each page

    @property
    def lines(self) -> list[str]:
        return [line for page in self.pages for line in page]


def extract_pdf(path: str | Path) -> ExtractedPdf:
    """Extract de-duplicated lines of text from a PDF, page by page."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path.name}")
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise ImportError("The paper import needs PyMuPDF. Install it with: pip install pymupdf") from exc

    pages: list[list[str]] = []
    with fitz.open(str(path)) as doc:
        for page in doc:
            words = page.get_text("words")  # (x0, y0, x1, y1, word, block, line, word_no)
            # One word per position: the layers put the same word at almost the same place.
            by_position: dict = {}
            for x0, y0, _x1, _y1, word, *_ in words:
                key = (round(x0 / 4) * 4, round(y0 / 2) * 2)
                if len(word) > len(by_position.get(key, ("",))[0]):
                    by_position[key] = (word, x0, y0)
            # Group into lines. The 5pt tolerance keeps a question number, which
            # sits slightly above the baseline, on the same line as its text.
            buckets: dict = defaultdict(list)
            for word, x0, y0 in by_position.values():
                buckets[round(y0 / 5) * 5].append((x0, word))
            raw_lines = []
            for y in sorted(buckets):
                line = _collapse_artefacts(" ".join(w for _, w in sorted(buckets[y], key=lambda t: t[0])))
                if line.strip():
                    raw_lines.append(line.strip())
            pages.append(_remove_orphan_lines(raw_lines))
    return ExtractedPdf(pages)


_HAS_MARK = re.compile(r"\[\s*(?:\d+\s?½?|½|\d+\.\d+|\d+/\d+)\s*\]")

# Lines that carry the document's structure can legitimately recur on many pages.
_STRUCTURAL = re.compile(r"^(q\s?#|question\s+#|\([ivx]+\)|\[.*\]|comm?en?tary\s*:?)$")


def strip_running_lines(pages: list[list[str]], min_share: float = 0.4) -> list[str]:
    """Join the pages into one list of lines, dropping page headers and footers.

    A header or footer is a line that recurs on a large share of the pages once
    digits are ignored (so page numbers do not hide it).
    """
    def key(line: str) -> str:
        return re.sub(r"\d+", "#", line.strip().lower())

    counts = Counter(k for page in pages for k in {key(line) for line in page})
    threshold = max(3, int(len(pages) * min_share))
    running = {k for k, n in counts.items() if n >= threshold and len(k) > 3 and not _STRUCTURAL.match(k)}
    return [line for page in pages for line in page if key(line) not in running]


def _remove_orphan_lines(lines: List[str]) -> List[str]:
    """Drop short lines made only of fragments of words on the line before.

    These appear when a second text layer wraps at a different column from the
    first. A line is dropped when it has at most 4 words of 3 or more letters
    and at least 60% of them match a word on the previous line in full, or as
    its start or end.
    """
    result: List[str] = []
    for line in lines:
        words = [w for w in line.split() if len(w) >= 3]
        # A line that carries a mark is never a fragment: a short marking point can
        # share most of its words with the point above it.
        if 0 < len(words) <= 4 and result and not _HAS_MARK.search(line):
            prev_words = [w for w in result[-1].split() if len(w) >= 3]
            overlap = 0
            for w in words:
                wl = w.lower()
                for pw in prev_words:
                    pwl = pw.lower()
                    if pwl == wl or pwl.endswith(wl) or pwl.startswith(wl):
                        overlap += 1
                        break
            if overlap / len(words) >= 0.6:
                continue  # discard orphan fragment line
        result.append(line)
    return result


def _collapse_artefacts(line: str) -> str:
    """Remove repetition left over after de-duplicating by position.

    Handles consecutive duplicate words and bracket labels, short tokens
    repeated four or more times, single characters repeated five or more times,
    and word fragments left where two layers split a word at different points.
    """
    # Consecutive duplicate bracket labels: "(ii) (ii)" → "(ii)", "[6] [6]" → "[6]"
    line = re.sub(r'(\([^)]{1,10}\))( \1)+', r'\1', line)
    line = re.sub(r'(\[(?:\d+\s?½?|½)\])( ?\1)+', r'\1', line)
    # Consecutive duplicate words (e.g. "the the the the")
    line = re.sub(r'\b(\w[\w\-]*)\b( \1\b)+', r'\1', line)
    # 2–4 char token repeated 4+ times: "tototototo" → "to"
    line = re.sub(r'([a-zA-Z]{2,4})\1{3,}', r'\1', line)
    # Single char repeated 5+ times (5x layer residual): "aaaaa" → "a"
    line = re.sub(
        r'([^\s])\1{4,}',
        lambda m: m.group(1) * max(1, len(m.group(0)) // 5),
        line,
    )
    # Word fragments from split word-wrapping across layers.
    # Two patterns:
    #   a trailing suffix of the word before it, or a leading prefix of the word after it.
    # Guards: previous/next word must be >= 5 chars; fragment >= 2 chars
    # for suffix (prevents "and nd" removal) and >= 3 chars for prefix.
    words = line.split()
    result: list = []
    skip_next = False
    for i, w in enumerate(words):
        if skip_next:
            skip_next = False
            continue
        prev = result[-1] if result else ""
        nxt = words[i + 1] if i + 1 < len(words) else ""
        # Trailing suffix fragment: w is a suffix of the previous word
        if prev and len(prev) >= 5 and len(w) >= 2 and prev.lower().endswith(w.lower()):
            continue
        # Leading prefix fragment: w is a prefix of the next word
        if nxt and len(w) >= 3 and len(nxt) > len(w) and nxt.lower().startswith(w.lower()):
            skip_next = False   # keep next (it's the full word); skip current
            continue
        result.append(w)
    return " ".join(result)
