"""Conservative cleanup of a PDF page's extracted text layer."""

import re
from collections.abc import Iterator
from functools import lru_cache
from statistics import median

from pymorphy3 import MorphAnalyzer

RUSSIAN = "[А-Яа-яЁё]"
WORD_PAIR = re.compile(rf"(?<![\w-])({RUSSIAN}{{1,48}}) +({RUSSIAN}{{1,48}})(?![\w-])")
END_WORD = re.compile(rf"(?<!{RUSSIAN})({RUSSIAN}{{2,48}})-$")
START_WORD = re.compile(rf"({RUSSIAN}{{2,48}})(?!{RUSSIAN})")
LIST_ITEM = re.compile(r"^(?:[•▪●]|[-–—]\s|(?:\d+(?:\.\d+)*[.)]|[а-яa-z]\))\s|\d{1,3}\s+[А-ЯЁ])")
TERMINAL = re.compile(r"""[.!?…:][»"”)]*$""")
COLUMN_GAP = re.compile(r"(?:[^\s]\t+[^\s]|\S {3,}\S)")
KEEP_WORDS = frozenset("а в во до за и из к ко на не ни но о об от по под с со у я".split())


@lru_cache(maxsize=1)
def dictionary() -> MorphAnalyzer:
    return MorphAnalyzer(lang="ru")


def known(word: str) -> bool:
    return dictionary().word_is_known(word.lower())


def repair_word_spaces(text: str) -> str:
    # Examine overlapping pairs so an intact token before a broken word does not hide it.
    cursor = 0
    pieces = []
    while match := WORD_PAIR.search(text, cursor):
        left, right = match.groups()
        if (
            len(left + right) >= 5
            and left.lower() not in KEEP_WORDS and right.lower() not in KEEP_WORDS
            and right.islower() and not (len(left) > 1 and left.isupper())
            and known(left + right) and not (known(left) and known(right))
        ):
            pieces.extend((text[cursor:match.start()], left + right))
            cursor = match.end()
        else:
            pieces.append(text[cursor:match.start(2)])
            cursor = match.start(2)
    pieces.append(text[cursor:])
    return "".join(pieces)


def clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip()


def append_line(current: list[str], following: str) -> None:
    previous = current[-1]
    if previous.endswith("\u00ad"):
        current[-1] = previous[:-1]
        current.append(following)
        return
    left, right = END_WORD.search(previous), START_WORD.match(following)
    if left and right and right[1].islower():
        first, second = left[1], right[1]
        if known(first + second) and not known(first + "-" + second):
            current[-1] = previous[:-1]
        # Keep an explicit hyphen when the dictionary cannot resolve the spelling.
        current.append(following)
    elif previous.endswith("/") and following[0].islower():
        current.append(following)
    else:
        current.extend((" ", following))


def clean_paragraph(text: str) -> str:
    text = repair_word_spaces(text.replace("\u00ad", "").replace("\u200b", ""))
    text = re.sub(r" +(?=[,.;:!?)]|»)", "", text)
    return re.sub(r"(?<=[(«]) +", "", text)


def paragraphs(text: str) -> Iterator[str]:
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    widths = [len(line.strip()) for line in raw_lines if len(line.strip()) >= 30]
    typical_width = median(widths) if widths else 0
    baseline = min((len(line) - len(line.lstrip()) for line in raw_lines if line.strip()), default=0)
    current: list[str] = []
    previous = ""
    previous_row = False
    previous_indent = baseline
    for raw in raw_lines:
        line = clean_line(raw)
        if not line:
            if current:
                yield clean_paragraph("".join(current))
            current, previous, previous_row, previous_indent = [], "", False, baseline
            continue
        row = bool(COLUMN_GAP.search(raw))
        indent = len(raw) - len(raw.lstrip())
        indented = indent >= previous_indent + 2 and previous_indent == baseline
        sentence_break = (
            line[0].isupper() and bool(TERMINAL.search(previous))
            and (not typical_width or len(previous) < typical_width * 0.78)
        )
        if current and (LIST_ITEM.match(line) or indented or row or previous_row or sentence_break):
            yield clean_paragraph("".join(current))
            current = []
        if current:
            append_line(current, line)
        else:
            current.append(line)
        previous, previous_row, previous_indent = line, row, indent
    if current:
        yield clean_paragraph("".join(current))
