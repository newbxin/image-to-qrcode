from image_to_qrcode.erasure import make_parity_shards, recover_chunks


def test_recovers_missing_chunks_with_parity():
    chunks = [bytes([i]) * 8 for i in range(8)]
    parity = make_parity_shards(0, chunks, chunk_size=8, parity_count=3)
    data = {i: chunk for i, chunk in enumerate(chunks) if i not in {2, 5}}

    recovered = recover_chunks(data, {0: parity}, total=8, chunk_size=8, group_size=8)

    assert recovered == chunks


def test_reports_when_parity_is_insufficient():
    chunks = [bytes([i]) * 8 for i in range(4)]
    parity = make_parity_shards(0, chunks, chunk_size=8, parity_count=1)
    data = {0: chunks[0], 3: chunks[3]}

    try:
        recover_chunks(data, {0: parity}, total=4, chunk_size=8, group_size=4)
    except ValueError as exc:
        assert "Not enough parity shards" in str(exc)
    else:
        raise AssertionError("Expected recovery to fail")
