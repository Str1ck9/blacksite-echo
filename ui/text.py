"""Text layout helpers."""

from __future__ import annotations

import re
from typing import Any

import pygame

_WORD_RE = re.compile(r"\S+")


def wrap_spans(text: str, measure: Any, max_width: int) -> list[tuple[int, int]]:
    """Word-wrap *text* into ``(start, end)`` index spans of the original string.

    Explicit newlines are preserved (each starts a new span). Spaces at a wrap
    point are dropped from the spans. Words wider than *max_width* are split by
    character. Because spans index the original text, a typewriter-revealed
    prefix can be laid out with the full text's line breaks (no reflow).
    """
    spans: list[tuple[int, int]] = []
    pos = 0
    for raw in text.split("\n"):
        end_of_raw = pos + len(raw)
        words = [(pos + m.start(), pos + m.end()) for m in _WORD_RE.finditer(raw)]
        if not words:
            spans.append((pos, end_of_raw))
        else:
            line_start = pos
            line_end: int | None = None
            for ws, we in words:
                if line_end is not None and measure(text[line_start:we]) > max_width:
                    spans.append((line_start, line_end))
                    line_start, line_end = ws, None
                # An over-long word is broken by character.
                while measure(text[line_start:we]) > max_width and we - line_start > 1:
                    c = line_start + 1
                    while c < we - 1 and measure(text[line_start:c + 1]) <= max_width:
                        c += 1
                    spans.append((line_start, c))
                    line_start = c
                line_end = we
            spans.append((line_start, line_end if line_end is not None else line_start))
        pos = end_of_raw + 1
    return spans


def wrap_text(text: str, font: pygame.font.Font, max_width: int) -> list[str]:
    """Word-wrap *text* to *max_width* pixels using *font* metrics."""
    return [text[a:b] for a, b in wrap_spans(text, lambda s: font.size(s)[0], max_width)]
