"""Helpers for printing untrusted text safely and briefly."""

from __future__ import annotations

import re

MAX_LINE_LENGTH = 300
UNSAFE_CHARACTER = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069]"
)


def escape(line: str) -> str:
    """Make control and text-direction characters visible and harmless."""
    return UNSAFE_CHARACTER.sub(
        lambda m: (
            f"\\x{ord(m.group()):02x}"
            if ord(m.group()) < 0x100
            else f"\\u{ord(m.group()):04x}"
        ),
        line,
    )


def squash(text: str) -> str:
    """Lower the case and collapse white space, to compare texts loosely."""
    return " ".join(text.lower().split())


def clip(line: str, limit: int = MAX_LINE_LENGTH) -> str:
    """Shorten an overlong line and say how much was cut."""
    if len(line) <= limit:
        return line
    return f"{line[:limit]}... [+{len(line) - limit} chars]"
