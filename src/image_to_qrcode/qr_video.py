from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Any

import cv2
import numpy as np
import qrcode
from PIL import Image
from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q

from .payloads import dumps_payload, loads_payload
from .profiles import Profile


def render_qr_frame(payload: dict[str, Any], profile: Profile) -> np.ndarray:
    payload_text = dumps_payload(payload)
    detector = cv2.QRCodeDetector()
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
    force: bool = False,
    workdir: Path | None = None,
) -> tuple[int, float]:
    output = output.resolve()
    if output.exists() and not force:
        raise FileExistsError(f"Output video exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_output = output.with_name(f".{output.stem}.tmp{output.suffix}")
    if temp_output.exists():
        temp_output.unlink()

    if workdir is not None:
        workdir.mkdir(parents=True, exist_ok=True)

    fourcc = _fourcc_for(temp_output)
    writer = cv2.VideoWriter(
        str(temp_output),
        fourcc,
        profile.fps,
        (profile.frame_size, profile.frame_size),
    )
    if not writer.isOpened():
        raise RuntimeError(f"Could not open video writer for {output}")

    frame_count = 0
    try:
        ordered = [manifest] * profile.manifest_repeat
        ordered.extend(_repeat_payloads(payloads, profile.repeat))
        ordered.extend([manifest] * profile.manifest_repeat)
        for payload in ordered:
            frame = render_qr_frame(payload, profile)
            writer.write(frame)
            if workdir is not None:
                cv2.imwrite(str(workdir / f"frame_{frame_count:06d}.png"), frame)
            frame_count += 1
    finally:
        writer.release()

    if frame_count == 0 or not temp_output.exists() or temp_output.stat().st_size == 0:
        if temp_output.exists():
            temp_output.unlink()
        raise RuntimeError("Video writer produced an empty AVI file.")

    if output.exists():
        output.unlink()
    temp_output.replace(output)
    return frame_count, frame_count / profile.fps


def read_video_payloads(video: Path) -> tuple[list[dict[str, Any]], int]:
    capture = cv2.VideoCapture(str(video.resolve()))
    if not capture.isOpened():
        raise RuntimeError(f"Could not open video: {video}")

    detector = cv2.QRCodeDetector()
    payloads: list[dict[str, Any]] = []
    scanned = 0
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            scanned += 1
            text = _decode_frame(detector, frame)
            if not text:
                continue
            try:
                payloads.append(loads_payload(text))
            except (json.JSONDecodeError, ValueError):
                continue
    finally:
        capture.release()
    return payloads, scanned


def _repeat_payloads(payloads: Iterable[dict[str, Any]], repeat: int) -> list[dict[str, Any]]:
    repeated: list[dict[str, Any]] = []
    for payload in payloads:
        repeated.extend([payload] * repeat)
    return repeated


def _decode_frame(detector: cv2.QRCodeDetector, frame: np.ndarray) -> str:
    text, _points, _straight = detector.detectAndDecode(frame)
    if text:
        return text
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    text, _points, _straight = detector.detectAndDecode(gray)
    return text


def _fourcc_for(output: Path) -> int:
    suffix = output.suffix.lower()
    if suffix == ".avi":
        return cv2.VideoWriter_fourcc(*"MJPG")
    if suffix in {".mp4", ".m4v", ".mov"}:
        return cv2.VideoWriter_fourcc(*"mp4v")
    return cv2.VideoWriter_fourcc(*"MJPG")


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
