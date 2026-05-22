from pathlib import Path

import cv2

from image_to_qrcode.archive import read_input_payload
from image_to_qrcode.payloads import build_payloads, decode_payload_objects
from image_to_qrcode.profiles import get_profile
from image_to_qrcode.qr_video import read_video_payloads, render_qr_frame, resolve_video_output, write_video


def test_rendered_frame_decodes_with_opencv(tmp_path: Path):
    source = tmp_path / "sample.txt"
    source.write_text("hello qr video", encoding="utf-8")
    profile = get_profile("local")
    payload, meta = read_input_payload(source)
    encoded = build_payloads(payload, meta, profile)

    frame = render_qr_frame(encoded.manifest, profile)
    decoded, _points, _straight = cv2.QRCodeDetector().detectAndDecode(frame)

    assert frame.shape == (profile.frame_size, profile.frame_size, 3)
    assert decoded


def test_video_roundtrip_local_profile(tmp_path: Path):
    source = tmp_path / "sample.txt"
    source.write_text("hello qr video", encoding="utf-8")
    output = tmp_path / "sample.avi"
    profile = get_profile("local")
    payload, meta = read_input_payload(source)
    encoded = build_payloads(payload, meta, profile)

    write_video(output, encoded.manifest, encoded.frames, profile)
    objects, scanned = read_video_payloads(output)
    result = decode_payload_objects(objects, scanned_frames=scanned)

    assert result.payload == payload
    assert result.stats.scanned_frames == 10


def test_video_roundtrip_without_qr_self_check(tmp_path: Path):
    source = tmp_path / "sample.txt"
    source.write_text("hello fast qr video", encoding="utf-8")
    output = tmp_path / "sample-fast.avi"
    profile = get_profile("local")
    payload, meta = read_input_payload(source)
    encoded = build_payloads(payload, meta, profile)

    write_video(output, encoded.manifest, encoded.frames, profile, qr_check="none")
    objects, scanned = read_video_payloads(output)
    result = decode_payload_objects(objects, scanned_frames=scanned)

    assert result.payload == payload


def test_resolve_video_output_from_format():
    assert resolve_video_output(Path("out"), "auto") == Path("out.avi")
    assert resolve_video_output(Path("out.raw"), "avi") == Path("out.avi")
    assert resolve_video_output(Path("out.avi"), "mp4") == Path("out.mp4")
    assert resolve_video_output(Path("out.mov"), "mp4") == Path("out.mov")
