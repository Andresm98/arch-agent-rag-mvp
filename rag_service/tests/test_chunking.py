from astro_rag.domain.chunking import split_text


def test_split_text_respects_size_and_overlap():
    text = "\n\n".join(f"Párrafo {i} " + "x" * 900 for i in range(10))
    chunks = split_text(text, max_chars=3200, overlap_chars=400)
    assert len(chunks) > 1
    assert all(len(c) <= 3200 + 400 + 2 for c in chunks)
    assert chunks[1][:50] in chunks[0]  # solapamiento


def test_split_text_handles_giant_paragraph():
    chunks = split_text("y" * 10_000, max_chars=3000, overlap_chars=300)
    assert len(chunks) >= 4
