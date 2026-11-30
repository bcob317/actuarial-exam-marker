"""Turns the text of an exam paper and its examiners' report into structured parts.

Question paper layout:

    1  <question text> [6]
    2  <scenario>
    (i) <part text> [3]
    (ii) <part text> [3]
    [Total 6]

Examiners' report layout, after a "Solutions for ..." line:

    Q2
    (i)
    <marking point, which may wrap over
    several lines before its mark> [1]
    <another point>
    [½]
    [Marks available 5½, maximum 3]
    (ii)
    ...
    [Total 6]
    Commentary:
    <examiners' remarks>

Every part of a solution ends with a "Marks available ..., maximum ..." line.
That line closes the part, gives its maximum, and gives the total its marking
points should add up to, which the importer checks.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ── Marks ────────────────────────────────────────────────────────────────────

_NUMBER = r"\d+\s?½|½|\d+\.\d+|\d+/\d+|\d+"


def parse_marks(text: str) -> float | None:
    """Parse a mark as written in a paper: 2, ½, 1½, 1 ½, 1.5 or 1/2."""
    text = text.strip()
    if text == "½":
        return 0.5
    m = re.fullmatch(r"(\d+)\s?½", text)
    if m:
        return int(m.group(1)) + 0.5
    m = re.fullmatch(r"(\d+)/(\d+)", text)
    if m:
        return int(m.group(1)) / int(m.group(2)) if int(m.group(2)) else None
    try:
        return float(text)
    except ValueError:
        return None


_ROMAN = r"(?:x{0,2}(?:ix|iv|v?i{0,3}))"
_PART_LINE = re.compile(rf"^\(({_ROMAN})\)\s*(.*)$", re.IGNORECASE)
_MARK = re.compile(rf"\[\s*({_NUMBER})\s*\]")
_TOTAL = re.compile(r"\[(?:\w+\s+)?Total\s+(\d+)\]", re.IGNORECASE)


def _part_label(line: str) -> tuple[str, str] | None:
    """If a line starts with a part label such as "(ii)", return ("(ii)", the rest of the line)."""
    m = _PART_LINE.match(line.strip())
    if not m or not m.group(1):
        return None
    return f"({m.group(1).lower()})", m.group(2).strip()


# ── Question paper ───────────────────────────────────────────────────────────

@dataclass
class PaperPart:
    label: str | None           # "(i)", or None for a question with no parts
    marks: float | None
    text: str


@dataclass
class PaperQuestion:
    number: int
    stem: str                   # scenario or lead-in before the parts; "" if none
    parts: list[PaperPart]
    total: float | None


_MONTH = re.compile(r"^(january|february|march|april|may|june|july|august|september|october|november|december)\b", re.IGNORECASE)
_QUESTION_START = re.compile(r"^(\d{1,2})\s+(\S.*)$")
_BARE_NUMBER = re.compile(r"^\d{1,2}$")
MAX_QUESTIONS = 20


def parse_question_paper(lines: list[str]) -> list[PaperQuestion]:
    """Split a question paper into questions and parts.

    A question starts at a line that begins with its number, or at a number on a
    line of its own followed by text. Numbers must rise by one each time, which
    keeps figures inside a question from being mistaken for the next question.
    """
    blocks: list[tuple[int, list[str]]] = []
    current: list[str] | None = None
    expected = 1
    pending = False            # the expected number appeared on a line of its own

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        starts = None
        if pending:
            pending = False
            if not _MONTH.match(line):
                starts = line
        if starts is None:
            if _BARE_NUMBER.match(line) and int(line) == expected:
                pending = True
                continue
            m = _QUESTION_START.match(line)
            if m and int(m.group(1)) == expected and not _MONTH.match(m.group(2)):
                starts = m.group(2).strip()
        if starts is not None and expected <= MAX_QUESTIONS:
            current = [starts]
            blocks.append((expected, current))
            expected += 1
            continue
        if current is not None:
            current.append(line)

    return [_parse_question_block(number, block) for number, block in blocks]


def _strip_marks(text: str) -> str:
    text = re.sub(rf"\s*\[(?:(?:\w+\s+)?Total\s+)?(?:{_NUMBER})\]\s*", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_question_block(number: int, lines: list[str]) -> PaperQuestion:
    full = " ".join(lines)
    total_match = _TOTAL.search(full)
    total = float(total_match.group(1)) if total_match else None

    stem_lines: list[str] = []
    parts: list[PaperPart] = []
    label: str | None = None
    buffer: list[str] = []
    seen: set[str] = set()

    def flush() -> None:
        nonlocal label, buffer
        if label is not None:
            text = " ".join(buffer).strip()
            marks = _MARK.findall(_TOTAL.sub("", text))
            parts.append(PaperPart(label, parse_marks(marks[-1]) if marks else None, _strip_marks(text)))
        label, buffer = None, []

    for line in lines:
        found = _part_label(line)
        # A label only starts a part the first time it appears, so a "(i)" inside
        # a later part's wording is not taken as a new part.
        if found and found[0] not in seen:
            flush()
            label = found[0]
            seen.add(label)
            buffer = [found[1]] if found[1] else []
        elif label is not None:
            buffer.append(line)
        else:
            stem_lines.append(line)
    flush()

    if not parts:
        marks = _MARK.findall(_TOTAL.sub("", full))
        own = parse_marks(marks[-1]) if marks else total
        return PaperQuestion(number, "", [PaperPart(None, own, _strip_marks(full))], total if total is not None else own)
    return PaperQuestion(number, _strip_marks(" ".join(stem_lines)), parts, total)


# ── Examiners' report ────────────────────────────────────────────────────────

@dataclass
class ReportPoint:
    text: str
    marks: float
    lines: int = 1              # how many lines of the report the point ran over


@dataclass
class ReportPart:
    question: int
    label: str | None
    points: list[ReportPoint] = field(default_factory=list)
    available: list[float] = field(default_factory=list)   # the figures on the "Marks available" line
    maximum: float | None = None
    closed: bool = False        # its "Marks available" line was found
    rules: list[str] = field(default_factory=list)          # special marking rules, with their wording masked
    stray_marks: int = 0        # mark brackets with no text to attach to
    dropped_lines: int = 0      # lines of text that ended up in no marking point

    @property
    def extracted_total(self) -> float:
        return sum(p.marks for p in self.points)

    @property
    def marks_available(self) -> float | None:
        """The marks available, when the line gives one figure (repeats of it count as one)."""
        return self.available[0] if len(set(self.available)) == 1 else None

    @property
    def ambiguous_available(self) -> bool:
        return len(set(self.available)) > 1


_SOLUTIONS = re.compile(r"solutions?\s+for\b", re.IGNORECASE)
_Q_HEADER = re.compile(r"^(?:Q|Question)\s?(\d{1,2})$", re.IGNORECASE)
_COMMENTARY = re.compile(r"^Comm?en?tary\b", re.IGNORECASE)
_AVAILABLE = re.compile(r"\[(?:Total\s+)?marks\s*available(.*?)max(?:imum)?\b\s*(.*?)\]", re.IGNORECASE)
_TOTAL_LINE = re.compile(r"^\[(?:\w+\s+)?Total\s+\d+\]\s*$", re.IGNORECASE)
_OTHER_BRACKET = re.compile(r"\[([^\[\]]*[A-Za-z][^\[\]]*)\]")
_RULE_WORDS = ("marks", "mark", "each", "max", "maximum", "for", "up", "to", "per", "total", "available")


def mask_rule(text: str) -> str:
    """Keep the shape of a marking rule ("½ each, max N") while hiding any other wording."""
    text = re.sub(r"[A-Za-z]+", lambda m: m.group(0).lower() if m.group(0).lower() in _RULE_WORDS else "…", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_report(lines: list[str], structure: dict[int, list[str | None]]) -> list[ReportPart]:
    """Extract the marking points of every part of an examiners' report.

    `structure` gives, for each question number in the paper, its part labels in
    order ([None] for a question with no parts). It decides what counts as a
    part heading: a label is taken as a new part only when it is the next label
    the paper expects and the part before it has been closed by its "Marks
    available" line. A "(ii)" in the middle of a solution is therefore read as
    text.

    A marking point is all the text up to a mark in square brackets. It may run
    over several lines, and the mark may sit on a line of its own.
    """
    start = next((i + 1 for i, line in enumerate(lines) if _SOLUTIONS.search(line)), 0)
    parts: list[ReportPart] = []
    question: int | None = None
    part: ReportPart | None = None
    next_index = 0                       # position in structure[question] of the next expected part
    buffer: list[str] = []
    in_commentary = False

    def open_part(label: str | None) -> None:
        nonlocal part, next_index, buffer, in_commentary
        part = ReportPart(question, label)
        parts.append(part)
        next_index += 1
        buffer = []
        in_commentary = False

    def can_open() -> bool:
        return question is not None and (part is None or part.closed or part.question != question)

    for raw in lines[start:]:
        line = raw.strip()
        if not line:
            continue

        m = _Q_HEADER.match(line)
        if m and int(m.group(1)) in structure and (question is None or int(m.group(1)) > question):
            if part is not None and not part.closed:
                part.dropped_lines += len(buffer)
            question, next_index, buffer, in_commentary = int(m.group(1)), 0, [], False
            if structure[question] == [None]:
                open_part(None)
            else:
                part = None
            continue
        if question is None:
            continue

        labels = structure[question]
        found = _part_label(line)
        expected = found is not None and next_index < len(labels) and found[0] == labels[next_index]
        # Some parts have no "Marks available" line. A label alone on its line, in
        # the right order, still starts the next part; the unclosed one is reported.
        alone = found is not None and not found[1] and part is not None
        if expected and (can_open() or alone):
            if part is not None and not part.closed:
                part.dropped_lines += len(buffer)
            open_part(found[0])
            line = found[1]
            if not line:
                continue

        closing = _AVAILABLE.search(line)
        if closing:
            line = line[:closing.start()].strip()      # any text before it still belongs to the part
        elif _TOTAL_LINE.match(line):
            continue
        elif _COMMENTARY.match(line):
            in_commentary = True
            continue

        if line and not in_commentary and part is not None and not part.closed:
            for rule in _OTHER_BRACKET.findall(line):
                part.rules.append(mask_rule(rule))
            # Split the line at each mark: the text before a mark completes a point.
            position = 0
            for mark in _MARK.finditer(line):
                value = parse_marks(mark.group(1))
                text = " ".join(buffer + [line[position:mark.start()].strip()]).strip()
                position = mark.end()
                if value is None:
                    continue
                if text:
                    part.points.append(ReportPoint(text, value, lines=len(buffer) + 1))
                else:
                    part.stray_marks += 1
                buffer = []
            rest = line[position:].strip()
            if rest:
                buffer.append(rest)

        if closing:
            if part is not None and not part.closed:
                figures = [v for v in (parse_marks(n) for n in re.findall(_NUMBER, closing.group(1))) if v is not None]
                maximum = re.findall(_NUMBER, closing.group(2))
                part.available = figures
                part.maximum = parse_marks(maximum[0]) if maximum else None
                part.closed = True
                part.dropped_lines += len(buffer)
            buffer, in_commentary = [], False

    if part is not None and not part.closed:
        part.dropped_lines += len(buffer)
    return parts
