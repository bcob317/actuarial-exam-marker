"""Originality check: does any public text share a long run of words with a reference corpus?

    python -m marker.originality                      check data/public/questions
    python -m marker.originality --dir data/public/review

For every public question (its scenario, question and marking scheme) and every
answer file found beside it, this reports the longest run of consecutive words
that also appears somewhere in the reference corpus: the question files, held
drafts and imported documents of the other data mode.

It prints an id and a number for each item, never any text. A run longer than
the limit (8 words by default) fails the check.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from . import REPO_ROOT
from .schema import data_dir

DEFAULT_LIMIT = 8
MAX_RUN = 40
_WORD = re.compile(r"[a-z0-9½]+(?:'[a-z]+)?")


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("’", "'"))


class Corpus:
    """Every run of 1 to MAX_RUN consecutive words in a body of text."""

    def __init__(self, texts: list[str]) -> None:
        self.word_count = 0
        self._runs: list[set[tuple[str, ...]]] = [set() for _ in range(MAX_RUN + 1)]
        for text in texts:
            tokens = words(text)
            self.word_count += len(tokens)
            for n in range(1, MAX_RUN + 1):
                self._runs[n].update(tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1))

    def longest_overlap(self, text: str) -> tuple[int, int]:
        """The longest run of words in `text` that is also in the corpus: (length, word position)."""
        tokens = words(text)
        best, where = 0, -1
        for n in range(1, MAX_RUN + 1):
            hit = next((i for i in range(len(tokens) - n + 1) if tuple(tokens[i:i + n]) in self._runs[n]), None)
            if hit is None:
                break
            best, where = n, hit
        return best, where


def local_texts(root: Path | None = None, include_pdfs: bool = True) -> list[str]:
    """The reference corpus: question files, held drafts, and the PDFs in the import manifest."""
    base = data_dir("local", root)
    texts: list[str] = []
    for path in sorted(base.glob("questions/*.json")) + sorted(base.glob("review/held/*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        q = data.get("question", data) or {}
        texts += [q.get("context") or "", q.get("question_text") or ""]
        for point in q.get("marking_points", []):
            texts += [point.get("description", ""), *point.get("alternatives", [])]
    for path in sorted(base.glob("answers/*")):
        if path.suffix in (".md", ".txt"):
            texts.append(path.read_text(encoding="utf-8"))
    manifest = base / "import_manifest.json"
    if include_pdfs and manifest.exists():
        from .pdf_text import extract_pdf

        for entry in json.loads(manifest.read_text(encoding="utf-8")).get("papers", []):
            for key in ("question_paper", "examiners_report"):
                if Path(entry[key]).exists():
                    # One text per PDF, so a run that wraps over a line break is still found.
                    texts.append(" ".join(extract_pdf(entry[key]).lines))
    return [t for t in texts if t.strip()]


def public_items(folder: Path) -> list[tuple[str, str, list[str]]]:
    """(id, kind, texts) for each question file and answer file under a folder."""
    items = []
    for path in sorted((folder / "questions").glob("*.json")):
        q = json.loads(path.read_text(encoding="utf-8"))
        texts = [q.get("context") or "", q.get("question_text") or ""]
        for point in q.get("marking_points", []):
            texts += [point.get("description", ""), *point.get("alternatives", [])]
        items.append((q["question_id"], "question and scheme", texts))
        for answer in q.get("sample_answers", []):
            items.append((answer["answer_id"], "answer", [answer.get("text", "")]))
    for path in sorted((folder / "answers").glob("*")):
        if path.suffix in (".md", ".txt"):
            items.append((path.stem, "answer", [path.read_text(encoding="utf-8")]))
    return items


def check(folder: Path, corpus: Corpus) -> list[dict]:
    """Longest overlap for each public item. Each text of an item is checked on its own."""
    results = []
    for item_id, kind, texts in public_items(folder):
        best, where, which = 0, -1, -1
        for index, text in enumerate(texts):
            length, position = corpus.longest_overlap(text)
            if length > best:
                best, where, which = length, position, index
        results.append({"id": item_id, "kind": kind, "overlap": best, "text_index": which, "word_position": where})
    return results


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m marker.originality", description="Check public text for long word overlaps with a reference corpus.")
    p.add_argument("--dir", type=Path, default=REPO_ROOT / "data" / "public", help="folder holding questions/ and answers/")
    p.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help=f"longest run of shared words allowed (default {DEFAULT_LIMIT})")
    p.add_argument("--locate", action="store_true", help="also print where each over-limit run is: which text of the item and the word position")
    p.add_argument("--root", type=Path, help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    texts = local_texts(args.root)
    if not texts:
        print("error: no reference text found, so there is nothing to compare with", file=sys.stderr)
        return 2
    corpus = Corpus(texts)
    results = check(args.dir, corpus)
    if not results:
        print(f"error: no questions or answers found under {args.dir}", file=sys.stderr)
        return 2

    print(f"Compared {len(results)} public item(s) with {corpus.word_count} words of reference text. Limit: {args.limit} consecutive words.")
    over = [r for r in results if r["overlap"] > args.limit]
    for r in results:
        flag = "  OVER LIMIT" if r["overlap"] > args.limit else ""
        place = f"  (text {r['text_index']}, word {r['word_position']})" if args.locate and flag else ""
        print(f"  {r['id']:<16} {r['overlap']:>2}{flag}{place}")
    print(f"Largest overlap: {max(r['overlap'] for r in results)}. Over the limit: {len(over)}.")
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
