from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Profile:
    name: str
    frame_size: int
    fps: float
    chunk_size: int
    repeat: int
    manifest_repeat: int
    parity_percent: int
    group_size: int
    qr_border: int
    qr_box_size: int


PROFILES: dict[str, Profile] = {
    "social": Profile(
        name="social",
        frame_size=1080,
        fps=1.0,
        chunk_size=256,
        repeat=4,
        manifest_repeat=12,
        parity_percent=20,
        group_size=32,
        qr_border=6,
        qr_box_size=8,
    ),
    "local": Profile(
        name="local",
        frame_size=1024,
        fps=2.0,
        chunk_size=512,
        repeat=2,
        manifest_repeat=4,
        parity_percent=0,
        group_size=32,
        qr_border=4,
        qr_box_size=8,
    ),
    "mp4-safe": Profile(
        name="mp4-safe",
        frame_size=1080,
        fps=1.0,
        chunk_size=128,
        repeat=6,
        manifest_repeat=12,
        parity_percent=100,
        group_size=16,
        qr_border=6,
        qr_box_size=8,
    ),
}


def get_profile(
    name: str,
    *,
    chunk_size: int | None = None,
    repeat: int | None = None,
    parity_percent: int | None = None,
    fps: float | None = None,
) -> Profile:
    try:
        profile = PROFILES[name]
    except KeyError as exc:
        choices = ", ".join(sorted(PROFILES))
        raise ValueError(f"Unknown profile {name!r}. Expected one of: {choices}") from exc

    updates: dict[str, object] = {}
    if chunk_size is not None:
        updates["chunk_size"] = chunk_size
    if repeat is not None:
        updates["repeat"] = repeat
    if parity_percent is not None:
        updates["parity_percent"] = parity_percent
    if fps is not None:
        updates["fps"] = fps
    return replace(profile, **updates)
