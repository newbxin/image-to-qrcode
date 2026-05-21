from image_to_qrcode.payloads import build_payloads, decode_payload_objects, dumps_payload, loads_payload
from image_to_qrcode.profiles import get_profile


def test_payload_roundtrip_with_duplicates():
    profile = get_profile("social", chunk_size=16, repeat=2, parity_percent=50)
    data = b"abcdefghijklmnopqrstuvwxyz0123456789"
    meta = {
        "original_name": "data.bin",
        "is_dir": False,
        "archive": "none",
        "original_sha256": "unused",
        "payload_sha256": __import__("hashlib").sha256(data).hexdigest(),
        "payload_size": len(data),
    }
    encoded = build_payloads(data, meta, profile)
    objects = [encoded.manifest, encoded.manifest, *encoded.frames, *encoded.frames[:2]]

    result = decode_payload_objects(objects, scanned_frames=len(objects))

    assert result.payload == data
    assert result.stats.duplicate_frames >= 2


def test_payload_recovers_deleted_data_shard():
    profile = get_profile("social", chunk_size=8, repeat=1, parity_percent=50)
    data = b"0123456789abcdef0123456789abcdef"
    meta = {
        "original_name": "data.bin",
        "is_dir": False,
        "archive": "none",
        "original_sha256": "unused",
        "payload_sha256": __import__("hashlib").sha256(data).hexdigest(),
        "payload_size": len(data),
    }
    encoded = build_payloads(data, meta, profile)
    frames = [frame for frame in encoded.frames if not (frame["kind"] == "data" and frame["index"] == 1)]

    result = decode_payload_objects([encoded.manifest, *frames], scanned_frames=len(frames) + 1)

    assert result.payload == data
    assert result.stats.recovered_with_parity is True


def test_wire_payload_uses_compact_keys_and_loads_expanded_object():
    payload = {
        "v": 1,
        "kind": "data",
        "file_id": "abc",
        "index": 3,
        "total": 9,
        "data": "AA==",
    }

    text = dumps_payload(payload)
    loaded = loads_payload(text)

    assert '"kind"' not in text
    assert '"file_id"' not in text
    assert loaded == payload
