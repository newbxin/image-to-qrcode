from __future__ import annotations

import base64
import json
import math
import uuid
from dataclasses import dataclass
from typing import Any

from .archive import sha256_bytes
from .erasure import ParityShard, recover_chunks, make_parity_shards
from .profiles import Profile

PROTOCOL_VERSION = 1

KEY_TO_WIRE = {
    "archive": "a",
    "chunk_size": "cs",
    "coeffs": "c",
    "data": "d",
    "file_id": "f",
    "fps": "fps",
    "group": "g",
    "group_size": "gs",
    "group_total": "gt",
    "index": "i",
    "is_dir": "id",
    "kind": "k",
    "manifest_repeat": "mr",
    "meta": "m",
    "original_name": "on",
    "original_sha256": "oh",
    "parity_index": "pi",
    "parity_percent": "pp",
    "payload_sha256": "ph",
    "payload_size": "ps",
    "pos": "po",
    "profile": "pr",
    "protocol": "p",
    "repeat": "r",
    "total": "t",
    "total_chunks": "tc",
    "v": "v",
}
WIRE_TO_KEY = {value: key for key, value in KEY_TO_WIRE.items()}
KIND_TO_WIRE = {"manifest": "m", "data": "d", "parity": "p"}
WIRE_TO_KIND = {value: key for key, value in KIND_TO_WIRE.items()}


@dataclass(frozen=True)
class EncodedPayloads:
    manifest: dict[str, Any]
    frames: list[dict[str, Any]]


@dataclass(frozen=True)
class DecodeStats:
    scanned_frames: int
    decoded_frames: int
    duplicate_frames: int
    data_shards: int
    parity_shards: int
    recovered_with_parity: bool


@dataclass(frozen=True)
class DecodeResult:
    payload: bytes
    meta: dict[str, Any]
    stats: DecodeStats


@dataclass(frozen=True)
class GroupDecodeStatus:
    group: int
    group_total: int
    data_found: int
    parity_found: int
    missing_indexes: list[int]

    @property
    def missing_count(self) -> int:
        return len(self.missing_indexes)

    @property
    def needed_parity(self) -> int:
        return self.missing_count

    @property
    def recoverable(self) -> bool:
        return self.missing_count <= self.parity_found


@dataclass(frozen=True)
class PayloadAnalysis:
    manifest: dict[str, Any] | None
    meta: dict[str, Any] | None
    file_id: str | None
    total_chunks: int
    chunk_size: int
    group_size: int
    data: dict[int, bytes]
    parity: dict[tuple[int, int], ParityShard]
    duplicate_frames: int
    foreign_frames: int
    group_statuses: list[GroupDecodeStatus]

    @property
    def manifest_found(self) -> bool:
        return self.manifest is not None

    @property
    def recoverable(self) -> bool:
        return self.manifest_found and all(status.recoverable for status in self.group_statuses)

    @property
    def problem_groups(self) -> list[GroupDecodeStatus]:
        return [status for status in self.group_statuses if status.missing_count]


def build_payloads(data: bytes, input_meta: dict[str, Any], profile: Profile) -> EncodedPayloads:
    chunks = split_chunks(data, profile.chunk_size)
    file_id = uuid.uuid4().hex
    total = len(chunks)
    manifest_meta = {
        **input_meta,
        "protocol": PROTOCOL_VERSION,
        "file_id": file_id,
        "profile": profile.name,
        "chunk_size": profile.chunk_size,
        "total_chunks": total,
        "group_size": profile.group_size,
        "parity_percent": profile.parity_percent,
        "repeat": profile.repeat,
        "manifest_repeat": profile.manifest_repeat,
        "fps": profile.fps,
    }
    manifest = {
        "v": PROTOCOL_VERSION,
        "kind": "manifest",
        "file_id": file_id,
        "meta": manifest_meta,
    }

    frames: list[dict[str, Any]] = []
    for index, chunk in enumerate(chunks):
        group = index // profile.group_size
        group_start = group * profile.group_size
        group_total = min(profile.group_size, total - group_start)
        frames.append(
            {
                "v": PROTOCOL_VERSION,
                "kind": "data",
                "file_id": file_id,
                "index": index,
                "total": total,
                "group": group,
                "pos": index - group_start,
                "group_total": group_total,
                "data": b64e(chunk),
            }
        )

    frames.extend(_parity_payloads(file_id, total, chunks, profile))
    return EncodedPayloads(manifest=manifest, frames=frames)


def decode_payload_objects(objects: list[dict[str, Any]], *, scanned_frames: int) -> DecodeResult:
    analysis = analyze_payload_objects(objects)
    if analysis.manifest is None or analysis.meta is None or analysis.file_id is None:
        raise ValueError("No manifest frame was decoded.")

    meta = analysis.meta
    total = analysis.total_chunks
    chunk_size = analysis.chunk_size
    group_size = analysis.group_size
    data = analysis.data
    parity = analysis.parity

    if len(data) == total:
        payload = b"".join(data[i] for i in range(total))
        recovered = False
    else:
        unrecoverable = [status for status in analysis.problem_groups if not status.recoverable]
        if unrecoverable:
            raise ValueError(format_unrecoverable_groups(unrecoverable))
        parity_by_group: dict[int, list[ParityShard]] = {}
        for shard in parity.values():
            parity_by_group.setdefault(shard.group, []).append(shard)
        try:
            chunks = recover_chunks(
                data,
                parity_by_group,
                total=total,
                chunk_size=chunk_size,
                group_size=group_size,
            )
        except ValueError as exc:
            raise ValueError(f"{exc}\n{format_group_summary(analysis.problem_groups)}") from exc
        payload = b"".join(chunks)
        recovered = True

    payload = payload[: int(meta["payload_size"])]
    digest = sha256_bytes(payload)
    if digest != meta["payload_sha256"]:
        raise ValueError(
            f"Payload SHA-256 mismatch after decode: expected {meta['payload_sha256']}, got {digest}"
        )

    stats = DecodeStats(
        scanned_frames=scanned_frames,
        decoded_frames=len(objects),
        duplicate_frames=analysis.duplicate_frames,
        data_shards=len(data),
        parity_shards=len(parity),
        recovered_with_parity=recovered,
    )
    return DecodeResult(payload=payload, meta=meta, stats=stats)


def analyze_payload_objects(objects: list[dict[str, Any]]) -> PayloadAnalysis:
    manifests = [obj for obj in objects if obj.get("kind") == "manifest"]
    if not manifests:
        return PayloadAnalysis(
            manifest=None,
            meta=None,
            file_id=None,
            total_chunks=0,
            chunk_size=0,
            group_size=0,
            data={},
            parity={},
            duplicate_frames=0,
            foreign_frames=0,
            group_statuses=[],
        )

    manifest = manifests[0]
    _validate_version(manifest)
    meta = dict(manifest["meta"])
    file_id = str(manifest["file_id"])
    total = int(meta["total_chunks"])
    chunk_size = int(meta["chunk_size"])
    group_size = int(meta["group_size"])

    data: dict[int, bytes] = {}
    parity: dict[tuple[int, int], ParityShard] = {}
    duplicates = 0
    foreign = 0
    seen_keys: set[tuple[str, int, int]] = set()

    for obj in objects:
        if obj.get("file_id") != file_id:
            foreign += 1
            continue
        _validate_version(obj)
        kind = obj.get("kind")
        if kind == "data":
            index = int(obj["index"])
            key = ("data", index, 0)
            if key in seen_keys:
                duplicates += 1
                continue
            seen_keys.add(key)
            data[index] = b64d(obj["data"])
        elif kind == "parity":
            group = int(obj["group"])
            parity_index = int(obj["parity_index"])
            key = ("parity", group, parity_index)
            if key in seen_keys:
                duplicates += 1
                continue
            seen_keys.add(key)
            parity[(group, parity_index)] = ParityShard(
                group=group,
                parity_index=parity_index,
                group_total=int(obj["group_total"]),
                coeffs=b64d(obj["coeffs"]),
                data=b64d(obj["data"]),
            )

    statuses = build_group_statuses(data, parity, total=total, group_size=group_size)
    return PayloadAnalysis(
        manifest=manifest,
        meta=meta,
        file_id=file_id,
        total_chunks=total,
        chunk_size=chunk_size,
        group_size=group_size,
        data=data,
        parity=parity,
        duplicate_frames=duplicates,
        foreign_frames=foreign,
        group_statuses=statuses,
    )


def build_group_statuses(
    data: dict[int, bytes],
    parity: dict[tuple[int, int], ParityShard],
    *,
    total: int,
    group_size: int,
) -> list[GroupDecodeStatus]:
    statuses: list[GroupDecodeStatus] = []
    group_count = math.ceil(total / group_size) if total else 0
    for group in range(group_count):
        start = group * group_size
        group_total = min(group_size, total - start)
        missing = [index for index in range(start, start + group_total) if index not in data]
        parity_found = sum(
            1 for shard in parity.values() if shard.group == group and shard.group_total == group_total
        )
        statuses.append(
            GroupDecodeStatus(
                group=group,
                group_total=group_total,
                data_found=group_total - len(missing),
                parity_found=parity_found,
                missing_indexes=missing,
            )
        )
    return statuses


def format_unrecoverable_groups(groups: list[GroupDecodeStatus]) -> str:
    first = groups[0]
    return (
        f"group {first.group} only has {first.data_found}/{first.group_total} data shards "
        f"and {first.parity_found} usable parity shards; needs {first.needed_parity} parity shards "
        f"to recover. Missing data indexes: {first.missing_indexes}\n"
        f"{format_group_summary(groups)}"
    )


def format_group_summary(groups: list[GroupDecodeStatus]) -> str:
    lines = ["Shard recovery summary:"]
    for status in groups[:10]:
        lines.append(
            f"- group {status.group}: data_found={status.data_found}/{status.group_total}, "
            f"parity_found={status.parity_found}, missing_count={status.missing_count}, "
            f"needed_parity={status.needed_parity}, recoverable={status.recoverable}"
        )
    if len(groups) > 10:
        lines.append(f"- ... {len(groups) - 10} more problem groups")
    return "\n".join(lines)


def dumps_payload(obj: dict[str, Any]) -> str:
    return json.dumps(_compact_payload(obj), ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def loads_payload(text: str) -> dict[str, Any]:
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise ValueError("QR payload is not a JSON object.")
    return _expand_payload(obj)


def split_chunks(data: bytes, chunk_size: int) -> list[bytes]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")
    if not data:
        return [b""]
    return [data[i : i + chunk_size] for i in range(0, len(data), chunk_size)]


def b64e(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def b64d(data: str) -> bytes:
    return base64.b64decode(data.encode("ascii"), validate=True)


def _parity_payloads(file_id: str, total: int, chunks: list[bytes], profile: Profile) -> list[dict[str, Any]]:
    if profile.parity_percent <= 0:
        return []
    payloads: list[dict[str, Any]] = []
    group_count = math.ceil(total / profile.group_size)
    for group in range(group_count):
        start = group * profile.group_size
        group_chunks = chunks[start : start + profile.group_size]
        parity_count = max(1, math.ceil(len(group_chunks) * profile.parity_percent / 100))
        for shard in make_parity_shards(
            group,
            group_chunks,
            chunk_size=profile.chunk_size,
            parity_count=parity_count,
        ):
            payloads.append(
                {
                    "v": PROTOCOL_VERSION,
                    "kind": "parity",
                    "file_id": file_id,
                    "total": total,
                    "group": group,
                    "group_total": shard.group_total,
                    "parity_index": shard.parity_index,
                    "coeffs": b64e(shard.coeffs),
                    "data": b64e(shard.data),
                }
            )
    return payloads


def _validate_version(obj: dict[str, Any]) -> None:
    if obj.get("v") != PROTOCOL_VERSION:
        raise ValueError(f"Unsupported QR protocol version: {obj.get('v')!r}")


def _compact_payload(value: Any) -> Any:
    if isinstance(value, dict):
        compact: dict[str, Any] = {}
        for key, item in value.items():
            wire_key = KEY_TO_WIRE.get(key, key)
            if key == "kind" and isinstance(item, str):
                compact[wire_key] = KIND_TO_WIRE.get(item, item)
            else:
                compact[wire_key] = _compact_payload(item)
        return compact
    if isinstance(value, list):
        return [_compact_payload(item) for item in value]
    return value


def _expand_payload(value: Any) -> Any:
    if isinstance(value, dict):
        expanded: dict[str, Any] = {}
        for key, item in value.items():
            full_key = WIRE_TO_KEY.get(key, key)
            if full_key == "kind" and isinstance(item, str):
                expanded[full_key] = WIRE_TO_KIND.get(item, item)
            else:
                expanded[full_key] = _expand_payload(item)
        return expanded
    if isinstance(value, list):
        return [_expand_payload(item) for item in value]
    return value
