import pytest

from app.infrastructure.chunking import chunk_text


@pytest.mark.parametrize("text", ["", " ", "\n\t"])
def test_empty_text_has_no_chunks(text):
    assert chunk_text(text) == []


def test_short_text_is_trimmed_without_empty_chunks():
    assert chunk_text("  一段短文本。\n") == ["一段短文本。"]


def test_size_overlap_and_full_character_coverage():
    text = "abcdefghijklmnopqrstuvwxyz0123456789"
    chunks = chunk_text(text, size=10, overlap=3)
    assert all(0 < len(chunk) <= 10 for chunk in chunks)
    assert all(left[-3:] == right[:3] for left, right in zip(chunks, chunks[1:], strict=False))
    assert chunks[0] + "".join(chunk[3:] for chunk in chunks[1:]) == text


@pytest.mark.parametrize("boundary", ["。", "，", "\n", ".", "!", "?"])
def test_prefers_sentence_and_chinese_boundaries(boundary):
    text = "甲乙丙丁戊己" + boundary + "庚辛壬癸子丑寅卯辰巳午未申酉戌亥"
    chunks = chunk_text(text, size=10, overlap=2)
    assert chunks[0] == ("甲乙丙丁戊己" + boundary).strip()
    assert all(0 < len(chunk) <= 10 and chunk == chunk.strip() for chunk in chunks)


def test_adjacent_duplicate_chunks_are_removed():
    assert chunk_text("a" * 25, size=10, overlap=5) == ["a" * 10]


def test_large_overlap_still_advances_and_preserves_last_character():
    chunks = chunk_text("甲，乙，丙，丁，戊，己，庚。", size=5, overlap=4)
    assert chunks[-1].endswith("庚。")
    assert all(0 < len(chunk) <= 5 for chunk in chunks)


@pytest.mark.parametrize("size,overlap", [(0, 0), (-1, 0), (10, -1), (10, 10), (10, 11)])
def test_invalid_chunk_parameters_raise(size, overlap):
    with pytest.raises(ValueError):
        chunk_text("text", size=size, overlap=overlap)
