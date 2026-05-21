from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from .archive import read_input_payload, restore_payload, sha256_bytes
from .payloads import build_payloads, decode_payload_objects
from .profiles import get_profile
from .qr_video import read_video_payloads, write_video

app = typer.Typer(help="Transfer files through QR-code video frames.")


@app.command()
def encode(
    input_path: Path = typer.Argument(..., exists=True, readable=True, help="File or directory to encode."),
    output: Path = typer.Option(..., "--output", "-o", help="Output video path, preferably .avi for v1."),
    profile_name: str = typer.Option("social", "--profile", help="Profile: social or local."),
    chunk_size: Optional[int] = typer.Option(None, "--chunk-size", min=1),
    repeat: Optional[int] = typer.Option(None, "--repeat", min=1),
    parity_percent: Optional[int] = typer.Option(None, "--parity-percent", min=0, max=100),
    fps: Optional[float] = typer.Option(None, "--fps", min=0.1),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing output video."),
    workdir: Optional[Path] = typer.Option(None, "--workdir", help="Optional directory to keep rendered PNG frames."),
) -> None:
    """Encode a file or directory into a QR-code video."""
    profile = get_profile(
        profile_name,
        chunk_size=chunk_size,
        repeat=repeat,
        parity_percent=parity_percent,
        fps=fps,
    )
    payload, meta = read_input_payload(input_path)
    encoded = build_payloads(payload, meta, profile)

    data_frames = sum(1 for item in encoded.frames if item["kind"] == "data")
    parity_frames = sum(1 for item in encoded.frames if item["kind"] == "parity")
    estimated = profile.manifest_repeat * 2 + (data_frames + parity_frames) * profile.repeat
    typer.echo(
        f"Encoding {meta['original_name']} with profile={profile.name}: "
        f"{data_frames} data shards, {parity_frames} parity shards, {estimated} frames."
    )

    frames, seconds = write_video(
        output,
        encoded.manifest,
        encoded.frames,
        profile,
        force=force,
        workdir=workdir,
    )
    typer.echo(f"Wrote {output} ({frames} frames, about {seconds:.1f}s at {profile.fps:g} fps).")


@app.command()
def decode(
    video: Path = typer.Argument(..., exists=True, readable=True, help="QR-code video to decode."),
    output: Path = typer.Option(..., "--output", "-o", help="Restored file path or directory path."),
    force: bool = typer.Option(False, "--force", help="Overwrite existing file or non-empty directory."),
) -> None:
    """Decode a QR-code video back into the original payload."""
    result = _decode_video(video)
    restored = restore_payload(result.payload, result.meta, output, force=force)
    stats = result.stats
    typer.echo(
        f"Decoded {stats.decoded_frames}/{stats.scanned_frames} frames; "
        f"{stats.data_shards} data shards, {stats.parity_shards} parity shards, "
        f"{stats.duplicate_frames} duplicates."
    )
    if stats.recovered_with_parity:
        typer.echo("Recovered missing data with parity shards.")
    typer.echo(f"Restored to {restored}.")


@app.command()
def verify(
    input_path: Path = typer.Argument(..., exists=True, readable=True, help="Original file or directory."),
    video: Path = typer.Argument(..., exists=True, readable=True, help="QR-code video to verify."),
) -> None:
    """Decode a video and compare it with an original file or directory."""
    result = _decode_video(video)
    original_payload, original_meta = read_input_payload(input_path)
    original_hash = original_meta["original_sha256"]
    expected_hash = result.meta["original_sha256"]
    if original_hash != expected_hash:
        raise typer.BadParameter(
            f"Original input hash does not match video manifest: {original_hash} != {expected_hash}"
        )

    if sha256_bytes(original_payload) != result.meta["payload_sha256"]:
        raise typer.BadParameter("Original payload hash does not match video manifest.")
    if result.payload != original_payload:
        raise typer.BadParameter("Decoded payload bytes do not match the original input.")
    typer.echo("Verification passed.")


def _decode_video(video: Path):
    objects, scanned = read_video_payloads(video)
    if not objects:
        raise typer.BadParameter("No QR payloads could be decoded from this video.")
    return decode_payload_objects(objects, scanned_frames=scanned)


if __name__ == "__main__":
    app()
