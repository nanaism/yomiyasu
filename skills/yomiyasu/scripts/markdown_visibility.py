# -*- coding: utf-8 -*-
"""Shared, dependency-free Markdown visibility for lint candidates.

Offsets are half-open Python string positions. This is a targeted scanner,
not a claim to implement every CommonMark or GFM construct.
"""

from __future__ import annotations
__version__ = "3.6.1"

import os
from pathlib import Path
from collections.abc import Callable, Collection, Iterable, Sequence
from typing import TypedDict
import re
import unicodedata
from bisect import bisect_left, bisect_right

_ASCII_PUNCT = set('!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~')
_HTML_BLOCK_TAGS = set(('address article aside base basefont blockquote body caption center col colgroup '
                        'dd details dialog dir div dl dt fieldset figcaption figure footer form frame '
                        'frameset h1 h2 h3 h4 h5 h6 head header hr html iframe legend li link main '
                        'menu menuitem nav noframes ol optgroup option p param section source summary '
                        'table tbody td tfoot th thead title tr track ul').split())
_TAG_NAME = re.compile(r'</?[A-Za-z][A-Za-z0-9-]*')
_ATTRIBUTE_NAME = re.compile(r'[A-Za-z_:][A-Za-z0-9_.:-]*')
_AUTOLINK = re.compile(r'<(?:[A-Za-z][A-Za-z0-9+.-]{1,31}:[^<>\x00-\x20]*|'
                       r'[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9]'
                       r'(?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
                       r'(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*>)')
_CONTAINER_MARKER = re.compile(r'(?:[-+*]|\d{1,9}[.)])(?:[ \t]+|$)')
_CONTAINER_MARKER_DEFAULT = _CONTAINER_MARKER
_BARE_URL = re.compile(r'(?:https?://|www\.)[^\s<>]+')
_REFERENCE_LABEL = re.compile(r'^ {0,3}\[((?:\\.|[^\[\]\\]){1,999})\]:[ \t]*')
_BLANK_TITLE_LINE = re.compile(r'(?:\r\n|\r|\n)[ \t]*(?:\r\n|\r|\n)')
_SETEXT = re.compile(r'^ {0,3}(?:=+|-+)[ \t]*$')
_THEMATIC = re.compile(r'^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$')
_INLINE_EVENTS = re.compile(r'[\\`<\[\]hw]')
_FENCE_OPEN = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
_FENCE_ROW = re.compile(r'[ \t>]*(`{3,}|~{3,})')
_ATX_HEADING = re.compile(r'^ {0,3}#{1,6}(?:[ \t]+|$)')
# 3.6.1: blocks after which a row leaving a nested item does not go on lazily.
_LEAF_KINDS = ('heading', 'html_block')


class MarkdownLine(TypedDict):
    line: int
    raw: str
    start: int
    ending: str
    content_start: int
    content: str
    content_column: int
    quote_depth: int
    list_item: bool
    kind: str


class MarkdownBlock(TypedDict):
    kind: str
    lines: list[MarkdownLine]


def _path_matches(probe: Callable[[], bool]) -> bool:
    """Boolean path probes treat an unreadable name as no match, as os.path did."""
    try:
        return probe()
    except OSError:
        return False


def absolute_path(path: str) -> str:
    """Normalize lexical components and Windows drive-relative paths without following links."""
    # Path.absolute() leaves other-drive paths relative before Python 3.12;
    # Path.resolve() would change the symlink semantics.
    return os.path.abspath(path)  # noqa: PTH100 -- native drive-relative resolution is required


def unicode_whitespace(ch: str) -> bool:
    if not ch: return True
    if len(ch) > 1:
        return all(unicode_whitespace(c) for c in ch)
    return ch in '\t\n\r\f' or unicodedata.category(ch) == 'Zs'


def _escaped(text: str, position: int) -> bool:
    start = position
    while start > 0 and text[start - 1] == '\\':
        start -= 1
    return (position - start) % 2 == 1


def _tag_space_end(text: str, start: int) -> int:
    """Spaces/tabs and at most one Markdown line ending, not Python isspace."""
    pos = start
    while pos < len(text) and text[pos] in ' \t': pos += 1
    if text.startswith('\r\n', pos): pos += 2
    elif pos < len(text) and text[pos] in '\r\n': pos += 1
    while pos < len(text) and text[pos] in ' \t': pos += 1
    return pos


def _terminator_positions(text: str) -> dict[str, list[int]]:
    return {token: [match.start() for match in re.finditer(re.escape(token), text)]
            for token in ('-->', '?>', ']]>', '>')}


def _tag_end(text: str, start: int, terminators: dict[str, list[int]] | None = None) -> int | None:
    def closed(token: str, begin: int) -> int | None:
        if terminators is None:
            end = text.find(token, begin)
        else:
            positions = terminators[token]
            index = bisect_left(positions, begin)
            end = positions[index] if index < len(positions) else -1
        return None if end < 0 else end + len(token)
    if text.startswith('<!--', start):
        if text.startswith('<!-->', start): return start + 5
        if text.startswith('<!--->', start): return start + 6
        return closed('-->', start + 4)
    if text.startswith('<?', start):
        return closed('?>', start + 2)
    if text.startswith('<![CDATA[', start):
        return closed(']]>', start + 9)
    if (text.startswith('<!', start) and start + 2 < len(text)
            and text[start + 2] in 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'):
        return closed('>', start + 3)
    opening = _TAG_NAME.match(text, start)
    if opening is None:
        return None
    pos = opening.end()
    closing = text.startswith('</', start)
    while pos < len(text):
        space_end = _tag_space_end(text, pos)
        if space_end < len(text) and text[space_end] == '>': return space_end + 1
        if not closing and text.startswith('/>', space_end): return space_end + 2
        if closing or space_end == pos: return None
        attribute = _ATTRIBUTE_NAME.match(text, space_end)
        if attribute is None: return None
        pos = attribute.end()
        assignment = _tag_space_end(text, pos)
        if assignment >= len(text) or text[assignment] != '=':
            continue  # The same whitespace can separate the next attribute.
        pos = _tag_space_end(text, assignment + 1)
        if pos >= len(text): return None
        if text[pos] in '\"\'':
            end = text.find(text[pos], pos + 1)
            if end < 0: return None
            pos = end + 1
        else:
            begin = pos
            while pos < len(text) and text[pos] not in ' \t\r\n\"\'=<>`': pos += 1
            if pos == begin: return None
    return None


def _link_end(text: str, opening: int) -> int | None:
    """Return a validated inline destination/title end, or no opaque range."""
    pos = opening + 1
    while pos < len(text) and text[pos] in ' \t\n\r': pos += 1
    if pos >= len(text): return None
    if text[pos] == '<':
        pos += 1
        while pos < len(text):
            if text[pos] == '\\' and pos + 1 < len(text): pos += 2; continue
            if text[pos] == '>': pos += 1; break
            if text[pos] in '<\n\r': return None
            pos += 1
        else: return None
    else:
        depth = 0
        while pos < len(text):
            ch = text[pos]
            if ch == '\\' and pos + 1 < len(text): pos += 2; continue
            if ch == '(':
                depth += 1
                if depth > 32: return None
            elif ch == ')':
                if depth == 0: return pos + 1
                depth -= 1
            elif ch in ' \t\n\r':
                if depth: return None
                break
            elif ord(ch) < 32 or ch in '<>': return None
            pos += 1
        if depth: return None
    spaces_start = pos
    while pos < len(text) and text[pos] in ' \t\n\r': pos += 1
    if pos < len(text) and text[pos] == ')': return pos + 1
    if pos == spaces_start or pos >= len(text) or text[pos] not in '\"\'(':
        return None
    closer = ')' if text[pos] == '(' else text[pos]
    pos += 1
    while pos < len(text):
        if text[pos] == '\\' and pos + 1 < len(text): pos += 2; continue
        if text[pos] == closer: pos += 1; break
        if _BLANK_TITLE_LINE.match(text, pos): return None
        if closer == ')' and text[pos] == '(': return None
        pos += 1
    else: return None
    while pos < len(text) and text[pos] in ' \t\n\r': pos += 1
    return pos + 1 if pos < len(text) and text[pos] == ')' else None


def inline_protected_spans(text: str) -> list[tuple[int, int, str]]:
    """Code, escaped punctuation and opaque inline tokens, preserving labels."""
    runs = [(m.start(), m.end()) for m in re.finditer(r'`+', text)]
    by_width = {}
    for start, end in runs:
        by_width.setdefault(end - start, []).append((start, end))
    starts_by_width = {width: [pair[0] for pair in pairs] for width, pairs in by_width.items()}
    spans = []
    brackets = []
    terminators = _terminator_positions(text) if '<' in text else None
    pos = 0
    while pos < len(text):
        # Other code points cannot start any token recognized below. Seeking
        # only event characters preserves the same raw positions and state.
        event = _INLINE_EVENTS.search(text, pos)
        if event is None:
            break
        pos = event.start()
        ch = text[pos]
        if ch == '\\' and pos + 1 < len(text) and text[pos + 1] in _ASCII_PUNCT:
            spans.append((pos, pos + 2, 'escape'))
            pos += 2
            continue
        if ch == '`':
            end = pos + 1
            while end < len(text) and text[end] == '`': end += 1
            width = end - pos
            positions = starts_by_width.get(width, ())
            index = bisect_left(positions, end)
            closing = by_width[width][index][1] if index < len(positions) else None
            if closing is not None:
                spans.append((pos, closing, 'inline_code'))
                pos = closing
                continue
            pos = end
            continue
        if ch == '<':
            auto = _AUTOLINK.match(text, pos)
            if auto:
                end = auto.end()
                spans.append((pos, end, 'autolink'))
                pos = end
                continue
            end = _tag_end(text, pos, terminators)
            if end is not None:
                spans.append((pos, end, 'html_token'))
                pos = end
                continue
        if ch == '[':
            brackets.append(pos)
        elif ch == ']' and brackets:
            opening = brackets.pop()
            if pos + 1 < len(text) and text[pos + 1] == '(':
                end = _link_end(text, pos + 1)
                if end is not None:
                    if opening > 0 and text[opening - 1] == '!' and not _escaped(text, opening - 1):
                        spans.append((opening - 1, end, 'image'))
                    else:
                        spans.append((pos + 1, end, 'link_destination'))
                    pos = end
                    continue
        # GFM bare URLs are data for prose inspection, not emphasis instructions.
        if text.startswith(('http://', 'https://', 'www.'), pos):
            www = text.startswith('www.', pos)
            # Reject an impossible www start before scanning its entire suffix.
            if www and pos and not (unicode_whitespace(text[pos - 1]) or text[pos - 1] in '*_~('):
                pos += 1
                continue
            match = _BARE_URL.match(text, pos)
            if match:
                end = match.end()
                # New www recognition is restricted to published GFM boundaries
                # and a valid ASCII domain. Adjacent-Japanese policy is not widened.
                domain = re.split(r'[/?:#]', match.group(0), maxsplit=1)[0]
                segments = domain.split('.')
                valid_www = (len(segments) >= 2
                             and all(re.fullmatch(r'[A-Za-z0-9_-]+', part) for part in segments)
                             and all('_' not in part for part in segments[-2:])
                             and (pos == 0 or unicode_whitespace(text[pos - 1])
                                  or text[pos - 1] in '*_~('))
                if not www or valid_www:
                    # Terminal Markdown delimiters/punctuation are not URL data.
                    while end > pos and text[end - 1] in '?!.,:*_~': end -= 1
                    excess = text[pos:end].count(')') - text[pos:end].count('(')
                    while excess > 0 and end > pos and text[end - 1] == ')':
                        end -= 1
                        excess -= 1
                    spans.append((pos, end, 'bare_url'))
                    pos = end
                    continue
        pos += 1
    return sorted(spans)


def _columns(text: str) -> int:
    columns = 0
    for ch in text:
        if ch == ' ': columns += 1
        elif ch == '\t': columns += 4 - columns % 4
        else: break
    return columns


def _char_at_column(raw: str, column: int) -> int:
    """Index in `raw` of the first character at or past `column` of the row
    with its tabs expanded to 4-column tab stops. A tab that crosses the
    column belongs to the part before it."""
    columns = 0
    for index, ch in enumerate(raw):
        if columns >= column:
            return index
        columns += 4 - columns % 4 if ch == '\t' else 1
    return len(raw)


def _containers(raw: str, allow_list: bool = True) -> tuple[int, int, bool]:
    # Default containers can start only with an ASCII space, a quote marker,
    # a list marker, or a Unicode digit. isdigit() is a conservative superset
    # of regex \d; unusual custom marker patterns keep the original path.
    if (type(raw) is str and raw and raw[0] not in ' >'
            and (not allow_list or (_CONTAINER_MARKER is _CONTAINER_MARKER_DEFAULT
                                   and raw[0] not in '-+*' and not raw[0].isdigit()))):
        return 0, 0, False
    pos = 0
    quotes = 0
    list_item = False
    while pos < len(raw):
        candidate = pos
        while candidate < len(raw) and candidate - pos < 3 and raw[candidate] == ' ':
            candidate += 1
        if candidate < len(raw) and raw[candidate] == '>':
            quotes += 1
            pos = candidate + 1
            if pos < len(raw) and raw[pos] in ' \t': pos += 1
            continue
        marker = _CONTAINER_MARKER.match(raw, candidate) if allow_list else None
        if marker:
            list_item = True
            pos = marker.end()
            continue
        break
    return pos, quotes, list_item


def _row_containers(raw: str, current: MarkdownBlock | None) -> tuple[int, int, bool]:
    """_containers for a row of analyze_markdown. Setext and thematic rules
    precede list-marker recognition, so a row whose rest after its quote
    markers is a thematic break (or a setext underline below a paragraph)
    takes no list marker."""
    prefix, depth, list_item = _containers(raw)
    # Without a list marker, reading only quote markers gives the same result.
    quote_prefix, quote_depth = _containers(raw, allow_list=False)[:2] if list_item else (prefix, depth)
    quote_content = raw[quote_prefix:]
    if (_THEMATIC.match(quote_content)
            or (current is not None and current['kind'] in ('paragraph', 'quote', 'list')
                and _SETEXT.match(quote_content))):
        return quote_prefix, quote_depth, False
    return prefix, depth, list_item


def _nested_marker(rest: str) -> tuple[int, int, int | None, bool, bool, int] | None:
    """The list marker that opens `rest` (up to three spaces before it), or
    None when `rest` does not start with one (3.6.1). An ordered marker whose
    number is not ASCII digits is not one (CommonMark).

    Returns (start, end, number, empty, wide, column): the marker's position
    and the position after its characters, the number of an ordered marker
    (None for a bullet), whether nothing follows the marker on the row,
    whether five or more columns of spaces follow it (CommonMark then takes
    the marker and one space as the item's indent, and the rest of the row as
    indented code), and the item's content column in `rest` (one past the
    marker for an empty or wide item, as CommonMark reads them). `rest` has
    its tabs expanded.
    """
    candidate = 0
    while candidate < len(rest) and candidate < 3 and rest[candidate] == ' ':
        candidate += 1
    if candidate < len(rest) and rest[candidate] == '>':
        return None
    marker = _CONTAINER_MARKER.match(rest, candidate)
    if marker is None:
        return None
    mark = marker.group(0).rstrip(' \t')
    end = candidate + len(mark)
    number = None
    if len(mark) > 1:
        if not (mark[:-1].isascii() and mark[:-1].isdigit()):
            return None
        number = int(mark[:-1])
    empty = not rest[end:].strip(' \t')
    wide = not empty and marker.end() - end >= 5
    return candidate, end, number, empty, wide, end + 1 if empty or wide else marker.end()


def _html_block_end(line: str, interrupts: bool) -> str | None:
    """The end condition of the HTML block that `line` (a row's content with
    its leading spaces and tabs removed) opens, or None. 'blank' ends the
    block at a blank row; any other value is a pattern that ends it on the row
    where it is found. A row that would interrupt paragraph text
    (`interrupts`) opens no block with a lone complete tag whose name is not a
    block tag's."""
    if line.startswith('<!--'): return '-->'
    if line.startswith('<?'): return r'\?>'
    if line.startswith('<![CDATA['): return r'\]\]>'
    if re.match(r'<![A-Z]', line): return '>'
    if re.match(r'<(?:script|pre|style|textarea)(?:[ \t>]|$)', line, re.I):
        opening = re.match(r'<([A-Za-z]+)', line)
        assert opening is not None
        return '</' + opening.group(1) + r'\s*>'
    if re.match(r'</?([A-Za-z][A-Za-z0-9-]*)(?:[ \t/>]|$)', line):
        opening = re.match(r'</?([A-Za-z][A-Za-z0-9-]*)', line)
        assert opening is not None
        if opening.group(1).lower() in _HTML_BLOCK_TAGS:
            return 'blank'
        if not interrupts:
            end = _tag_end(line, 0)
            if end is not None and not line[end:].strip(' \t'):
                return 'blank'
    return None


def _older_code_run(lines: Sequence[MarkdownLine], index: int, indent: int, html_end: int, code_end: int,
                    runs: dict[int, tuple[int, int]] | None = None) -> bool:
    """Whether 3.6.0 read the row at index as indented code of the item whose content column is indent: the rows
    before it back to a blank row are all four or more columns past the item (without a blank row, such rows go on
    in the item's paragraph), and that blank row did not end an HTML block (html_end: a blank row that ended one in
    the reading of 3.6.0 only; code_end: a blank row that ended one whose first row 3.6.0 read as indented code).
    The marker row of an empty item at the start of its row is blank in both readings. runs keeps, for each indent,
    the row up to which the rows were walked back and the row that stopped the walk (-1 for none), so that a long run
    of such rows is walked once (the rows before index are not read again: their text does not change, and no row
    becomes or stops being blank or an HTML block once it is read)."""
    walked, stop = runs.get(indent, (0, -1)) if runs is not None else (0, -1)
    for back in range(index - 1, walked - 1, -1):
        line = lines[back]
        if (not line['raw'].strip(' \t') or (line['kind'] == 'blank' and _columns(line['raw']) <= 3)
                or _columns(line['raw']) - indent < 4):
            stop = back
            break
    if runs is not None:
        runs[indent] = (index, stop)
    if stop < 0:
        return False
    line = lines[stop]
    if not line['raw'].strip(' \t') or (line['kind'] == 'blank' and _columns(line['raw']) <= 3):
        return (line['kind'] != 'html_block' or stop == code_end) and stop != html_end
    return False


def _hidden_start(text: str) -> bool:
    """Whether `text`, a row read from a container's content column (tabs
    expanded), opens a fence or an HTML block after any quote markers, so that
    CommonMark hides the row (3.6.1)."""
    while True:
        quote = re.match(r' {0,3}> ?', text)
        if quote is None:
            break
        text = text[quote.end():]
    marker = _FENCE_OPEN.match(text)
    if marker and not (marker.group(1)[0] == '`' and '`' in marker.group(2)):
        return True
    return _columns(text) < 4 and _html_block_end(text.lstrip(' \t'), False) is not None


def _leaf_block(block: MarkdownBlock | None, block_contents: Sequence[str]) -> bool:
    """Whether `block` is a heading or an HTML block whose first row opens at
    most three columns past its container (3.6.1). No paragraph goes on after
    such a block, so a row that leaves its nested item opens a new block where
    it stays (CommonMark). An HTML-shaped row read four or more columns past
    its container is not such a block."""
    return (block is not None and block['kind'] in _LEAF_KINDS
            and _columns(block_contents[block['lines'][0]['line'] - 1]) < 4)


def _split_after_lazy(rows: Sequence[MarkdownLine], prefix: int, lazy_rows: set[int]) -> bool:
    """Whether the rows at the end of rows whose content column is prefix follow a row that went on in a paragraph
    short of its item and was followed by a row that reached the item again (lazy_rows: such rows, by index)."""
    k = len(rows)
    while k and rows[k - 1]['content_column'] == prefix:
        k -= 1
    return k > 0 and rows[k - 1]['line'] - 1 in lazy_rows


def _opened_columns(text: str, column: int) -> list[int]:
    """The content columns of the list items that the list markers at the
    start of `text` open, outermost first (3.6.1). `text` is a row's content
    from its first character that is not a space, at `column`, with its tabs
    expanded."""
    columns: list[int] = []
    position = 0
    while True:
        lead = _nested_marker(text[position:])
        if lead is None:
            return columns
        _start, _end, _number, empty, wide, content = lead
        columns.append(column + position + content)
        if empty or wide:
            return columns
        position += content


def _blank_end_items(lines: Sequence[MarkdownLine], block: MarkdownBlock | None,
                     block_contents: Sequence[str], indent: int) -> list[int] | None:
    """When the last row read is the blank row that ends the HTML block
    `block`, the content columns of the list items that CommonMark can open
    with list markers read as text and that reach a row indented `indent`
    columns (3.6.1; None otherwise). A list marker that begins a row of the
    block below its first row, or a row of the text right before the block,
    at most three columns past the item that holds it, and that was read as
    text can open an item in CommonMark that holds the rows below it."""
    if not (lines and lines[-1]['kind'] == 'html_block' and not lines[-1]['content'].strip(' \t')
            and block is not None and block['kind'] == 'html_block'):
        return None
    rows = [row['line'] - 1 for row in block['lines'][1:]]
    index = block['lines'][0]['line'] - 2
    while index >= 0 and lines[index]['kind'] in ('paragraph', 'list', 'quote', 'table'):
        rows.append(index)
        index -= 1
    opened: list[int] = []
    for index in sorted(rows):
        column = lines[index]['content_column'] + _columns(block_contents[index])
        held = max([lines[index]['content_column']] + [item for item in opened if item <= column])
        if column - held < 4:
            opened.extend(_opened_columns(block_contents[index].lstrip(' \t'), column))
    return [item for item in opened if item <= indent]


def _ended_at_blank(lines: Sequence[MarkdownLine], block: MarkdownBlock | None,
                    block_contents: Sequence[str], indent: int) -> bool:
    """Whether the last row read is the blank row that ends the HTML block
    `block`, and a row indented `indent` columns after it is indented code
    (3.6.1). The block takes the blank row, as before 3.6.1, but no paragraph
    goes on after a blank row (CommonMark), so in a nested item the row after
    it opens a new block, as after a heading. When an item that a list marker
    read as text can open (see _blank_end_items) reaches the row, the row is
    indented code only four or more columns past the content of the innermost
    such item."""
    reached = _blank_end_items(lines, block, block_contents, indent)
    return reached is not None and (not reached or indent - max(reached) >= 4)


def _held_column(raw: str) -> int | None:
    """The content column of the item that holds the item of the last list
    marker on a row that opens two or more list items ('- 1. 手順': 2), or None
    (3.6.1)."""
    columns: list[int] = []
    pos = 0
    while pos < len(raw):
        candidate = pos
        while candidate < len(raw) and candidate - pos < 3 and raw[candidate] == ' ':
            candidate += 1
        marker = _CONTAINER_MARKER.match(raw, candidate)
        if marker is None:
            break
        pos = marker.end()
        columns.append(pos)
    return columns[-2] if len(columns) >= 2 else None


def _ends_lazy_paragraph(line: str) -> bool:
    """Whether `line` (a row's content with its leading spaces and tabs
    removed) ends the paragraph of a nested item that its row leaves, when the
    row is indented four or more columns past the item it stays in (3.6.1,
    CommonMark as markdown-it reads it): a quote, an ATX heading, a thematic
    break, a fence, or an HTML block other than a lone complete tag. A list
    marker there goes on in the paragraph."""
    if line.startswith('>') or _ATX_HEADING.match(line) or _THEMATIC.match(line):
        return True
    fence = _FENCE_OPEN.match(line)
    if fence and not (fence.group(1)[0] == '`' and '`' in fence.group(2)):
        return True
    return _html_block_end(line, True) is not None


def _quote_prefix_end(raw: str, count: int) -> int | None:
    """Position after exactly `count` leading quote markers, or None.

    Markers are read as in _containers (up to three spaces before each '>'
    and one space or tab after it). A list marker before a quote marker is
    not skipped, so such rows return None.
    """
    pos = 0
    for _ in range(count):
        candidate = pos
        while candidate < len(raw) and candidate - pos < 3 and raw[candidate] == ' ':
            candidate += 1
        if candidate >= len(raw) or raw[candidate] != '>':
            return None
        pos = candidate + 1
        if pos < len(raw) and raw[pos] in ' \t': pos += 1
    return pos


def _fence_quote_end(raw: str, fence: tuple) -> int | None:
    """Position after the fence's quotes, or None.

    A fence in a quote that opens past a list item's indent (3.6.1, issue
    #109) keeps that indent as its outer indent: the row needs that many
    leading spaces before the quotes.
    """
    outer = fence[6]
    if not outer:
        return _quote_prefix_end(raw, fence[2])
    if len(raw) - len(raw.lstrip(' ')) < outer:
        return None
    pos = _quote_prefix_end(raw[outer:], fence[2])
    return None if pos is None else outer + pos


def _fence_inner_start(raw: str, fence: tuple) -> int | None:
    """Content start of a row inside an open fence whose containers are known.

    The row keeps the fence's quotes and, for a fence in a list item, the
    item's indent (blank rows always stay). Returns None when the row leaves
    those containers. analyze_markdown passes rows with their tabs expanded,
    so the indent is counted in spaces.
    """
    indent = fence[3]
    pos = _fence_quote_end(raw, fence)
    if pos is None:
        return None
    rest = raw[pos:]
    lead = len(rest) - len(rest.lstrip(' '))
    if lead < indent and lead < len(rest):
        return None
    return pos + min(indent, lead)


def _closes_fence(content: str, mark: str, length: int) -> bool:
    return re.match(r'^ {0,3}(' + re.escape(mark) + r'{' + str(length) + r',})[ \t]*$', content) is not None


def _fence_rows(rows: list[tuple[int, str, str]]) -> dict[str, list[int]]:
    """Indexes of the rows whose first mark after spaces, tabs and '>' is a
    run of three or more backticks or tildes, by the mark."""
    shaped: dict[str, list[int]] = {'`': [], '~': []}
    for index, (_, raw, _) in enumerate(rows):
        match = _FENCE_ROW.match(raw)
        if match:
            shaped[match.group(1)[0]].append(index)
    return shaped


def _fence_closer_row(rows: list[tuple[int, str, str]], shaped: dict[str, list[int]], begin: int,
                      fence: tuple) -> int:
    """The next row from `begin` with the fence's mark when it has the shape of
    a closing fence after the fence's quotes (at any indent), or -1."""
    marks = shaped[fence[0]]
    at = bisect_left(marks, begin)
    if at == len(marks):
        return -1
    index = marks[at]
    raw = rows[index][1]
    pos = _fence_quote_end(raw, fence)
    if pos is None or not _closes_fence(raw[pos:].lstrip(' \t'), fence[0], fence[1]):
        return -1
    return index


def _physical_lines(text: str) -> list[tuple[int, str, str]]:
    rows = []
    start = 0
    for ending in re.finditer(r'\r\n|\r|\n', text):
        rows.append((start, text[start:ending.start()], ending.group(0)))
        start = ending.end()
    rows.append((start, text[start:], ''))
    return rows


def _reference_definition(content: str) -> bool:
    """Only a complete one-line definition is hidden; never hide trailing prose."""
    return reference_definition_end([content], 0) == 0


def _table_cells(content: str) -> list[str]:
    """GFM cell boundaries; an escaped pipe is data even inside code spans."""
    stripped = content.strip(' \t')
    starts = [0]
    ends = []
    for index, ch in enumerate(stripped):
        if ch == '|' and not _escaped(stripped, index):
            ends.append(index)
            starts.append(index + 1)
    ends.append(len(stripped))
    cells = [stripped[left:right] for left, right in zip(starts, ends)]
    if stripped.startswith('|'): cells.pop(0)
    if stripped.endswith('|') and not _escaped(stripped, len(stripped) - 1): cells.pop()
    return cells


class _RowCursor:
    def __init__(self, lines: list[str], row: int, column: int = 0) -> None:
        self.lines = lines
        self.row = row
        self.column = column

    def char(self) -> str | None:
        line = self.lines[self.row]
        if self.column < len(line):
            return line[self.column]
        return '\n' if self.row + 1 < len(self.lines) else None

    def following(self) -> str | None:
        line = self.lines[self.row]
        return line[self.column + 1] if self.column + 1 < len(line) else None

    def advance(self) -> None:
        if self.column < len(self.lines[self.row]):
            self.column += 1
        elif self.row + 1 < len(self.lines):
            self.row += 1
            self.column = 0

    def escape(self) -> bool:
        if self.char() == '\\' and self.following() in _ASCII_PUNCT:
            self.advance()
            self.advance()
            return True
        return False


def _reference_gap(cursor: _RowCursor) -> bool:
    """Consume spaces/tabs and at most one row break; return whether present."""
    seen = False
    while cursor.char() in (' ', '\t'):
        cursor.advance()
        seen = True
    if cursor.char() == '\n':
        cursor.advance()
        seen = True
        while cursor.char() in (' ', '\t'):
            cursor.advance()
    return seen


def _reference_destination(cursor: _RowCursor) -> bool:
    if cursor.char() == '<':
        cursor.advance()
        while cursor.char() is not None:
            if cursor.escape():
                continue
            if cursor.char() == '>':
                cursor.advance()
                return True
            if cursor.char() in ('<', '\n'):
                return False
            cursor.advance()
        return False
    count = 0
    depth = 0
    while (ch := cursor.char()) is not None and ch not in (' ', '\t', '\n'):
        if cursor.escape():
            count += 2
            continue
        if ord(ch) < 32 or ord(ch) == 127 or ch in '<>':
            return False
        if ch == '(':
            depth += 1
            if depth > 32:
                return False  # Explicit, bounded nesting policy; at least 3.
        elif ch == ')':
            if depth == 0:
                return False
            depth -= 1
        cursor.advance()
        count += 1
    return count > 0 and depth == 0


def _reference_title_end(cursor: _RowCursor) -> int | None:
    opener = cursor.char()
    closer = ')' if opener == '(' else opener
    cursor.advance()
    while cursor.char() is not None:
        if cursor.escape():
            continue
        ch = cursor.char()
        if ch == closer:
            cursor.advance()
            while cursor.char() in (' ', '\t'):
                cursor.advance()
            return cursor.row if cursor.char() in (None, '\n') else None
        if opener == '(' and ch == '(':
            return None
        if ch == '\n' and not cursor.lines[cursor.row + 1].strip(' \t'):
            return None
        cursor.advance()
    return None


def reference_definition_end(lines: list[str], start: int, paragraph_context: bool = False) -> int | None:
    """Return the last definition row (inclusive), or no opaque boundary.

    Rows contain no line terminator and preserve row identity. The caller has
    already decided container ownership and whether an ordinary paragraph is
    open. A failed next-row title leaves a valid destination-only row intact;
    same-row extra text invalidates the whole definition.
    """
    if paragraph_context or not 0 <= start < len(lines):
        return None
    cursor = _RowCursor(lines, start)
    spaces = 0
    while cursor.char() == ' ' and spaces < 3:
        cursor.advance()
        spaces += 1
    if cursor.char() != '[':
        return None
    cursor.advance()
    label_length = 0
    meaningful = False
    while (ch := cursor.char()) is not None and ch != ']':
        if cursor.escape():
            label_length += 2
            meaningful = True
        else:
            if ch == '[':
                return None
            if ch == '\n' and not cursor.lines[cursor.row + 1].strip(' \t'):
                return None
            meaningful |= ch not in ' \t\n'
            label_length += 1
            cursor.advance()
        if label_length > 999:
            return None
    if cursor.char() != ']' or not meaningful:
        return None
    cursor.advance()
    if cursor.char() != ':':
        return None
    cursor.advance()
    _reference_gap(cursor)
    if cursor.char() in (None, '\n') or not _reference_destination(cursor):
        return None
    destination_row = cursor.row
    separated = _reference_gap(cursor)
    if cursor.char() in (None, '\n'):
        return destination_row
    if not separated or cursor.char() not in ('"', "'", '('):
        return destination_row if cursor.row > destination_row else None
    title_on_later_row = cursor.row > destination_row
    title_row = _reference_title_end(cursor)
    return destination_row if title_row is None and title_on_later_row else title_row


def analyze_markdown(text: str, skip_frontmatter: bool = True) -> dict:
    lines: list[MarkdownLine] = []
    blocks: list[MarkdownBlock] = []
    protected = []
    current: MarkdownBlock | None = None
    fence = None
    html_until = None
    active_list_indent = 0
    active_list_depth = 0
    # 3.6.1: the column from which rows past the active item are read for
    # nested markers (one past the marker of an item whose marker row is
    # empty, as CommonMark reads it; the item's indent otherwise).
    active_base = 0
    # 3.6.1: content columns of list items opened past the active item's
    # indent, innermost last.
    nested_list_indents: list[int] = []
    # 3.6.1: the content column of an item whose rows keep the reading of
    # 3.6.0 (a nested "- > ```" item, a nested item that opens with HTML or
    # another list marker, an item that CommonMark reads as text of the
    # paragraph before it, an item at the start of its row whose marker row
    # is empty and is followed by a blank row, and an item that a quote row
    # short of its indent leaves), the content column of a nested item, and
    # of an item at the start of its row, whose marker row is empty (until
    # the next row), the content column of the nested item whose paragraph
    # goes on in the rows that left it (CommonMark's lazy continuation; until
    # the paragraph ends), the column of the item that holds the open HTML
    # block when the block ends before a row that leaves the item (0
    # otherwise), the block of the last quote fence read past a list item's
    # indent, the block of the last fence in a nested item, the block of the
    # last indented code that 3.6.0 read as text of an item, the line of the
    # last row whose list marker opened a nested item, whether the last table
    # began on such a row (3.6.0 read that table as text of the item), the
    # block of the last row of such a table, the block of the indented code
    # right after a blank row that ends an HTML block, with the content column
    # of the item that list markers read as text open there (CommonMark), and
    # the content column of the item that holds the item at the start of its
    # row (one level).
    plain_from: int | None = None
    # 3.6.1: plain_from is the content column of an item whose marker row has
    # a quote marker, HTML or another list marker right after its marker.
    plain_escape = False
    # 3.6.1: the last row was text of a paragraph that opened in a quote, read
    # on a row without its quote marker (lazy continuation text in CommonMark).
    quote_lazy = False
    empty_nested: int | None = None
    empty_item: int | None = None
    # 3.6.1: 3.6.0 read the marker row of that item as a heading underline
    # short of the active item's indent (the row came right after a fence
    # opened past that indent, which 3.6.0 read as text of the item), so it
    # read no list there.
    empty_rule = False
    lazy_column: int | None = None
    html_column = 0
    # 3.6.1: the end of an HTML block that 3.6.0 read on past the row before
    # which 3.6.1 ends it, and the blank row that ended such a block.
    older_html: str | None = None
    older_html_end = -2
    nested_fence_block: MarkdownBlock | None = None
    item_fence_block: MarkdownBlock | None = None
    # 3.6.1: 3.6.0 read the first row of that fence as indented code (after a
    # blank row), not as text of the item (see left_fence).
    fence_older_code = False
    new_code_block: MarkdownBlock | None = None
    nested_marker_line = 0
    nested_marker_older = ''
    nested_marker_code = False
    code_floor: tuple[MarkdownBlock, int] | None = None
    outer_item: int | None = None
    outer_root: int | None = None
    # 3.6.1: the row before was the empty marker row of an item read as text
    # of the paragraph before it (CommonMark), and so is this row; and the
    # item read so has had no blank row since its marker row.
    text_next = False
    text_open = False
    # 3.6.1: the column of the item at the start of its row that holds an
    # open HTML block, and a row has left that item while the block went on,
    # as in 3.6.0 (CommonMark ends the block before such a row, so the rows
    # below the block keep the reading of 3.6.0).
    html_item: int | None = None
    html_past = False
    # 3.6.1: 3.6.0 also read the first row of the open HTML block as HTML
    # (it read a row four or more columns past the item at the start of its
    # row as indented code after a blank row or code).
    html_older = True
    # 3.6.1: the blank row that ended an HTML block whose first row 3.6.0
    # read as indented code (see html_older).
    html_code_end = -2
    # 3.6.1: the indented code that 3.6.0 read for rows that CommonMark reads
    # as paragraph text of the item that holds the item at the start of the
    # row before them.
    outer_code: MarkdownBlock | None = None
    # 3.6.1: a heading or an HTML block in an item whose marker row is empty,
    # whose first row 3.6.0 read as indented code (and so the rows after it).
    older_leaf: MarkdownBlock | None = None
    shaped_rows: dict[str, list[int]] | None = None
    lazy_rows: set[int] = set()
    # 3.6.1: the rows walked back by _older_code_run, for each indent.
    older_runs: dict[int, tuple[int, int]] = {}
    raw_rows = _physical_lines(text)
    # 3.6.0: the block structure is read on rows whose tabs are expanded to
    # 4-column tab stops, as CommonMark reads them, so a row with tabs is read
    # like the same row written with spaces (issue #104). Each line still
    # reports its own characters: content and content_start start at the
    # first character past the containers (a tab that crosses the edge of the
    # containers belongs to them). content_column is the column of that edge
    # on the expanded row (equal to content_start - start on a row without
    # tabs), for readers that compare indents or read the expanded content.
    expanded_rows = raw_rows if '\t' not in text else [
        (start, raw.expandtabs(4) if '\t' in raw else raw, ending) for start, raw, ending in raw_rows]
    block_contents: list[str] = []
    fm_end = 0
    if skip_frontmatter and raw_rows and raw_rows[0][1].strip() == '---':
        for index in range(1, len(raw_rows)):
            if raw_rows[index][1].strip() == '---':
                fm_end = index + 1
                break
    for index, (start, raw, ending) in enumerate(expanded_rows):
        original = raw_rows[index][1]
        inner = None
        nested_quote_at = 0
        nested_open = False
        # 3.6.1: the row is read at a nested item's column, its marker opens a
        # nested item whose first row is indented code, it leaves a list item
        # right after a quote fence read past the item's indent or a fence in
        # a nested item, the outer indent of the quote fence it opens, and the
        # fence it opens is in a nested item.
        nested_row = False
        wide_code = False
        left_fence = False
        fence_outer = 0
        fence_nested = False
        fence_opened = False
        opened_older_code = False
        # 3.6.1: the row is in an item that keeps the reading of 3.6.0, which
        # read it as indented code (after a blank row).
        older_code = False
        # 3.6.1: the row has a list marker at its start.
        item_row = False
        # 3.6.1: the row leaves such an item (see plain_escape).
        left_escape = False
        # 3.6.1: the row leaves the paragraph of a nested item with a block
        # that ends the paragraph, and its indent makes it indented code in
        # the item it stays in; and the item column of a lazy row.
        interrupt_code = False
        lazy_prev, lazy_column, lazy_next = lazy_column, None, None
        outer_text = False
        # 3.6.1: the row leaves a nested item right after a heading or an
        # HTML block in it, so no paragraph goes on and the row opens a new
        # block where it stays; the row is indented code that 3.6.0 read as
        # text of an item; and the row is not indented code (see below, and
        # a nested row whose markers are read as before 3.6.1).
        left_leaf = False
        new_code = False
        kept_text = False
        floor_next: int | None = None
        # 3.6.1: the row leaves a nested item, and the row ends an HTML block
        # before it because it leaves the item that holds the block.
        left_item = False
        html_cut = False
        under = current
        if not raw.strip(' \t'):
            text_open = False
        if older_html is not None:
            if not raw.strip(' \t'):
                if older_html == 'blank':
                    older_html_end = index
                    older_html = None
            elif older_html != 'blank' and re.search(older_html, raw, re.I):
                older_html = None
        if fence is not None and fence[3] is not None:
            # Inside a fence, look for the fence's own containers before any
            # new marker: a '- ' or '> ' in the code is code. A row that keeps
            # the fence's quotes but leaves its list item ends the code before
            # it and is read again as ordinary Markdown. A row whose quotes
            # cannot be matched this way takes the older path below.
            inner = _fence_inner_start(raw, fence)
            if inner is None and _fence_quote_end(raw, fence) is not None:
                # When this row or the next row with the fence's mark has the
                # shape of its closing fence (at any indent), the rows up to it
                # are read as before (code that lost its indent, or a closing
                # fence less indented than the item); otherwise the code ends here.
                if fence[7]:
                    # (3.6.0 read the fence's first row as indented code of an
                    # item whose marker row is empty, which ended at this row.)
                    fence = fence[:5] + (-1,) + fence[6:]
                elif fence[5] is None or fence[5] < index:
                    if shaped_rows is None:
                        shaped_rows = _fence_rows(expanded_rows)
                    fence = fence[:5] + (_fence_closer_row(expanded_rows, shaped_rows, index, fence),) + fence[6:]
                if fence[5] < 0:
                    fence = None
            elif inner is None and fence[6] and raw.strip():
                # 3.6.1: a row that does not keep both the outer indent and the
                # quotes of a fence opened past a list item's indent leaves the
                # fence's containers, so the code ends before it.
                fence = None
        if inner is not None:
            assert fence is not None
            prefix, depth, list_item = inner, fence[2], fence[4]
        else:
            if empty_nested is not None:
                # 3.6.1: CommonMark ends an item whose marker row is empty at
                # a blank row right after it.
                if not raw.strip(' \t') and nested_list_indents and nested_list_indents[-1] == empty_nested:
                    nested_list_indents.pop()
                empty_nested = None
            if empty_item is not None:
                # 3.6.1: and so it ends an item at the start of its row. The
                # rows below keep the reading of 3.6.0 (rows past the item's
                # indent are text of the item, or indented code after a blank
                # row), not the nested reading.
                if not raw.strip(' \t') or _columns(raw) < active_base:
                    # (CommonMark also ends it before a row short of the
                    # column one past its marker.)
                    plain_from = empty_item
                    plain_escape = False
                    if empty_rule:
                        # (Neither reading has a list open there.)
                        plain_from = None
                        plain_escape = False
                        active_list_indent = 0
                        active_base = 0
                        nested_list_indents = []
                empty_item = None
            # 3.6.1: CommonMark reads the active item as text of the paragraph
            # before it, or has ended it (the rows of the item keep the reading
            # of 3.6.0).
            text_item = plain_from is not None and plain_from == active_list_indent
            text_marker, text_next = text_next, False
            if raw.strip(' \t'):
                indent = _columns(raw)
                if plain_from is not None and indent < plain_from:
                    plain_from = None
                    left_escape = plain_escape
                    plain_escape = False
                if html_until is not None and html_item is not None and indent < html_item:
                    html_past = True
                fence_row = _FENCE_OPEN.match(raw)
                if (html_until is not None and html_column and outer_item is not None and html_older
                        and outer_item <= indent < min(html_column, active_list_indent)
                        and fence_row is not None
                        and not (fence_row.group(1)[0] == '`' and '`' in fence_row.group(2))):
                    # (A fence that opens on a row that leaves the item at the
                    # start of its row but stays in the item that holds it would
                    # be read outside every item, by 3.6.0's indent of that
                    # item, so a block that 3.6.0 also read as HTML goes on as
                    # in 3.6.0.)
                    html_column = 0
                if html_until is not None and html_column and indent < html_column:
                    # 3.6.1: an HTML block in a nested item ends before a row
                    # that leaves the item (CommonMark). 3.6.0 read the block
                    # on, and read no indented code right after a blank row
                    # that ended it.
                    older_html = html_until if html_older else None
                    if html_until != 'blank' and re.search(html_until, raw, re.I):
                        older_html = None
                    html_until = None
                    html_cut = True
                    html_past = False
            # 3.6.1: a row with the shape of a heading underline that does
            # not reach the nested item of the paragraph above it underlines
            # nothing when 3.6.0 read no underline there (the row was too
            # indented, or 3.6.0 read that paragraph as indented code).
            # CommonMark reads no underline outside the paragraph's item;
            # 3.6.0 read the row as a list marker or text.
            under = current
            para_item = (lazy_prev if lazy_prev is not None
                         else nested_list_indents[-1] if nested_list_indents
                         else active_base if active_base > active_list_indent else None)
            if (current is not None and para_item is not None and _SETEXT.match(raw.lstrip(' \t'))
                    and _columns(raw) < para_item
                    and (not (_SETEXT.match(raw) or (_columns(raw) >= active_list_indent
                                                     and _SETEXT.match(raw[active_list_indent:])))
                         or _older_code_run(lines, index, active_list_indent, older_html_end, html_code_end,
                                            older_runs))):
                under = None
            if (current is not None and older_html is not None and _SETEXT.match(raw.lstrip(' \t'))
                    and (_columns(raw) < (para_item if para_item is not None else active_list_indent)
                         or current['lines'][-1]['quote_depth'])):
                # (Nor does such a row that leaves the item or the quote of
                # the paragraph where 3.6.0 read on an HTML block that 3.6.1
                # ended before it; see older_html.)
                under = None
            prefix, depth, list_item = _row_containers(raw, under)
            if older_html == 'blank' and not raw[prefix:].strip(' \t'):
                # (3.6.0 ended such a block at a row with nothing past its
                # markers, as at a blank row.)
                older_html_end = index
                older_html = None
            if list_item:
                # 3.6.1: CommonMark reads an empty item, or an ordered item
                # that does not start at 1, at or past the active item's
                # indent right after paragraph text as text of the paragraph,
                # so the rows of such an item keep the reading of 3.6.0. So it
                # reads such an item before that indent, when the active item
                # is not open in CommonMark (no list goes on there). After a
                # row that went on in the paragraph of a nested item short of
                # the item, the marker is outside that item and interrupts
                # no paragraph.
                lead = _nested_marker(raw)
                item_row = lead is not None
                plain_from = None
                plain_escape = False
                para_open = ((current is not None and not current['lines'][-1]['quote_depth']
                              and (current['kind'] in ('paragraph', 'list', 'table') or current is outer_code))
                             or text_marker or (text_item and text_open))
                if (lead is not None and (lead[0] >= active_list_indent or text_item) and para_open
                        and (lead[3] or lead[2] not in (None, 1)) and lazy_prev is None):
                    plain_from = prefix
                    plain_escape = False
                    # (The paragraph goes on past an empty item read so.)
                    text_next = lead[3]
                    text_open = True
                if html_until is not None:
                    # (A marker row that goes on in an open HTML block opens
                    # no item in CommonMark, so the rows of its item keep the
                    # reading of 3.6.0.)
                    plain_from = prefix
                    plain_escape = False
                if lead is not None and lead[3]:
                    empty_item = prefix
                    empty_rule = (current is not None and current['kind'] == 'code'
                                  and current is nested_fence_block and not fence_older_code
                                  and _SETEXT.match(raw.lstrip(' \t')) is not None
                                  and lead[0] < active_list_indent)
                if lead is not None and not depth and active_list_indent and lead[0] >= active_list_indent:
                    outer_item = active_list_indent
                elif lead is None or depth or outer_item is None or lead[0] < outer_item:
                    outer_item = None
                held = _held_column(raw) if lead is not None and not depth else None
                outer_root = outer_item
                if held is not None:
                    # A row with two or more list markers opens an item in an
                    # item: the item of its last marker is held by the item of
                    # the marker before it.
                    outer_item = held
                active_list_indent = prefix
                active_base = max(prefix, lead[5]) if lead is not None and lead[3] and not depth else prefix
                active_list_depth = depth
                nested_list_indents = []
            elif active_list_indent and depth and prefix >= active_list_indent:
                list_item = True
                nested_list_indents = []
                if _columns(raw) < active_base:
                    # 3.6.1: CommonMark ends the item before a quote marker
                    # short of its indent (or of the column one past the
                    # marker of an item whose marker row is empty), so the
                    # rows below keep the reading of 3.6.0 (not the nested
                    # reading).
                    plain_from = active_list_indent
                    plain_escape = False
            elif active_list_indent and raw.strip():
                indent = len(raw) - len(raw.lstrip(' \t'))
                if depth == 0 and indent >= active_list_indent and active_list_depth:
                    # An unquoted row after an item in a quote is read as text
                    # of the item, as before 3.6.1 (CommonMark reads it as lazy
                    # paragraph text).
                    prefix = active_list_indent
                    list_item = True
                elif depth == 0 and indent >= active_list_indent:
                    # 3.6.1: a quote or list marker can open past the item's
                    # indent, as at the start of a row (issue #109: "> ```"
                    # under "- 手順" indented with a tab, 4 columns). A list
                    # item opened so keeps its content column for the rows
                    # below that reach it.
                    left_nested = False
                    inner_column = None
                    if (indent < active_base and plain_from is None and html_until is None
                            and not (current is not None and current['kind'] in ('paragraph', 'list', 'quote')
                                     and (indent >= 4 or (not _ends_lazy_paragraph(raw.lstrip(' \t'))
                                                          and _nested_marker(raw) is None)))):
                        # CommonMark ends an item whose marker row is empty
                        # before a row short of the column one past its marker
                        # unless the row goes on in a paragraph of the item,
                        # so the rows below keep the reading of 3.6.0.
                        plain_from = active_list_indent
                        plain_escape = False
                    if (lazy_prev is not None and indent >= lazy_prev
                            and (not nested_list_indents or nested_list_indents[-1] < lazy_prev)):
                        # CommonMark keeps the item of a paragraph that went
                        # on in rows short of it open, so a row that reaches
                        # the item is read in it (a list marker opens an item
                        # in it).
                        nested_list_indents.append(lazy_prev)
                    while nested_list_indents and indent < nested_list_indents[-1]:
                        if inner_column is None:
                            inner_column = nested_list_indents[-1]
                        nested_list_indents.pop()
                        left_nested = True
                    item_indent = (nested_list_indents[-1] if nested_list_indents
                                   else active_base if indent >= active_base else active_list_indent)
                    left_item = left_nested
                    rest = raw[item_indent:]
                    left_leaf = left_nested and (_leaf_block(current, block_contents)
                                                 or _ended_at_blank(lines, current, block_contents, _columns(raw)))
                    # CommonMark: a row that leaves a nested item goes on in
                    # the item's paragraph (lazy continuation) unless it opens
                    # a block that ends the paragraph; when it is indented four
                    # or more columns past the item it stays in, such a row is
                    # indented code there.
                    para_column = inner_column if inner_column is not None else lazy_prev
                    # (A table is read as paragraph text here, as CommonMark
                    # without the table extension reads it, and so is an HTML
                    # block opened four or more columns past the item.)
                    if (para_column is not None and indent < para_column and current is not None
                            and (current['kind'] in ('paragraph', 'list', 'quote', 'table')
                                 or (current['kind'] == 'html_block' and not _leaf_block(current, block_contents)))):
                        if _columns(rest) >= 4 and _ends_lazy_paragraph(rest.lstrip(' \t')) and (
                                current['kind'] == 'html_block' or _html_block_end(rest.lstrip(' \t'), True) is not None
                                or _older_code_run(lines, index, active_list_indent, older_html_end, html_code_end,
                                                   older_runs)):
                            interrupt_code = True
                        else:
                            lazy_next = para_column
                    older_code = (plain_from is not None and indent - active_list_indent >= 4
                                  and _older_code_run(lines, index, active_list_indent, older_html_end, html_code_end,
                                                      older_runs))
                    if plain_from is not None or html_until is not None:
                        # The rows of an item that keeps the reading of 3.6.0
                        # are read at the active item's indent, as in 3.6.0,
                        # and a row that goes on in an open HTML block opens no
                        # block in it (CommonMark).
                        nested, depth, nested_item = 0, 0, False
                        if plain_from is not None:
                            item_indent = active_list_indent
                    else:
                        # 3.6.1: a row that does not go on in the quote of the
                        # paragraph above it underlines nothing (CommonMark
                        # reads no lazy underline), so its list marker opens
                        # an item.
                        quote_para = under is not None and (bool(under['lines'][-1]['quote_depth']) or quote_lazy)
                        nested, depth, nested_item = _row_containers(
                            rest, None if quote_para and not _containers(rest, allow_list=False)[1] else under)
                    lead = _nested_marker(rest) if nested_item else None
                    if lead is None and nested_item and not depth:
                        # A marker whose number is not ASCII digits is text of
                        # the item, as before 3.6.1.
                        nested, nested_item = 0, False
                    elif lead is not None:
                        _start_at, end_at, number, empty, wide, column = lead
                        # (CommonMark reads such a marker row as text of the
                        # paragraph above it: an item that interrupts a
                        # paragraph is not empty and, when ordered, starts at 1.)
                        in_text = (current is not None
                                   and (current['kind'] in ('paragraph', 'list', 'table')
                                        or (current['kind'] == 'html_block'
                                            and not _leaf_block(current, block_contents)))
                                   and not current['lines'][-1]['quote_depth'] and not quote_lazy
                                   and (empty or number not in (None, 1)) and not left_nested and not left_escape
                                   and not (lazy_prev is not None and indent < lazy_prev))
                        if (depth or _html_block_end(rest[column:].lstrip(' \t'), False) is not None
                                or _CONTAINER_MARKER.match(rest, column) is not None):
                            # A list marker followed by a quote marker ("- >
                            # ```", whose fence has kept the older reading
                            # since 3.5.0), by HTML or by another list marker
                            # ("1. - 手順") is read as before 3.6.1, and so are
                            # the rows of its item. In a nested item the row is
                            # text of the item, not indented code after a block
                            # of the nested item, unless 3.6.0 read it as
                            # indented code (after a blank row).
                            kept_text = (item_indent > active_base
                                         and not _older_code_run(lines, index, active_list_indent,
                                                                 older_html_end, html_code_end, older_runs))
                            plain_from = item_indent + column
                            plain_escape = not in_text
                            # (An HTML escape is measured from the active item,
                            # as 3.6.0 measured it.)
                            item_indent = (active_base if item_indent == active_base
                                           and _html_block_end(rest[column:].lstrip(' \t'), False) is None
                                           else active_list_indent)
                            nested, depth, nested_item = 0, 0, False
                            # (Unless the row is such paragraph text, CommonMark
                            # reads an item there, so the row does not go on in a
                            # paragraph.)
                            lazy_next = None
                        elif in_text:
                            # CommonMark: an item that interrupts paragraph
                            # text is not empty and, when ordered, starts at
                            # 1. A row that leaves a nested item on this row,
                            # or the item of a paragraph that went on in the
                            # rows above it short of the item, goes on in that
                            # item's list or opens a list, so it interrupts no
                            # paragraph, and nor does a row that leaves the
                            # quote of the paragraph (also after rows that
                            # went on in it without the quote marker). Text of
                            # the item, as before 3.6.1.
                            nested, depth, nested_item = 0, 0, False
                        elif empty:
                            empty_nested = item_indent + column
                        elif wide:
                            nested = column
                            wide_code = True
                    prefix = item_indent + nested
                    list_item = True
                    nested_open = nested > 0
                    if nested_item or depth:
                        lazy_next = None
                    nested_row = item_indent > active_base
                    if depth:
                        nested_quote_at = item_indent
                    if nested_item and not depth:
                        nested_list_indents.append(prefix if empty_nested is None else empty_nested)
                elif depth == 0:
                    # 3.6.1: a row that leaves the item right after a quote
                    # fence read past the item's indent is not indented code
                    # after that fence (3.6.0 read the fence as text of the
                    # item), and nor is a row that leaves it right after a
                    # fence in a nested item but stays in the item that holds
                    # it (CommonMark reads it as text of that item unless it
                    # opens a fence or an HTML block there).
                    holder = outer_item if outer_item is not None and indent >= outer_item else outer_root
                    left_fence = current is not None and not fence_older_code and (
                        current is nested_fence_block
                        or (current is item_fence_block and holder is not None and indent >= holder
                            and not _hidden_start(raw[holder:])))
                    # (A row that stays in the item that holds the item at
                    # the start of its row is indented code only four or more
                    # columns past that item. So is a row before which an HTML
                    # block ends because the row leaves the item that holds
                    # the block.)
                    left_leaf = ((bool(nested_list_indents) or html_cut)
                                 and (_leaf_block(current, block_contents)
                                      or _ended_at_blank(lines, current, block_contents, _columns(raw)))
                                 and (outer_item is None or indent - outer_item >= 4))
                    # Nor is such a row right after a thematic break, a
                    # heading underline or the row of an empty item read in a
                    # nested item (3.6.0 read the rows of the nested item as
                    # text of the item).
                    kept_text = (bool(nested_list_indents) and outer_item is not None
                                 and 0 <= indent - outer_item < 4 and bool(lines)
                                 and (lines[-1]['kind'] in ('thematic_break', 'heading_underline')
                                      or (lines[-1]['kind'] == 'blank' and bool(lines[-1]['raw'].strip(' \t'))))
                                 and lines[-1]['content_column'] > active_base)
                    outer_text = (outer_item is not None and 0 <= indent - outer_item < 4
                                  and not _ends_lazy_paragraph(raw.lstrip(' \t')))
                    outer_item = None
                    active_list_indent = 0
                    active_base = 0
                    nested_list_indents = []
                else:
                    # 3.6.1: a quote row short of the item's indent leaves the
                    # nested items, and the rows below keep the reading of
                    # 3.6.0 (CommonMark ends the item before it).
                    nested_list_indents = []
                    plain_from = active_list_indent
                    plain_escape = False
            elif raw.strip(' \t'):
                # 3.6.1: so does a row of other white space, which CommonMark
                # reads as text.
                nested_list_indents = []
        if older_html_end == index - 1:
            # 3.6.1: no indented code right after a blank row that ended an
            # HTML block in the reading of 3.6.0 (see older_html).
            kept_text = True
        content = raw[prefix:]
        block_contents.append(content)
        cut = prefix if original is raw else _char_at_column(original, prefix)
        stripped = content.strip(' \t')
        info: MarkdownLine = {'line': index + 1, 'raw': original, 'start': start, 'ending': ending,
                'content_start': start + cut, 'content': original[cut:], 'content_column': prefix,
                'quote_depth': depth, 'list_item': list_item, 'kind': 'paragraph'}
        if cut:
            protected.append((start, start + cut, 'container_prefix'))
        if index < fm_end:
            kind = 'frontmatter'
        elif fence is not None and depth < fence[2]:
            fence = None
            kind = None
        else:
            kind = None
        if kind is None and fence is not None:
            kind = 'code'
            if _closes_fence(content, fence[0], fence[1]): fence = None
        if kind is None and html_until is not None:
            kind = 'html_block'
            if html_until == 'blank':
                if not stripped:
                    html_until = None
                    if not html_older:
                        html_code_end = index
            elif re.search(html_until, content, re.I): html_until = None
            if html_until is None and html_past:
                # 3.6.1: see html_past.
                html_past = False
                if active_list_indent:
                    plain_from = active_list_indent
                    plain_escape = False
        if kind is None:
            marker = _FENCE_OPEN.match(content)
            if marker and not (marker.group(1)[0] == '`' and '`' in marker.group(2)):
                kind = 'code'
                # (mark, length, quotes, item indent or None, list item, closer row,
                # outer indent). None keeps the older row handling for a fence whose
                # containers are not quotes followed by list items (for example
                # "- > ```"). A quote that opens past a list item's indent (3.6.1)
                # is matched after that indent, the outer indent.
                opened = _quote_prefix_end(raw, depth)
                outer = 0
                if opened is None and nested_quote_at:
                    nested_end = _quote_prefix_end(raw[nested_quote_at:], depth)
                    if nested_end is not None:
                        outer = nested_quote_at
                        opened = outer + nested_end
                indent = None
                if opened is not None and opened <= prefix and (list_item or opened == prefix):
                    # The depth a row inside the fence needs to stay in the item
                    # (for an unquoted row that continues an item, prefix is the
                    # item's indent from its marker row).
                    indent = prefix - opened if list_item else 0
                opened_older_code = (_columns(raw) - active_list_indent >= 4
                                     and _older_code_run(lines, index, active_list_indent, older_html_end,
                                                         html_code_end, older_runs))
                fence = (marker.group(1)[0], len(marker.group(1)), depth, indent, list_item, None, outer,
                         opened_older_code and not (nested_row or nested_open) and not depth
                         and active_base > active_list_indent and prefix == active_base)
                fence_outer = outer
                fence_nested = nested_row or nested_open
                fence_opened = True
            elif _columns(content) >= 4 and not kept_text and (
                    current is None or wide_code or interrupt_code or older_code
                    or (current['kind'] == 'code' and not left_fence
                        and (code_floor is None or current is not code_floor[0] or _columns(raw) - code_floor[1] >= 4))
                    # 3.6.1: in a nested item, indented code can also follow a
                    # heading or an HTML block (CommonMark), and so can a row
                    # that leaves the item right after one of them.
                    or (nested_row and current['kind'] in ('heading', 'html_block')
                        and (_leaf_block(current, block_contents)
                             or _ended_at_blank(lines, current, block_contents, _columns(raw))))
                    or (current is older_leaf and current['kind'] in ('heading', 'html_block'))
                    or left_leaf):
                kind = 'code'
                # (Right after a block other than code, only the rules of
                # 3.6.1 read indented code.)
                new_code = current is not None and current['kind'] != 'code'
                if (new_code and not wide_code and not interrupt_code and current['kind'] == 'html_block'
                        and not _leaf_block(current, block_contents)):
                    # 3.6.1: such code right after a blank row that ends an
                    # HTML block, in an item that a list marker read as text
                    # opens (CommonMark), goes on only in the rows indented
                    # four or more columns past that item. The rows short of
                    # it are read as before 3.6.1 (3.6.0 read none of them as
                    # code), not as code at the column of the item that the
                    # rows of the text were read in.
                    reached = _blank_end_items(lines, current, block_contents, _columns(raw))
                    floor_next = max(reached) if reached else None
            elif not stripped:
                kind = 'blank'
            elif _ATX_HEADING.match(content):
                kind = 'heading'
            elif (_SETEXT.match(content) and under is not None and current is not None and not nested_open
                  and current['kind'] in ('paragraph', 'quote', 'list') and not nested_quote_at
                  and (not nested_row or (current['lines'][-1]['content_column'] == prefix
                                          and not _split_after_lazy(current['lines'], prefix, lazy_rows)))):
                # (3.6.1: a quote read past a list item's indent is not the
                # underline of the text before it, as before 3.6.1.) At a
                # nested item's column, the underline makes a heading of the
                # rows of that item's paragraph only, the last rows of the
                # block read at the same column (CommonMark).
                if nested_row:
                    heading_rows: list[MarkdownLine] = []
                    while current['lines'] and current['lines'][-1]['content_column'] == prefix:
                        heading_rows.insert(0, current['lines'].pop())
                    if not current['lines']:
                        # current is the active (last appended) block.
                        blocks.pop()
                    current = {'kind': 'heading', 'lines': heading_rows}
                    blocks.append(current)
                current['kind'] = 'heading'
                for earlier in current['lines']: earlier['kind'] = 'heading'
                kind = 'heading_underline'
            elif _THEMATIC.match(content):
                kind = 'thematic_break'
            elif (current is not None and current['kind'] in ('paragraph', 'quote', 'list') and not nested_open
                  and current['lines'] and '|' in content
                  # (3.6.1: the row of a nested item's marker heads a table
                  # only when 3.6.0 read the same table: the row as text of
                  # the outer item, with as many cells.)
                  and (current['lines'][-1]['line'] != nested_marker_line
                       or (not nested_marker_code
                           and len(_table_cells(nested_marker_older)) == len(_table_cells(content))))
                  and len(_table_cells(content)) == len(_table_cells(block_contents[current['lines'][-1]['line'] - 1]))
                  and all(re.fullmatch(r'[ \t]*:?-+:?[ \t]*', cell) for cell in _table_cells(content))):
                if current['lines']:
                    header = current['lines'].pop()
                    header['kind'] = 'table'
                    if not current['lines']:
                        # current is the active (last appended) block.
                        blocks.pop()
                    blocks.append({'kind': 'table', 'lines': [header]})
                    current = None
                kind = 'table'
            elif current is not None and current['kind'] == 'table' and '|' in content:
                kind = 'table'
            else:
                # A list or quote marker read past a list item's indent (3.6.1)
                # opens no HTML block on its row, as before 3.6.1.
                if not nested_open:
                    html_until = _html_block_end(content.lstrip(' \t'), current is not None
                                                 and current['kind'] in ('paragraph', 'list', 'quote'))
                if html_until is not None:
                    html_past = False
                    html_older = not (_columns(raw) - active_list_indent >= 4
                                      and ((current is not None and current['kind'] == 'code')
                                           or (current is None and bool(lines)
                                               and lines[-1]['kind'] in ('thematic_break', 'heading_underline'))
                                           or _older_code_run(lines, index, active_list_indent,
                                                              older_html_end, html_code_end, older_runs)))
                    # 3.6.1: the column of the item that holds the block, for
                    # a block in a nested item, on a row that leaves a nested
                    # item, right after indented code that 3.6.0 read as text
                    # of an item, or on a row that 3.6.0 did not read as HTML.
                    # (A block right after a table that began on the row of
                    # a nested item's marker, with its delimiter row short of
                    # the outer item, is read in the outer item, as 3.6.0
                    # read the table: CommonMark reads no table there.)
                    marker_table = False
                    if current is not None and current['kind'] == 'table':
                        table_from = len(lines)
                        while table_from and lines[table_from - 1]['kind'] == 'table':
                            table_from -= 1
                        marker_table = (table_from + 1 < len(lines) and lines[table_from]['line'] == nested_marker_line
                                        and _columns(lines[table_from + 1]['raw']) < active_base)
                    html_column = (prefix if (nested_row and not marker_table) or left_item or not html_older
                                   or (current is not None and current is new_code_block) else 0)
                    html_item = prefix if list_item and not html_column and prefix else None
                    kind = 'html_block'
                    if html_until != 'blank' and re.search(html_until, content, re.I): html_until = None
                else:
                    kind = 'list' if list_item else 'quote' if depth else 'paragraph'
        info['kind'] = kind
        quote_lazy = (kind in ('list', 'paragraph') and not depth and not item_row and not nested_open
                      and current is not None and current['kind'] in ('list', 'paragraph', 'quote')
                      and ((current['lines'][-1]['quote_depth'] > 0
                            and bool(current['lines'][-1]['content'].strip(' \t'))) or quote_lazy))
        lines.append(info)
        if kind in ('list', 'table'):
            lazy_column = lazy_next
            if lazy_next is not None:
                lazy_rows.add(index)
        if kind in ('blank', 'thematic_break', 'heading_underline'):
            current = None
            continue
        if kind in ('code', 'frontmatter', 'html_block', 'reference_definition'):
            protected.append((start, start + len(original) + len(ending), kind))
        continue_block = (current is not None and current['kind'] == kind
                          and kind not in ('heading', 'table', 'list'))
        if continue_block and kind == 'quote' and current is not None and current['lines'][0]['quote_depth'] != depth:
            continue_block = False
        if kind == 'list' and current is not None and current['kind'] == 'list' and not _containers(raw)[2]:
            continue_block = True
        if kind == 'paragraph' and current is not None and current['kind'] == 'quote' and depth == 0:
            continue_block = True
            info['kind'] = 'quote'
        if not continue_block:
            current = {'kind': info['kind'], 'lines': []}
            blocks.append(current)
        assert current is not None
        current['lines'].append(info)
        if outer_text and kind == 'code':
            outer_code = current
        if fence_opened:
            # 3.6.1: a fence that opens right below such a fence (in the same
            # run of code rows) takes its place (see left_fence).
            if current is nested_fence_block:
                nested_fence_block = None
            if current is item_fence_block:
                item_fence_block = None
        if fence_outer:
            nested_fence_block = current
        elif fence_nested:
            item_fence_block = current
        if fence_outer or fence_nested:
            fence_older_code = opened_older_code
        if new_code:
            new_code_block = current
        if (kind in ('heading', 'html_block') and len(current['lines']) == 1 and not nested_row
                and active_base > active_list_indent and _columns(raw) - active_list_indent >= 4
                and _older_code_run(lines, index, active_list_indent, older_html_end, html_code_end, older_runs)):
            older_leaf = current
        if floor_next is not None:
            code_floor = (current, floor_next)
        if nested_open:
            nested_marker_line = index + 1
            nested_marker_older = raw[active_list_indent:]
            nested_marker_code = (_columns(raw) - active_list_indent >= 4
                                  and _older_code_run(lines, index, active_list_indent, older_html_end, html_code_end,
                                                      older_runs))
    # Definitions are recognized only at the beginning of a completed leaf
    # paragraph. This both admits multiline labels/destinations/titles and
    # prevents a definition-shaped later row from interrupting existing prose.
    reference_blocks: list[MarkdownBlock] = []
    for block in blocks:
        rows = block['lines']
        offset = 0
        if block['kind'] in ('paragraph', 'list', 'quote', 'heading'):
            contents = [block_contents[row['line'] - 1] for row in rows]
            while offset < len(rows):
                end = reference_definition_end(contents, offset)
                if end is None:
                    break
                reference_rows = rows[offset:end + 1]
                for row in reference_rows:
                    row['kind'] = 'reference_definition'
                    protected.append((row['start'], row['start'] + len(row['raw']) + len(row['ending']),
                                      'reference_definition'))
                reference_blocks.append({'kind': 'reference_definition', 'lines': reference_rows})
                offset = end + 1
        if offset < len(rows):
            reference_blocks.append({'kind': block['kind'], 'lines': rows[offset:]})
    blocks = reference_blocks
    # Inline parsing cannot cross a leaf-block boundary.
    for block in blocks:
        if block['kind'] in ('code', 'frontmatter', 'html_block', 'reference_definition'):
            continue
        first, last = block['lines'][0], block['lines'][-1]
        begin = first['start']
        finish = last['start'] + len(last['raw'])
        segment = list(text[begin:finish])
        for row in block['lines']:
            for position in range(row['start'], row['content_start']):
                segment[position - begin] = ' '
        for left, right, kind in inline_protected_spans(''.join(segment)):
            protected.append((begin + left, begin + right, kind))
    ordered = sorted(protected)
    merged = []
    for left, right, _ in ordered:
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], right))
        else: merged.append((left, right))
    return {'text': text, 'lines': lines, 'blocks': blocks,
            'protected_spans': ordered, 'mask_spans': merged,
            'mask_ends': [right for _, right in merged]}


def _merged_masks(spans: Iterable[tuple[int, int, str]]) -> tuple[list[tuple[int, int]], list[int]]:
    merged = []
    for left, right, _ in sorted(spans):
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], right))
        else:
            merged.append((left, right))
    return merged, [right for _, right in merged]


def line_visible_text(analysis: dict, line_no: int, protected_kinds: Collection[str] | None = None) -> str:
    """Mask chosen opaque kinds; default masks every protected source interval."""
    key = None if protected_kinds is None else frozenset(protected_kinds)
    cached = analysis.setdefault('_line_visible_cache', {})
    cache_key = (line_no, key)
    if cache_key in cached:
        return cached[cache_key]
    row = analysis['lines'][line_no - 1]
    start = row['start']
    end = start + len(row['raw'])
    if not analysis['protected_spans']:
        cached[cache_key] = row['raw']
        return row['raw']
    if protected_kinds is None:
        masks, ends = analysis['mask_spans'], analysis['mask_ends']
    else:
        assert key is not None
        cache = analysis.setdefault('_kind_mask_cache', {})
        if key not in cache:
            cache[key] = _merged_masks(span for span in analysis['protected_spans'] if span[2] in key)
        masks, ends = cache[key]
    begin = bisect_right(ends, start)
    if begin >= len(masks) or masks[begin][0] >= end:
        cached[cache_key] = row['raw']
        return row['raw']
    visible = list(row['raw'])
    for index in range(begin, len(masks)):
        left, right = masks[index]
        if left >= end: break
        for position in range(max(left, start), min(right, end)):
            if visible[position - start] not in '\r\n': visible[position - start] = ' '
    result = ''.join(visible)
    cached[cache_key] = result
    return result


def range_overlaps_protected(analysis: dict, start: int, end: int, protected_kinds: Collection[str] | None = None) -> bool:
    """Whether a nonempty raw-source range intersects any protected atom."""
    if end <= start: return False
    if protected_kinds is None:
        masks, ends = analysis['mask_spans'], analysis['mask_ends']
    else:
        key = frozenset(protected_kinds)
        cache = analysis.setdefault('_kind_mask_cache', {})
        if key not in cache:
            cache[key] = _merged_masks(span for span in analysis['protected_spans'] if span[2] in key)
        masks, ends = cache[key]
    index = bisect_right(ends, start)
    return index < len(masks) and masks[index][0] < end


def decode_source(data: str | bytes | bytearray) -> tuple[str, dict]:
    """入力のバイト列を、検査に使う文字列にする。lint、diff、check で同じ読み方にするための関数。

    UTF-8 として厳密に解き（読めなければ UnicodeDecodeError）、先頭の BOM を1つ外し、
    CRLF と CR を LF にそろえる。戻り値は (文字列, 情報) の組。情報は
    {"bom": BOM があったか, "eol": 元の改行コード}。eol は "lf"、"crlf"、"cr"、
    2種類以上が混ざるときは "mixed"、改行がなければ "none"。

    標準入力が StringIO のようにバイト列を読めないときは、read() した文字列を渡してよい。
    そのときは解く処理を飛ばし、BOM と改行の処理だけをする。
    """
    if isinstance(data, str):
        text = data
    else:
        text = bytes(data).decode("utf-8")
    bom = text.startswith("\ufeff")
    if bom:
        text = text[1:]
    if "\r" in text:
        crlf = text.count("\r\n")
        cr = text.count("\r") - crlf
        lf = text.count("\n") - crlf
        kinds = [name for name, count in (("lf", lf), ("crlf", crlf), ("cr", cr)) if count]
        eol = kinds[0] if len(kinds) == 1 else "mixed"
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    else:
        eol = "lf" if "\n" in text else "none"
    return text, {"bom": bom, "eol": eol}


# ---- 文書の種類と読者 ----
# lint、diff、check の3本が同じ値と名前を使うので、ここに1つだけ置く（ほかは import する）。
# 公開の名前として読むだけにし、書き換えて使う使い方は約束しない。

# (値, 名前, あわせて読む domains のファイル)。順は種類の表のとおり（formal と promo、2.2.0 の script は、あとから足した）
DOC_TYPES = (
    ("pr", "PR説明", ("business.md",)),
    ("article", "技術記事", ("tech.md",)),
    ("incident", "障害報告", ("business.md",)),
    ("proposal", "提案書", ("business.md",)),
    ("minutes", "議事録", ("business.md",)),
    ("manual", "マニュアル", ("tech.md", "business.md")),
    ("slides", "スライド", ("tech.md", "business.md")),
    ("essay", "エッセイ・小説", ("essay.md",)),
    ("formal", "公用文、規程、契約書、仕様書", ("business.md", "tech.md")),
    ("promo", "紹介記事・宣伝文", ("essay.md", "business.md")),
    ("mail", "メール・チャット", ("business.md",)),
    ("paper", "論文・研究レポート", ("tech.md",)),
    ("script", "台詞・脚本", ("essay.md",)),
)
# (値, 名前)
READER_LEVELS = (
    ("expert", "同じ分野の専門家"),
    ("informed", "分野は違うが技術に詳しい人"),
    ("general", "専門知識のない人"),
)


def _normalize_choice(option: str, value: object, rows: Sequence[tuple]) -> str | None:
    """NFKC にし、前後の空白を外し、英字を小文字にして、使える値なら返す。None はそのまま返す。
    使えない値（空の文字列を含む）は、標準エラーにそのまま書ける1行の文の ValueError にする。"""
    if value is None:
        return None
    normalized = unicodedata.normalize("NFKC", str(value)).strip().lower()
    for row in rows:
        if row[0] == normalized:
            return normalized
    # 空や空白だけの値は、目に見えないので「（空）」と書く（--stance、--fail-on と同じ）
    shown = value if str(value).strip() else "（空）"
    # 値の一覧の閉じ括弧と「です」の間に空白を入れない（設計の文どおり。反証で見つけた例）
    raise ValueError("{} に使えない値です: {}。使えるのは {}です。".format(
        option, shown, "、".join("{}（{}）".format(row[0], row[1]) for row in rows)))


def normalize_doc_type(value: object) -> str | None:
    """--doc-type の値を正規化する（SLIDES、前後の空白、全角も slides）。None はそのまま。使えない値は ValueError。"""
    return _normalize_choice("--doc-type", value, DOC_TYPES)


def normalize_reader(value: object) -> str | None:
    """--reader の値を正規化する。None はそのまま。使えない値は ValueError。"""
    return _normalize_choice("--reader", value, READER_LEVELS)


def context_label(doc_type: object, reader: object) -> str:
    """lint と diff の人が読む出力で、種類と読者を書く行の初めの部分（「文書の種類: スライド（slides）、読者: 指定なし。」）。"""
    doc_type, reader = normalize_doc_type(doc_type), normalize_reader(reader)
    kinds, readers = dict(row[:2] for row in DOC_TYPES), dict(READER_LEVELS)
    return "文書の種類: {}、読者: {}。".format(
        "{}（{}）".format(kinds[doc_type], doc_type) if doc_type else "指定なし",
        "{}（{}）".format(readers[reader], reader) if reader else "指定なし")


# ---- 語の一覧（.yomiyasu-words/ の allow.txt と flag.txt）----
# lint、diff、check、フックの4本が同じ探し方と読み方を使うので、ここに1つだけ置く。
# .git まで上へたどり、linked worktree に一覧がなければ元の checkout を探す。.yomiyasu/ の中は探さない。

WORDS_FOLDER = ".yomiyasu-words"
# (キーの先頭に付ける語, ファイルの名前)。context.words のキーと出力の行の順もこの順
WORDS_FILES = (("allow", "allow.txt"), ("flag", "flag.txt"))
WORDS_MAX_LINES = 10000
# 3.0.0: flag.txt の「使わない語<TAB>使う語」の使う語の字数。使う語は文書にない字のまま出力に出るので、
# flag-patterns.txt の名前（PATTERN_NAME_MAX）と同じように上限を置く
FLAG_REPLACEMENT_MAX = 80
# 3.0.0: 語の正規表現の一覧（1行に「名前<TAB>正規表現」）。WORDS_FILES とは別に読み、ファイルがあるときだけ context.words に
# flag_patterns_lines と flag_patterns_sha256 を足す（ないときの出力は前と一字も同じ）
PATTERNS_FILE = "flag-patterns.txt"
PATTERNS_MAX = 500              # パターンの数
PATTERN_NAME_MAX = 40           # 名前の字数
PATTERN_MAX_LENGTH = 200        # 正規表現の字数
PATTERN_MAX_REPEAT = 30         # {m,n} の n
PATTERN_MAX_COST = 512          # 1つのパターンが1か所で試す数（繰り返しの幅と選択肢の数の積）
PATTERNS_MAX_COST = 512         # 全パターンの試す数の合計（時間はこの合計にほぼ比例する。10万字の行で、最短一致の繰り返しを重ねた最悪の組が手元の macOS で約0.7秒、CI の Linux でも2秒より十分短く終わる数。1,024 では CI で2秒を超えた）
# ないファイル（とフォルダ）は一覧なし。ほかの読めない理由は終了コード2
_WORDS_ABSENT = (FileNotFoundError, NotADirectoryError)


class WordsError(Exception):
    """語の一覧を読めない（ないフォルダの --words、UTF-8 でない、1万行を超える、開けない）。終了コード2にする。
    str() は標準エラーにそのまま書ける1行の文（入力の誤りの「Error opening file …」と同じ形）。"""


def _words_home(value: str) -> str:
    """--words の値の頭の ~ を、ホームフォルダに置き換える（check と hook の _home_path と同じ決まり）。"""
    if isinstance(value, str) and (value == "~" or value[:2] in ("~/", "~" + os.sep)):
        try:
            configured = (os.environ.get("USERPROFILE", os.environ.get("HOMEDRIVE", "") + os.environ.get("HOMEPATH", ""))
                          if os.name == "nt" else os.environ.get("HOME"))
            if configured is not None and not os.path.splitdrive(configured)[1].strip().strip("/" + os.sep):
                return value
            home = str(Path("~").expanduser())
            expanded = str(Path(value).expanduser())
        except Exception:  # pwd を読めない環境など
            return value
        if (not home.startswith("~") and os.path.splitdrive(home)[1].strip().strip("/" + os.sep)
                and not expanded.startswith("~")):
            return expanded
    return value


def _shared_checkout(common_dir: Path) -> Path | None:
    """共有の git フォルダから元の checkout を決める。config と config.worktree（extensions.worktreeConfig のとき、git は
    core.worktree をこちらに移す）の [core] を読み、あとに書いた値を使う。worktree があればその先（submodule の git
    フォルダに書かれる。相対の値は git フォルダから数える）。なければ、bare でなく、フォルダの名前が .git のときだけその親。
    どちらでもなければ None。config がないときと開けないときは、書いてないものとして扱う。UTF-8 でない字は置き換えて読み、
    ほかの行の値は使う。
    読むのは git が書く形（1行に「キー = 値」）だけ。"""
    worktree, bare = None, False
    for name in ("config", "config.worktree"):
        path = common_dir / name
        if not _path_matches(path.is_file):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        section = None
        for row in text.lstrip("\ufeff").splitlines():
            row = row.strip()
            if row.startswith("["):
                section = row[1:].partition("]")[0].strip().lower()
            elif section == "core":
                key, sep, value = row.partition("=")
                key, value = key.strip().lower(), value.strip().strip('"')
                if sep and key == "worktree" and value:
                    worktree = Path(absolute_path(str(common_dir / value)))
                elif sep and key == "bare":
                    bare = value.lower() in ("true", "yes", "on", "1")
    if worktree is not None:
        return worktree
    return common_dir.parent if common_dir.name == ".git" and not bare else None


def _worktree_words_folder(git_file: Path) -> str | None:
    """linked worktree の .git ファイルの gitdir と commondir から、元の checkout の語の一覧を探す。
    checkout は _shared_checkout で決める（共有の git フォルダの core.worktree か、bare でない .git の親）。
    .git ファイルや commondir を読めないとき、checkout が決まらないとき（bare リポジトリなど）は None。"""
    try:
        marker = git_file.read_text(encoding="utf-8").strip()
        if not marker.startswith("gitdir:"):
            return None
        target = marker.removeprefix("gitdir:").strip()
        if not target:
            return None
        git_dir = git_file.parent / target
        # commondir も、ふつうのファイルのときだけ読む（.git と同じ理由。名前付きパイプなどは開かない）
        if not _path_matches((git_dir / "commondir").is_file):
            return None
        common = (git_dir / "commondir").read_text(encoding="utf-8").strip()
        if not common:
            return None
        checkout = _shared_checkout(Path(absolute_path(str(git_dir / common))))
        if checkout is None:
            return None
        folder = checkout / WORDS_FOLDER
        return str(folder) if _path_matches(folder.is_dir) else None
    except (OSError, UnicodeError, ValueError):
        return None


def find_words_folder(cwd: str | None, option: str | None = None) -> str | None:
    """語の一覧のフォルダの絶対パスか None（フォルダがない）。

    1 option（--words）があれば、そのフォルダ（相対パスは cwd から。ないかフォルダでなければ WordsError）。
    2 cwd から上へたどり、.git（フォルダでもファイルでもよい）がある最初のフォルダの .yomiyasu-words/。
    .git がファイルで一覧のフォルダがなければ、gitdir と commondir から元の checkout の一覧を探す。
    3 git の外では cwd の .yomiyasu-words/。2と3は、フォルダがなければ None。cwd が None（作業ディレクトリを
    読めない）ときは、2と3を探さずに None、相対パスの option は WordsError。"""
    if option is not None:
        value = _words_home(option)
        if not str(value).strip():
            raise WordsError("--words に空の値は使えません")
        if not Path(value).is_absolute():
            if cwd is None:
                raise WordsError("Error opening folder {}: 作業ディレクトリを読めないため、相対パスを決められません".format(option))
            value = str(Path(cwd) / value)
        folder = absolute_path(value)
        if not _path_matches(Path(folder).is_dir):
            reason = "フォルダではありません" if _path_matches(Path(folder).exists) else "フォルダがありません"
            raise WordsError("Error opening folder {}: --words の{}".format(option, reason))
        return folder
    if cwd is None:
        return None
    origin = Path(absolute_path(cwd))
    current = origin
    while True:
        git_path = current / ".git"
        if _path_matches(git_path.exists):
            folder = current / WORDS_FOLDER
            break
        parent = current.parent
        if parent == current:
            folder = origin / WORDS_FOLDER
            break
        current = parent
    if _path_matches(folder.is_dir):
        return str(folder)
    # .git がふつうのファイルのときだけ中を読む（フォルダなら linked worktree でない。名前付きパイプなどは開かない）
    return _worktree_words_folder(git_path) if _path_matches(git_path.is_file) else None


def _words_lines(path: str, data: bytes) -> list[str]:
    """1つのファイルのバイト列を語の並びにする。UTF-8 でないときと1万行を超えるときは WordsError（行番号つき）。"""
    words = []
    for row in _words_text_rows(path, data):
        word = row.strip()
        if word and not word.startswith("#"):
            words.append(word)
    return words


def _flag_entries(path: str, data: bytes) -> list[tuple[str, str]]:
    """flag.txt を (使わない語, 使う語) の並びにする。行の前後の空白（TAB も）を除いてから最初の TAB で分け、
    左と右の前後の空白を除く。TAB がなければ使う語は ""。空行とコメントは除く。行頭が TAB の行（字下げした語）は、
    2.5.0 までと同じく1語として読む。使う語の中に TAB が残る行（3列の行）と、使う語が FLAG_REPLACEMENT_MAX 字を
    超える行は WordsError（ファイル名と行番号つき）。UTF-8 でないときと1万行を超えるときも WordsError。
    使う語が使わない語と同じ行は、使う語のない行として読む（どの当たりも使う語の中に収まり、その語の指摘が
    1つも出なくなるのを避ける）。"""
    entries = []
    for number, row in enumerate(_words_text_rows(path, data), 1):
        row = row.strip()
        if not row or row.startswith("#"):
            continue
        word, _, replacement = row.partition("\t")
        word, replacement = word.strip(), replacement.strip()
        if "\t" in replacement:
            raise WordsError("Error opening file {}: {}行目の使う語の中にタブがあります（1行に書けるのは"
                             "「使わない語<TAB>使う語」の2つまでです）".format(path, number))
        if len(replacement) > FLAG_REPLACEMENT_MAX:
            raise WordsError("Error opening file {}: {}行目の使う語は {} 字までです".format(
                path, number, FLAG_REPLACEMENT_MAX))
        entries.append((word, "" if replacement == word else replacement))
    return entries


def _words_text_rows(path: str, data: bytes) -> list[str]:
    """1つのファイルのバイト列を行の並びにする（BOM を外し、改行をそろえる）。UTF-8 でないときと1万行を超えるときは
    WordsError（行番号つき）。"""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as error:
        before = data[:error.start]
        line = before.count(b"\n") + before.count(b"\r") - before.count(b"\r\n") + 1
        raise WordsError("Error opening file {}: UTF-8 として読めません（{}行目）".format(path, line))
    text = decode_source(data)[0]
    rows = text.split("\n")
    if rows and rows[-1] == "":
        rows.pop()
    if len(rows) > WORDS_MAX_LINES:
        raise WordsError("Error opening file {}: 行が多すぎます（{}行目。{:,}行までです）".format(
            path, WORDS_MAX_LINES + 1, WORDS_MAX_LINES))
    return rows


class _PatternError(ValueError):
    """flag-patterns.txt の1行の正規表現を使えない理由。"""


_PATTERN_META = frozenset(".^$*+?{}[]\\|()")
# \ のあとに書ける英字（字の種類と、幅のない位置）。\z（3.14 から）、\x、\u、\N、後方参照などは使えない
_PATTERN_ESCAPE_CLASS = frozenset("dDwWsS")
_PATTERN_ESCAPE_ZERO = frozenset("bBAZ")
_PATTERN_ESCAPE_CHAR = {"t": "\t", "n": "\n"}


def _pattern_escape(pattern: str, index: int, in_class: bool) -> tuple[int, str, str | None]:
    """index の \\ のあと。(次の位置, 種類（"lit"、"cls"、"zero"）, 字か None)。"""
    if index + 1 >= len(pattern):
        raise _PatternError("行の終わりに \\ だけがあります")
    char = pattern[index + 1]
    if char in _PATTERN_ESCAPE_CLASS:
        return index + 2, "cls", None
    if char in _PATTERN_ESCAPE_CHAR:
        return index + 2, "lit", _PATTERN_ESCAPE_CHAR[char]
    if char in _PATTERN_ESCAPE_ZERO and not in_class:
        return index + 2, "zero", None
    if char.isascii() and char.isalnum():
        raise _PatternError("\\{} は使えません（使えるのは \\d \\D \\w \\W \\s \\S \\b \\B \\A \\Z \\t \\n と、記号の前の \\）"
                            .format(char))
    return index + 2, "lit", char


def _pattern_class(pattern: str, index: int) -> int:
    """index の [ から ] までの字の組。次の位置。入れ子の [ と、--、&&、~~、|| は断る（Python が FutureWarning を出す）。"""
    position = index + 1
    if position < len(pattern) and pattern[position] == "^":
        position += 1
    first = True
    previous = None
    while True:
        if position >= len(pattern):
            raise _PatternError("[ が閉じていません")
        char = pattern[position]
        if char == "]" and not first:
            return position + 1
        if char == "\\":
            position = _pattern_escape(pattern, position, True)[0]
            previous = None
        else:
            if char == "[":
                raise _PatternError("[ ] の中の [ は \\[ と書いてください")
            if char in "-&~|" and previous == char:
                raise _PatternError("[ ] の中の {0}{0} は使えません（\\{0} と書いてください）".format(char))
            previous = char
            position += 1
        first = False


def _pattern_sequence(pattern: str, index: int, depth: int) -> tuple[int, list[list[str]], int]:
    """選択肢の並びを読む。(次の位置, 選択肢ごとの必ず当たる字の並びのリスト, 試す数)。試す数は、選択肢の試す数の和。"""
    branches = []
    runs = []
    run = ""
    cost = 1
    total = 0
    while index < len(pattern) and pattern[index] != ")":
        char = pattern[index]
        if char == "|":
            if run:
                runs.append(run)
            branches.append(runs)
            total += cost
            runs, run, cost = [], "", 1
            index += 1
            continue
        inner_runs = None
        if char == "(":
            if pattern.startswith("(?:", index):
                kind, start = "group", index + 3
            elif pattern.startswith("(?=", index) or pattern.startswith("(?!", index):
                kind, start = "look", index + 3
            elif pattern.startswith("(?<=", index) or pattern.startswith("(?<!", index):
                kind, start = "look", index + 4
            elif pattern.startswith("(?", index):
                raise _PatternError("(? の組は (?: (?= (?! (?<= (?<! だけです（印、名前、原子団、注釈、条件は使えません）")
            else:
                raise _PatternError("取り込む組 ( ) は使えません。(?: ) と書いてください")
            end, inner, inner_cost = _pattern_sequence(pattern, start, depth + 1)
            if end >= len(pattern):
                raise _PatternError("( が閉じていません")
            end += 1
            single = False
            if kind == "group" and len(inner) == 1:
                inner_runs = inner[0]
            atom_kind = kind
        elif char == "[":
            end, atom_kind, literal, inner_cost, single = _pattern_class(pattern, index), "cls", None, 1, True
        elif char == "\\":
            end, atom_kind, literal = _pattern_escape(pattern, index, False)
            inner_cost, single = 1, atom_kind != "zero"
        elif char == ".":
            end, atom_kind, literal, inner_cost, single = index + 1, "cls", None, 1, True
        elif char in "^$":
            end, atom_kind, literal, inner_cost, single = index + 1, "zero", None, 1, False
        elif char in _PATTERN_META:
            raise _PatternError("{0} は、字として使うなら \\{0} と書いてください（繰り返しなら、前に字か組が要ります）".format(char))
        else:
            end, atom_kind, literal, inner_cost, single = index + 1, "lit", char, 1, True
        # 繰り返し
        quantifier = pattern[end] if end < len(pattern) else ""
        width, optional, repeated = 1, False, False
        if quantifier in ("*", "+"):
            raise _PatternError("上限のない繰り返し（* と +）は使えません。{0,30} のように上限を書いてください")
        if quantifier == "{":
            close = pattern.find("}", end)
            body = pattern[end + 1:close] if close >= 0 else ""
            pieces = body.split(",")
            if close < 0 or len(pieces) > 2 or not all(piece.isdigit() and piece.isascii() for piece in pieces):
                raise _PatternError("{ の書き方は {m} か {m,n} です（上限のない {m,} と、{,n} は使えません）")
            low, high = int(pieces[0]), int(pieces[-1])
            if high > PATTERN_MAX_REPEAT or low > high:
                raise _PatternError("繰り返しの上限は {} までです".format(PATTERN_MAX_REPEAT))
            if not single:
                raise _PatternError("{m,n} を付けられるのは1字の要素だけです（組に付けられるのは ? だけです）")
            width, optional, repeated, end = high - low + 1, low == 0, high > 1, close + 1
        elif quantifier == "?":
            if atom_kind in ("zero", "look"):
                raise _PatternError("幅のない位置（^ $ \\b や先読み・後読み）には ? を付けられません")
            width, optional, end = 2, True, end + 1
        if quantifier in ("{", "?") and end < len(pattern):
            if pattern[end] == "+":
                raise _PatternError("所有の繰り返し（?+ など）は Python 3.9 で使えません")
            if pattern[end] == "?":
                end += 1        # 最短一致
            if end < len(pattern) and pattern[end] in "*+?{":
                raise _PatternError("繰り返しが重なっています")
        # 必ず当たる字（? と {0,n} の外で、先読み・後読みの外の字）
        if atom_kind == "lit" and not optional:
            assert literal is not None      # "lit" の要素はいつも字を持つ
            run += literal
            if repeated:
                # x{m,n} の x は2回以上続くことがあるので、x の前と後で字の並びを分ける（ba{2}c は ba と ac）
                runs.append(run)
                run = literal
        else:
            if run:
                runs.append(run)
                run = ""
            if inner_runs is not None and not optional:
                runs.extend(inner_runs)
        cost *= width * inner_cost
        if cost > PATTERN_MAX_COST:
            raise _PatternError("試す組み合わせが多すぎます（繰り返しの幅と選択肢の数の積は {:,} までです）".format(PATTERN_MAX_COST))
        index = end
    if run:
        runs.append(run)
    branches.append(runs)
    total += cost
    if total > PATTERN_MAX_COST:
        raise _PatternError("試す組み合わせが多すぎます（繰り返しの幅と選択肢の数の積は {:,} までです）".format(PATTERN_MAX_COST))
    return index, branches, total


def check_pattern(pattern: str) -> tuple[re.Pattern[str], tuple[tuple[str, ...], ...], int]:
    """flag-patterns.txt の正規表現を確かめる。(組んだ正規表現, 一番上の選択肢ごとの必ず当たる字の並び, 試す数)。
    使えない書き方は _PatternError（理由の文）。Python の版で意味の変わる書き方と、手間が行の長さに比例しない書き方を断る。"""
    import warnings
    if not pattern:
        raise _PatternError("正規表現が空です")
    if len(pattern) > PATTERN_MAX_LENGTH:
        raise _PatternError("正規表現は {} 字までです".format(PATTERN_MAX_LENGTH))
    end, branches, cost = _pattern_sequence(pattern, 0, 0)
    if end != len(pattern):
        raise _PatternError(") が多すぎます")
    required = []
    for runs in branches:
        runs = tuple(run for run in runs if run.strip())
        if not runs:
            raise _PatternError("どの選択肢にも、? や繰り返し、先読み・後読みの外に、必ず当たる字を1字以上書いてください")
        required.append(runs)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            compiled = re.compile(pattern)
        except re.error as error:
            raise _PatternError("正規表現の誤り（{}）".format(error))
    if caught:
        raise _PatternError("Python が警告を出す書き方です（{}）".format(caught[0].message))
    if compiled.groups:
        raise _PatternError("取り込む組 ( ) は使えません。(?: ) と書いてください")
    return compiled, tuple(required), cost


def _patterns_lines(path: str, data: bytes) -> list[tuple[str, str, re.Pattern[str], tuple[tuple[str, ...], ...]]]:
    """flag-patterns.txt のバイト列を [(名前, 正規表現の文字列, 組んだ正規表現, 必ず当たる字の並び)] にする。
    使えない行は WordsError（ファイル名と行番号つき）。"""
    rows = _words_text_rows(path, data)
    patterns = []
    total = 0
    for number, row in enumerate(rows, 1):
        if not row.strip() or row.lstrip().startswith("#"):
            continue
        if "\t" not in row:
            raise WordsError("Error opening file {}: {}行目に、名前と正規表現を分けるタブがありません".format(path, number))
        name, pattern = row.split("\t", 1)
        # 正規表現の前後は半角の空白とタブだけを除く（全角の空白は正規表現の字として残す。空白で終わる形は [ ] と書く）
        name, pattern = name.strip(), pattern.strip(" \t")
        if not name:
            raise WordsError("Error opening file {}: {}行目の名前が空です".format(path, number))
        if len(name) > PATTERN_NAME_MAX:
            raise WordsError("Error opening file {}: {}行目の名前は {} 字までです".format(path, number, PATTERN_NAME_MAX))
        if len(patterns) >= PATTERNS_MAX:
            raise WordsError("Error opening file {}: パターンが多すぎます（{}行目。{:,}個までです）".format(
                path, number, PATTERNS_MAX))
        try:
            compiled, required, cost = check_pattern(pattern)
        except _PatternError as error:
            raise WordsError("Error opening file {}: {}行目の正規表現を使えません（{}）".format(path, number, error))
        total += cost
        if total > PATTERNS_MAX_COST:
            raise WordsError("Error opening file {}: {}行目までで、試す組み合わせの合計が多すぎます（{:,} までです）".format(
                path, number, PATTERNS_MAX_COST))
        patterns.append((name, pattern, compiled, required))
    return patterns


def load_words(folder: str) -> dict | None:
    """フォルダの allow.txt と flag.txt を読む。どちらもないときは None（一覧なし）。

    戻り値は {"path": フォルダ, "allow": 語のタプル, "flag": 語のタプル, "allow_lines": 語の数, "flag_lines": 語の数,
    "allow_sha256": 中身の SHA-256 か None, "flag_sha256": …, "flag_replacements": {使わない語: 使う語}}。
    flag は TAB の左だけ。ないほうのファイルは、語なし、数0、SHA-256 は None。
    3.0.0: flag-patterns.txt があれば、"flag_patterns"（(名前, 正規表現の文字列, 組んだ正規表現, 必ず当たる字の並び) の
    タプル）、"flag_patterns_lines"（パターンの数）、"flag_patterns_sha256" も足す（ないときは、この3つのキーを足さない）。
    flag-patterns.txt だけがあっても一覧ありとみなす。読めないファイルと使えないパターンは WordsError。"""
    import hashlib
    result = {"path": folder, "flag_replacements": {}}
    found = False
    for key, name in WORDS_FILES + (("flag_patterns", PATTERNS_FILE),):
        path = str(Path(folder) / name)
        try:
            with Path(path).open("rb") as handle:
                data = handle.read()
        except _WORDS_ABSENT:
            if key == "flag_patterns":
                continue
            words, digest = [], None
        except (OSError, ValueError) as error:
            reason = getattr(error, "strerror", None) or error
            raise WordsError("Error opening file {}: ファイルを開けません（{}）".format(path, reason))
        else:
            found = True
            if key == "flag":
                entries = _flag_entries(path, data)
                result["flag_replacements"] = {word: replacement for word, replacement in entries if replacement}
                words = [word for word, _ in entries]
            else:
                reader = _patterns_lines if key == "flag_patterns" else _words_lines
                words = reader(path, data)
            digest = hashlib.sha256(data).hexdigest()
        result[key] = tuple(words)
        result[key + "_lines"] = len(words)
        result[key + "_sha256"] = digest
    return result if found else None


def resolve_words(cwd: str | None, option: str | None = None, disabled: bool = False) -> dict | None:
    """--words と --no-words から語の一覧を決める。一覧を使うときは load_words の値、使わないときは None。
    disabled（--no-words）なら探さない。cwd は作業ディレクトリ（読めなければ None）。読めない一覧は WordsError。"""
    if disabled:
        return None
    folder = find_words_folder(cwd, option)
    return load_words(folder) if folder is not None else None


def current_directory() -> str | None:
    """作業ディレクトリか、読めない（消えた）ときは None。"""
    try:
        return str(Path.cwd())
    except OSError:
        return None


# ---- コマンドラインで渡されたファイルを読む範囲（3.0.0）----
# lint、diff、check の3本は、コマンドラインで名前を渡されたファイルのうち、作業フォルダの中で、作業フォルダからの道筋に
# 点で始まる部分（.env、.git/、sub/.secret/ など）がないものだけを読む。編集中の文書に紛れ込んだ指示で、事前に許された
# コマンドが鍵や認証のファイルを読んで中身を出さないようにするため。標準入力（-）はいつでも読める。道具が自分で探すフォルダ
# （状態フォルダ .yomiyasu/、語の一覧 .yomiyasu-words/、references/lists/）と --words のフォルダは、ここでは見ない。
# 語の一覧を探すときは、linked worktree の .git ファイルと、git フォルダの commondir、config、config.worktree も読む
# （_worktree_words_folder）。

INPUT_PATH_OUTSIDE = "作業フォルダの外にあるファイルは読みません"
INPUT_PATH_HIDDEN = "名前が点で始まるファイルと、名前が点で始まるフォルダの中のファイルは読みません"
INPUT_PATH_NO_CWD = "作業フォルダを読めないため、読んでよいファイルか決められません"


def input_path_problem(path: str) -> str | None:
    """コマンドラインで渡されたファイルのパスを読んでよいか。読んでよければ None、読まないなら理由の文
    （INPUT_PATH_OUTSIDE、INPUT_PATH_HIDDEN、INPUT_PATH_NO_CWD のどれか）を返す。ファイルは開かない。

    - は標準入力なので読んでよい。ほかは、シンボリックリンクをたどった本当の場所（os.path.realpath）で比べる。
    作業フォルダの外（Windows でドライブが違うときも）か、作業フォルダからの道筋に点で始まる部分があれば読まない。
    パスに NUL を含むときは None を返し、開くときの誤りに任せる（どこも開けない）。ほかの理由で場所を決められないときは
    外とみなす。"""
    if path == "-":
        return None
    try:
        base = os.path.normcase(os.path.realpath(os.getcwd()))  # noqa: PTH109 -- same os module as the os.path calls (tests swap it for ntpath)
    except OSError:
        return INPUT_PATH_NO_CWD
    if "\0" in path:
        return None
    try:
        target = os.path.normcase(os.path.realpath(path))
    except (OSError, ValueError, TypeError):
        return INPUT_PATH_OUTSIDE
    parts = _parts_inside(base, target)
    if parts is None:
        return INPUT_PATH_OUTSIDE
    if any(part.startswith(".") for part in parts):
        return INPUT_PATH_HIDDEN
    return None


def _parts_inside(base: str, target: str) -> list[str] | None:
    """target が作業フォルダ base の中なら、base からの道筋の部分のリスト（base そのものなら空）、外なら None。

    まず文字列で比べる。合わないときは、target から上のフォルダをたどり、base と同じフォルダ（os.path.samestat）が
    あるかを見る。macOS で大文字と小文字だけが違うパスや、日本語の名前の NFC と NFD だけが違うパスは、realpath と
    normcase では同じ文字列にならないが、同じフォルダなので中とみなす（3.0.0）。"""
    try:
        if os.path.commonpath([base, target]) == base:
            relative = os.path.relpath(target, base)
            return [] if relative == os.curdir else relative.split(os.sep)  # noqa: PTH206 -- split relpath by the os.path flavor
    except ValueError:
        # Windows でドライブが違う（C: と D:）など。下で同じフォルダかを見る
        pass
    try:
        base_stat = os.stat(base)  # noqa: PTH116 -- paired with os.path.samestat on the same os module
    except (OSError, ValueError):
        return None
    if not getattr(base_stat, "st_ino", 0):
        # ファイルの番号を持たないファイルシステムでは、同じフォルダかを決められない
        return None
    parts = []
    current = target
    while True:
        try:
            if os.path.samestat(os.stat(current), base_stat):  # noqa: PTH116 -- paired with os.path.samestat
                parts.reverse()
                return parts
        except (OSError, ValueError):
            pass
        parent, name = os.path.split(current)
        if not name or parent == current:
            return None
        parts.append(name)
        current = parent


def words_context(words: dict) -> dict:
    """JSON の context.words と check の記録の options.words に入れる5つのキー（この順）。flag-patterns.txt があるときだけ、
    そのあとに flag_patterns_lines と flag_patterns_sha256 を足して7つにする。"""
    context = {"path": words["path"], "allow_lines": words["allow_lines"], "flag_lines": words["flag_lines"],
               "allow_sha256": words["allow_sha256"], "flag_sha256": words["flag_sha256"]}
    if words.get("flag_patterns_sha256") is not None:
        context["flag_patterns_lines"] = words["flag_patterns_lines"]
        context["flag_patterns_sha256"] = words["flag_patterns_sha256"]
    return context


def words_label(context: dict) -> str:
    """人が読む出力の「語の一覧: <パス>（allow N語、flag N語）。」。flag-patterns.txt があれば「、flag-patterns N行」を足す。
    context は words_context の値（読むだけ）。"""
    patterns = ("、flag-patterns {}行".format(context["flag_patterns_lines"])
                if context.get("flag_patterns_sha256") is not None else "")
    return "語の一覧: {}（allow {}語、flag {}語{}）。".format(context["path"], context["allow_lines"], context["flag_lines"],
                                                           patterns)
