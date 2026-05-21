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
    manifests = [obj for obj in objects if obj.get("kind") == "manifest"]
    if not manifests:
        raise ValueError("No manifest frame was decoded.")

    manifest = manifests[0]
    _validate_version(manifest)
    meta = dict(manifest["meta"])
    file_id = manifest["file_id"]
    total = int(meta["total_chunks"])
    chunk_size = int(meta["chunk_size"])
    group_size = int(meta["group_size"])

    data: dict[int, bytes] = {}
    parity: dict[tuple[int, int], ParityShard] = {}
    duplicates = 0

    seen_keys: set[tuple[str, int, int]] = set()
    for obj in objects:
        if obj.get("file_id") != file_id:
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

    if len(data) == total:
        payload = b"".join(data[i] for i in range(total))
        recovered = False
    else:
        parity_by_group: dict[int, list[ParityShard]] = {}
        for shard in parity.values():
            parity_by_group.setdefault(shard.group, []).append(shard)
        chunks = recover_chunks(
            data,
            parity_by_group,
            total=total,
            chunk_size=chunk_size,
            group_size=group_size,
        )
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
        duplicate_frames=duplicates,
        data_shards=len(data),
        parity_shards=len(parity),
        recovered_with_parity=recovered,
    )
    return DecodeResult(payload=payload, meta=meta, stats=stats)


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
