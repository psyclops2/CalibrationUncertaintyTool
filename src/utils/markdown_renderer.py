from __future__ import annotations

import re
import markdown

_INLINE_CODE_RE = re.compile(r'(`+[^`]*`+)')
_MULTIPLY_ASTERISK_RE = re.compile(r'(?<=[0-9A-Za-z_)\]}])\*(?=[0-9A-Za-z_(\[{])')


def _escape_math_asterisks(text: str) -> str:
    """Escape multiplication asterisks like 0.1*0.15 so Markdown does not turn them into <em>."""
    parts = _INLINE_CODE_RE.split(text)
    for index in range(0, len(parts), 2):
        parts[index] = _MULTIPLY_ASTERISK_RE.sub(r'\*', parts[index])
    return ''.join(parts)


def render_markdown_to_html(text: str) -> str:
    """Render Markdown text to HTML.

    Args:
        text: Markdown source text.

    Returns:
        Rendered HTML string. Empty string is returned when the input is blank
        or contains only whitespace.
    """
    if text is None:
        return ""

    stripped = text.strip()
    if not stripped:
        return ""

    escaped = _escape_math_asterisks(stripped)
    # Also treat plain newlines as <br> so line breaks in the editor are preserved.
    return markdown.markdown(escaped, extensions=["extra", "nl2br"])
