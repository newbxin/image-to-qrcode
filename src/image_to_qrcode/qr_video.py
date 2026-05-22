from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Literal

import cv2
import numpy as np
import qrcode
from PIL import Image
from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q

from .payloads import dumps_payload, loads_payload
from .profiles import Profile

VideoFormat = Literal["auto", "avi", "mp4"]
QrCheck = Literal["none", "first", "all"]
EncodeProgress = Callable[[int, int], None]
DecodeProgress = Callable[[int, int, int | None], None]


def render_qr_frame(payload: dict[str, Any], profile: Profile, *, qr_check: bool = True) -> np.ndarray:
    payload_text = dumps_payload(payload)
    detector = cv2.QRCodeDetector() if qr_check else None
    fallback: np.ndarray | None = None
    for error_correction in (ERROR_CORRECT_H, ERROR_CORRECT_Q, ERROR_CORRECT_M, ERROR_CORRECT_L):
        for border in (profile.qr_border, profile.qr_border + 2, profile.qr_border + 4):
            for box_size in _box_size_candidates(payload_text, profile, border, error_correction):
                try:
                    frame = _render_with_box_size(payload_text, profile, box_size, border, error_correction)
                except ValueError:
                    continue
                if fallback is None:
                    fallback = frame
                if detector is None:
                    return frame
                decoded, _points, _straight = detector.detectAndDecode(frame)
                if decoded == payload_text:
                    return frame
    if fallback is not None:
        raise ValueError(
            "Could not render a QR frame that OpenCV can decode for this payload. "
            "Retry with a smaller --chunk-size, for example --chunk-size 256 for social "
            "or --chunk-size 512 for local."
        )
    raise ValueError(
        "QR payload is too large for the configured frame size. Retry with a smaller --chunk-size."
    )


def write_video(
    output: Path,
    manifest: dict[str, Any],
    payloads: list[dict[str, Any]],
    profile: Profile,
    *,
    video_format: VideoFormat = "auto",
    qr_check: QrCheck = "first",
    force: bool = False,
    workdir: Path | None = None,
    progress: EncodeProgress | None = None,
) -> tuple[int, float]:
    output = resolve_video_output(output, video_format).resolve()
    if output.exists() and not force:
        raise FileExistsError(f"Output video exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_output = output.with_name(f".{output.stem}.tmp{output.suffix}")
    if temp_output.exists():
        temp_output.unlink()

    if workdir is not None:
        workdir.mkdir(parents=True, exist_ok=True)

    resolved_format = _format_for_output(temp_output, video_format)
    fourcc = _fourcc_for(resolved_format)
    writer = cv2.VideoWriter(
        str(temp_output),
        fourcc,
        profile.fps,
        (profile.frame_size, profile.frame_size),
    )
    if not writer.isOpened():
        raise RuntimeError(f"Could not open {resolved_format.upper()} video writer for {output}")

    total_frames = profile.manifest_repeat * 2 + len(payloads) * profile.repeat
    frame_count = 0
    if progress is not None:
        progress(frame_count, total_frames)
    try:
        frame_count = _write_repeated_payload(
            writer,
            manifest,
            profile.manifest_repeat,
            profile,
            qr_check=True,
            workdir=workdir,
            start=frame_count,
            total=total_frames,
            progress=progress,
        )
        for index, payload in enumerate(payloads):
            check_frame = qr_check == "all" or (qr_check == "first" and index == 0)
            frame_count = _write_repeated_payload(
                writer,
                payload,
                profile.repeat,
                profile,
                qr_check=check_frame,
                workdir=workdir,
                start=frame_count,
                total=total_frames,
                progress=progress,
            )
        frame_count = _write_repeated_payload(
            writer,
            manifest,
            profile.manifest_repeat,
            profile,
            qr_check=qr_check != "none",
            workdir=workdir,
            start=frame_count,
            total=total_frames,
            progress=progress,
        )
    finally:
        writer.release()

    if frame_count == 0 or not temp_output.exists() or temp_output.stat().st_size == 0:
        if temp_output.exists():
            temp_output.unlink()
        raise RuntimeError(f"Video writer produced an empty {resolved_format.upper()} file.")

    if output.exists():
        output.unlink()
    temp_output.replace(output)
    return frame_count, frame_count / profile.fps


def read_video_payloads(video: Path, *, progress: DecodeProgress | None = None) -> tuple[list[dict[str, Any]], int]:
    capture = cv2.VideoCapture(str(video.resolve()))
    if not capture.isOpened():
        raise RuntimeError(f"Could not open video: {video}")

    detector = cv2.QRCodeDetector()
    payloads: list[dict[str, Any]] = []
    scanned = 0
    total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) or None
    if progress is not None:
        progress(scanned, len(payloads), total_frames)
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            scanned += 1
            if progress is not None:
                progress(scanned, len(payloads), total_frames)
            text = _decode_frame(detector, frame)
            if not text:
                continue
            try:
                payloads.append(loads_payload(text))
            except (json.JSONDecodeError, ValueError):
                continue
    finally:
        capture.release()
    if progress is not None:
        progress(scanned, len(payloads), total_frames)
    return payloads, scanned


def _write_repeated_payload(
    writer: cv2.VideoWriter,
    payload: dict[str, Any],
    repeat: int,
    profile: Profile,
    *,
    qr_check: bool,
    workdir: Path | None,
    start: int,
    total: int,
    progress: EncodeProgress | None,
) -> int:
    frame = render_qr_frame(payload, profile, qr_check=qr_check)
    frame_count = start
    for _ in range(repeat):
        writer.write(frame)
        if workdir is not None:
            cv2.imwrite(str(workdir / f"frame_{frame_count:06d}.png"), frame)
        frame_count += 1
        if progress is not None:
            progress(frame_count, total)
    return frame_count


def _decode_frame(detector: cv2.QRCodeDetector, frame: np.ndarray) -> str:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    attempts = [
        frame,
        gray,
        cv2.equalizeHist(gray),
        cv2.GaussianBlur(gray, (3, 3), 0),
        _sharpen(gray),
        cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1],
        cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 3),
    ]
    height, width = gray.shape[:2]
    if max(height, width) < 1600:
        attempts.extend(
            [
                cv2.resize(gray, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC),
                cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC),
            ]
        )

    for candidate in attempts:
        text, _points, _straight = detector.detectAndDecode(candidate)
        if text:
            return text
    return ""


def _sharpen(gray: np.ndarray) -> np.ndarray:
    kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
    return cv2.filter2D(gray, -1, kernel)


def resolve_video_output(output: Path, video_format: VideoFormat) -> Path:
    if video_format == "auto":
        if output.suffix:
            return output
        return output.with_suffix(".avi")
    if video_format == "avi":
        return output if output.suffix.lower() == ".avi" else output.with_suffix(".avi")
    if video_format == "mp4":
        return output if output.suffix.lower() in {".mp4", ".m4v", ".mov"} else output.with_suffix(".mp4")
    raise ValueError("video_format must be one of: auto, avi, mp4")


def _format_for_output(output: Path, video_format: VideoFormat) -> Literal["avi", "mp4"]:
    if video_format in {"avi", "mp4"}:
        return video_format
    suffix = output.suffix.lower()
    if suffix in {".mp4", ".m4v", ".mov"}:
        return "mp4"
    return "avi"


def _fourcc_for(video_format: Literal["avi", "mp4"]) -> int:
    if video_format == "avi":
        return cv2.VideoWriter_fourcc(*"MJPG")
    return cv2.VideoWriter_fourcc(*"mp4v")


def _box_size_candidates(
    payload_text: str,
    profile: Profile,
    border: int,
    error_correction: int,
) -> list[int]:
    probe = qrcode.QRCode(
        version=None,
        error_correction=error_correction,
        box_size=1,
        border=border,
    )
    probe.add_data(payload_text)
    try:
        probe.make(fit=True)
    except ValueError:
        return []
    modules = probe.modules_count + border * 2
    # OpenCV is more reliable when the QR does not almost touch the frame edge,
    # and resizing a generated QR can break the module grid. Try integer module
    # sizes and keep only candidates that fit with a generous white margin.
    max_qr_size = int(profile.frame_size * 0.94)
    largest = min(profile.qr_box_size, max_qr_size // modules)
    if largest < 3:
        return []
    return list(range(largest, 2, -1))


def _render_with_box_size(
    payload_text: str,
    profile: Profile,
    box_size: int,
    border: int,
    error_correction: int,
) -> np.ndarray:
    qr = qrcode.QRCode(
        version=None,
        error_correction=error_correction,
        box_size=box_size,
        border=border,
    )
    qr.add_data(payload_text)
    qr.make(fit=True)
    qr_image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    if qr_image.width > profile.frame_size or qr_image.height > profile.frame_size:
        raise ValueError("QR payload is too large for the configured frame size.")

    frame = Image.new("RGB", (profile.frame_size, profile.frame_size), "white")
    offset = ((profile.frame_size - qr_image.width) // 2, (profile.frame_size - qr_image.height) // 2)
    frame.paste(qr_image, offset)
    return cv2.cvtColor(np.array(frame), cv2.COLOR_RGB2BGR)
