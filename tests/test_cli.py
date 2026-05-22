from pathlib import Path

from typer.testing import CliRunner

from image_to_qrcode.cli import _select_profile, app
from image_to_qrcode.profiles import get_profile


def test_mp4_safe_profile_defaults():
    profile = get_profile("mp4-safe")

    assert profile.frame_size == 1080
    assert profile.fps == 1.0
    assert profile.chunk_size == 128
    assert profile.repeat == 6
    assert profile.parity_percent == 100
    assert profile.group_size == 16


def test_mp4_output_uses_mp4_safe_when_profile_is_implicit():
    assert _select_profile(None, "mp4") == "mp4-safe"
    assert _select_profile(None, "avi") == "local"
    assert _select_profile("local", "mp4") == "local"


def test_explicit_local_mp4_prints_warning(tmp_path: Path):
    source = tmp_path / "sample.txt"
    source.write_text("hello", encoding="utf-8")
    output = tmp_path / "sample.mp4"
    runner = CliRunner()

    result = runner.invoke(
        app,
        [
            "encode",
            str(source),
            "-o",
            str(output),
            "--video-format",
            "mp4",
            "--profile",
            "local",
            "--verify-output",
            "never",
            "--qr-check",
            "none",
            "--force",
        ],
    )

    assert result.exit_code == 0
    assert "Warning: MP4 is lossy" in result.output


def test_diagnose_command_runs_on_generated_video(tmp_path: Path):
    source = tmp_path / "sample.txt"
    source.write_text("hello", encoding="utf-8")
    output = tmp_path / "sample.avi"
    runner = CliRunner()

    encode_result = runner.invoke(
        app,
        [
            "encode",
            str(source),
            "-o",
            str(output),
            "--profile",
            "local",
            "--qr-check",
            "none",
            "--force",
        ],
    )
    assert encode_result.exit_code == 0

    diagnose_result = runner.invoke(app, ["diagnose", str(output)])

    assert diagnose_result.exit_code == 0
    assert "Manifest found: True" in diagnose_result.output
    assert "Unique shards:" in diagnose_result.output
