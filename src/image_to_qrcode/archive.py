from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_input_payload(path: Path) -> tuple[bytes, dict[str, object]]:
    path = path.resolve()
    if not path.exists():
        raise FileNotFoundError(path)

    if path.is_dir():
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for child in sorted(p for p in path.rglob("*") if p.is_file()):
                zf.write(child, child.relative_to(path).as_posix())
        payload = buffer.getvalue()
        original_hash = sha256_directory(path)
        meta = {
            "original_name": path.name,
            "is_dir": True,
            "archive": "zip",
            "original_sha256": original_hash,
            "payload_sha256": sha256_bytes(payload),
            "payload_size": len(payload),
        }
        return payload, meta

    payload = path.read_bytes()
    digest = sha256_bytes(payload)
    meta = {
        "original_name": path.name,
        "is_dir": False,
        "archive": "none",
        "original_sha256": digest,
        "payload_sha256": digest,
        "payload_size": len(payload),
    }
    return payload, meta


def restore_payload(payload: bytes, meta: dict[str, object], output: Path, *, force: bool = False) -> Path:
    output = output.resolve()
    if sha256_bytes(payload) != meta["payload_sha256"]:
        raise ValueError("Payload SHA-256 mismatch; decoded data is corrupt.")

    is_dir = bool(meta["is_dir"])
    if is_dir:
        target = output
        if target.exists() and any(target.iterdir()) and not force:
            raise FileExistsError(f"Output directory is not empty: {target}")
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            _safe_extract_zip(zf, target)
        if sha256_directory(target) != meta["original_sha256"]:
            raise ValueError("Restored directory SHA-256 mismatch.")
        return target

    target = output
    if target.exists() and not force:
        raise FileExistsError(f"Output file exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    if sha256_bytes(target.read_bytes()) != meta["original_sha256"]:
        raise ValueError("Restored file SHA-256 mismatch.")
    return target


def sha256_directory(path: Path) -> str:
    digest = hashlib.sha256()
    for child in sorted(p for p in path.rglob("*") if p.is_file()):
        rel = child.relative_to(path).as_posix().encode("utf-8")
        data = child.read_bytes()
        digest.update(len(rel).to_bytes(4, "big"))
        digest.update(rel)
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def _safe_extract_zip(zf: zipfile.ZipFile, target: Path) -> None:
    root = target.resolve()
    for info in zf.infolist():
        destination = (root / info.filename).resolve()
        if root != destination and root not in destination.parents:
            raise ValueError(f"Unsafe zip entry: {info.filename}")
    zf.extractall(root)
