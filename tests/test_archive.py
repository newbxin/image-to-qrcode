from pathlib import Path

from image_to_qrcode.archive import read_input_payload, restore_payload


def test_file_archive_roundtrip(tmp_path: Path):
    source = tmp_path / "hello.txt"
    source.write_text("hello", encoding="utf-8")

    payload, meta = read_input_payload(source)
    restored = restore_payload(payload, meta, tmp_path / "out.txt")

    assert restored.read_text(encoding="utf-8") == "hello"


def test_directory_archive_roundtrip(tmp_path: Path):
    source = tmp_path / "src"
    (source / "nested").mkdir(parents=True)
    (source / "nested" / "hello.txt").write_text("hello", encoding="utf-8")

    payload, meta = read_input_payload(source)
    restored = restore_payload(payload, meta, tmp_path / "out")

    assert (restored / "nested" / "hello.txt").read_text(encoding="utf-8") == "hello"
