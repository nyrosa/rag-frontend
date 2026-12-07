from app.rag import cosine_similarity, split_into_chunks


def test_chunks_overlap_by_requested_word_count() -> None:
    chunks = split_into_chunks("one two three four five six", size=4, overlap=1)

    assert chunks == ["one two three four", "four five six"]


def test_cosine_similarity_orders_aligned_vectors() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0


def test_cosine_similarity_rejects_dimension_mismatch() -> None:
    try:
        cosine_similarity([1.0], [1.0, 0.0])
    except ValueError as error:
        assert "dimensions" in str(error)
    else:
        raise AssertionError("Expected a dimension mismatch to raise ValueError")
