"""Bounded character chunks with sentence boundaries and character overlap."""

import re

_BOUNDARY = re.compile(r"[。！？；，、.!?;,\n]")


def chunk_text(text: str, size: int = 800, overlap: int = 100) -> list[str]:
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Require size > 0 and 0 <= overlap < size")
    text = text.strip()
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            # Keep enough new text to advance even with a large overlap.
            minimum = max(size // 2, overlap + 1)
            boundaries = list(_BOUNDARY.finditer(text, start + minimum - 1, end))
            if boundaries:
                end = boundaries[-1].end()
        chunk = text[start:end].strip()
        if chunk and (not chunks or chunk != chunks[-1]):
            chunks.append(chunk)
        if end == len(text):
            break
        start = end - overlap
    return chunks
