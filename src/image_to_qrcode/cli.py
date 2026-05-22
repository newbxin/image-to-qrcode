from __future__ import annotations

import time
from pathlib import Path
from typing import Literal, Optional

import typer

from .archive import read_input_payload, restore_payload, sha256_bytes
from .payloads import analyze_payload_objects, build_payloads, decode_payload_objects
from .profiles import get_profile
from .qr_video import QrCheck, VideoFormat, read_video_payloads, resolve_video_output, write_video

app = typer.Typer(help="Transfer files through QR-code video frames.")
VerifyOutput = Literal["auto", "always", "never"]


@app.command()
def encode(
    input_path: Path = typer.Argument(..., exists=True, readable=True, help="File or directory to encode."),
    output: Path = typer.Option(..., "--output", "-o", help="Output video path, preferably .avi for v1."),
    profile_name: Optional[str] = typer.Option(
        None,
        "--profile",
        help="Profile: local, social, or mp4-safe. Defaults to local, or mp4-safe for MP4 output.",
    ),
    chunk_size: Optional[int] = typer.Option(None, "--chunk-size", min=1),
    repeat: Optional[int] = typer.Option(None, "--repeat", min=1),
    parity_percent: Optional[int] = typer.Option(None, "--parity-percent", min=0, max=100),
    fps: Optional[float] = typer.Option(None, "--fps", min=0.1),
    video_format: VideoFormat = typer.Option(
        "auto",
        "--video-format",
        help="Output video format: auto, avi, or mp4.",
    ),
    qr_check: QrCheck = typer.Option(
        "first",
        "--qr-check",
        help="QR render self-check mode: none, first, or all.",
    ),
    verify_output: VerifyOutput = typer.Option(
        "auto",
        "--verify-output",
        help="Verify generated video in memory: auto, always, or never.",
    ),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing output video."),
    workdir: Optional[Path] = typer.Option(None, "--workdir", help="Optional directory to keep rendered PNG frames."),
) -> None:
    """Encode a file or directory into a QR-code video."""
    resolved_output = resolve_video_output(output, video_format)
    resolved_format = _resolved_video_format(resolved_output, video_format)
    effective_profile_name = _select_profile(profile_name, resolved_format)
    if resolved_format == "mp4" and profile_name in {"local", "social"}:
        typer.echo(
            "Warning: MP4 is lossy. For reliable MP4 decode, prefer --profile mp4-safe "
            "or use AVI for local transfer."
        )
    profile = get_profile(
        effective_profile_name,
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
    if resolved_output != output:
        typer.echo(f"Using output path {resolved_output} for video_format={video_format}.")
    typer.echo(f"Starting encode -> {resolved_output}")
    encode_progress = _EncodeProgressPrinter("Encode")

    frames, seconds = write_video(
        resolved_output,
        encoded.manifest,
        encoded.frames,
        profile,
        video_format=video_format,
        qr_check=qr_check,
        force=force,
        workdir=workdir,
        progress=encode_progress,
    )
    encode_progress.finish(frames, frames)
    typer.echo(f"Encode complete: wrote {resolved_output} ({frames} frames, about {seconds:.1f}s at {profile.fps:g} fps).")
    if _should_verify_output(verify_output, resolved_format):
        typer.echo("Verifying generated video...")
        try:
            verified = _decode_video(resolved_output)
        except Exception as exc:
            raise typer.BadParameter(_verification_failure_message(exc)) from exc
        if sha256_bytes(verified.payload) != meta["payload_sha256"]:
            raise typer.BadParameter(_verification_failure_message("Decoded payload hash does not match source."))
        typer.echo("Output verification passed.")


@app.command()
def decode(
    video: Path = typer.Argument(..., exists=True, readable=True, help="QR-code video to decode."),
    output: Path = typer.Option(..., "--output", "-o", help="Restored file path or directory path."),
    force: bool = typer.Option(False, "--force", help="Overwrite existing file or non-empty directory."),
) -> None:
    """Decode a QR-code video back into the original payload."""
    typer.echo(f"Starting decode <- {video}")
    decode_progress = _DecodeProgressPrinter("Decode")
    result = _decode_video(video, progress=decode_progress)
    decode_progress.finish(result.stats.scanned_frames, result.stats.decoded_frames, None)
    typer.echo("Restoring payload...")
    restored = restore_payload(result.payload, result.meta, output, force=force)
    stats = result.stats
    typer.echo(
        f"Decoded {stats.decoded_frames}/{stats.scanned_frames} frames; "
        f"{stats.data_shards} data shards, {stats.parity_shards} parity shards, "
        f"{stats.duplicate_frames} duplicates."
    )
    if stats.recovered_with_parity:
        typer.echo("Recovered missing data with parity shards.")
    typer.echo(f"Decode complete: restored to {restored}.")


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


@app.command()
def diagnose(
    video: Path = typer.Argument(..., exists=True, readable=True, help="QR-code video to inspect."),
) -> None:
    """Inspect QR shard coverage in a video without restoring the payload."""
    typer.echo(f"Starting diagnose <- {video}")
    decode_progress = _DecodeProgressPrinter("Diagnose")
    objects, scanned = read_video_payloads(video, progress=decode_progress)
    decode_progress.finish(scanned, len(objects), None)
    analysis = analyze_payload_objects(objects)

    typer.echo(f"Scanned frames: {scanned}")
    typer.echo(f"Decoded QR payloads: {len(objects)}")
    typer.echo(f"Manifest found: {analysis.manifest_found}")
    if not analysis.manifest_found or analysis.meta is None:
        typer.echo("No manifest was decoded, so shard coverage cannot be analyzed.")
        return

    typer.echo(
        "Manifest: "
        f"profile={analysis.meta.get('profile')}, "
        f"chunk_size={analysis.chunk_size}, "
        f"group_size={analysis.group_size}, "
        f"total_chunks={analysis.total_chunks}, "
        f"repeat={analysis.meta.get('repeat')}, "
        f"parity_percent={analysis.meta.get('parity_percent')}"
    )
    typer.echo(
        f"Unique shards: data={len(analysis.data)}, parity={len(analysis.parity)}, "
        f"duplicates={analysis.duplicate_frames}, foreign={analysis.foreign_frames}"
    )
    if not analysis.problem_groups:
        typer.echo("All data shards were decoded. The video is theoretically recoverable.")
        return

    worst = max(analysis.problem_groups, key=lambda item: item.missing_count - item.parity_found)
    typer.echo(
        f"Worst group: {worst.group} has {worst.data_found}/{worst.group_total} data shards, "
        f"{worst.parity_found} usable parity shards, missing_count={worst.missing_count}, "
        f"recoverable={worst.recoverable}"
    )
    typer.echo(f"Theoretically recoverable: {analysis.recoverable}")
    typer.echo("Problem groups:")
    for status in analysis.problem_groups[:20]:
        typer.echo(
            f"- group {status.group}: data_found={status.data_found}/{status.group_total}, "
            f"parity_found={status.parity_found}, missing_count={status.missing_count}, "
            f"needed_parity={status.needed_parity}, recoverable={status.recoverable}"
        )
    if len(analysis.problem_groups) > 20:
        typer.echo(f"- ... {len(analysis.problem_groups) - 20} more problem groups")


def _decode_video(video: Path, *, progress=None):
    objects, scanned = read_video_payloads(video, progress=progress)
    if not objects:
        raise typer.BadParameter("No QR payloads could be decoded from this video.")
    return decode_payload_objects(objects, scanned_frames=scanned)


def _resolved_video_format(output: Path, video_format: VideoFormat) -> Literal["avi", "mp4"]:
    if video_format in {"avi", "mp4"}:
        return video_format
    return "mp4" if output.suffix.lower() in {".mp4", ".m4v", ".mov"} else "avi"


def _select_profile(profile_name: str | None, resolved_format: Literal["avi", "mp4"]) -> str:
    if profile_name is not None:
        return profile_name
    return "mp4-safe" if resolved_format == "mp4" else "local"


def _should_verify_output(verify_output: VerifyOutput, resolved_format: Literal["avi", "mp4"]) -> bool:
    if verify_output == "always":
        return True
    if verify_output == "never":
        return False
    return resolved_format == "mp4"


def _verification_failure_message(error: object) -> str:
    return (
        "Generated video verification failed. The video may not be recoverable.\n"
        f"Reason: {error}\n"
        "Try one of: --profile mp4-safe, smaller --chunk-size, larger --repeat, "
        "larger --parity-percent, or output .avi for local transfer."
    )


class _EncodeProgressPrinter:
    def __init__(self, label: str, *, min_interval: float = 2.0) -> None:
        self.label = label
        self.min_interval = min_interval
        self._last_print = 0.0
        self._last_done = -1

    def __call__(self, done: int, total: int) -> None:
        now = time.monotonic()
        if done == self._last_done:
            return
        if done not in {0, total} and now - self._last_print < self.min_interval:
            return
        self._last_print = now
        self._last_done = done
        percent = (done / total * 100) if total else 0.0
        typer.echo(f"{self.label} progress: {done}/{total} frames ({percent:.1f}%).")

    def finish(self, done: int, total: int) -> None:
        self(done, total)


class _DecodeProgressPrinter:
    def __init__(self, label: str, *, min_interval: float = 2.0) -> None:
        self.label = label
        self.min_interval = min_interval
        self._last_print = 0.0
        self._last_scanned = -1
        self._last_total: int | None = None

    def __call__(self, scanned: int, decoded: int, total: int | None) -> None:
        now = time.monotonic()
        if total is not None:
            self._last_total = total
        done = total is not None and scanned >= total
        if scanned == self._last_scanned:
            return
        if not done and scanned != 0 and now - self._last_print < self.min_interval:
            return
        self._last_print = now
        self._last_scanned = scanned
        if total:
            percent = scanned / total * 100
            typer.echo(
                f"{self.label} progress: scanned {scanned}/{total} frames ({percent:.1f}%), "
                f"decoded {decoded} QR payloads."
            )
        else:
            typer.echo(f"{self.label} progress: scanned {scanned} frames, decoded {decoded} QR payloads.")

    def finish(self, scanned: int, decoded: int, total: int | None) -> None:
        self(scanned, decoded, total if total is not None else self._last_total)


if __name__ == "__main__":
    app()
