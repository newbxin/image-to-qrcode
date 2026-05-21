from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ParityShard:
    group: int
    parity_index: int
    group_total: int
    coeffs: bytes
    data: bytes


EXP = [0] * 512
LOG = [0] * 256


def _init_tables() -> None:
    x = 1
    for i in range(255):
        EXP[i] = x
        LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        EXP[i] = EXP[i - 255]


_init_tables()


def gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return EXP[LOG[a] + LOG[b]]


def gf_inv(a: int) -> int:
    if a == 0:
        raise ZeroDivisionError("Cannot invert zero in GF(256).")
    return EXP[255 - LOG[a]]


def make_parity_shards(
    group: int,
    chunks: list[bytes],
    *,
    chunk_size: int,
    parity_count: int,
) -> list[ParityShard]:
    padded = [_pad(chunk, chunk_size) for chunk in chunks]
    shards: list[ParityShard] = []
    for parity_index in range(parity_count):
        coeffs = _coefficients(parity_index, len(chunks))
        data = bytearray(chunk_size)
        for coeff, chunk in zip(coeffs, padded, strict=True):
            if coeff == 0:
                continue
            for i, value in enumerate(chunk):
                data[i] ^= gf_mul(coeff, value)
        shards.append(
            ParityShard(
                group=group,
                parity_index=parity_index,
                group_total=len(chunks),
                coeffs=bytes(coeffs),
                data=bytes(data),
            )
        )
    return shards


def recover_chunks(
    data: dict[int, bytes],
    parity_by_group: dict[int, list[ParityShard]],
    *,
    total: int,
    chunk_size: int,
    group_size: int,
) -> list[bytes]:
    chunks: list[bytes | None] = [data.get(i) for i in range(total)]
    group_count = (total + group_size - 1) // group_size
    for group in range(group_count):
        start = group * group_size
        group_total = min(group_size, total - start)
        missing_positions = [pos for pos in range(group_total) if chunks[start + pos] is None]
        if not missing_positions:
            continue

        equations: list[tuple[bytes, bytes]] = []
        for shard in sorted(parity_by_group.get(group, []), key=lambda item: item.parity_index):
            if shard.group_total != group_total:
                continue
            rhs = bytearray(shard.data)
            for pos in range(group_total):
                chunk = chunks[start + pos]
                if chunk is None:
                    continue
                coeff = shard.coeffs[pos]
                padded = _pad(chunk, chunk_size)
                for i, value in enumerate(padded):
                    rhs[i] ^= gf_mul(coeff, value)
            row = bytes(shard.coeffs[pos] for pos in missing_positions)
            equations.append((row, bytes(rhs)))

        if len(equations) < len(missing_positions):
            missing_indexes = [start + pos for pos in missing_positions]
            raise ValueError(
                f"Not enough parity shards to recover group {group}; missing data indexes: {missing_indexes}"
            )

        solved = _solve(equations, len(missing_positions), chunk_size)
        for pos, chunk in zip(missing_positions, solved, strict=True):
            chunks[start + pos] = chunk

    remaining = [i for i, chunk in enumerate(chunks) if chunk is None]
    if remaining:
        raise ValueError(f"Missing data shards and parity recovery failed: {remaining}")
    return [chunk if chunk is not None else b"" for chunk in chunks]


def _solve(equations: list[tuple[bytes, bytes]], variables: int, chunk_size: int) -> list[bytes]:
    matrix = [[*row, bytearray(rhs)] for row, rhs in equations]
    pivot_row = 0
    pivots: list[int] = []

    for col in range(variables):
        pivot = next((r for r in range(pivot_row, len(matrix)) if matrix[r][col]), None)
        if pivot is None:
            continue
        matrix[pivot_row], matrix[pivot] = matrix[pivot], matrix[pivot_row]
        inv = gf_inv(int(matrix[pivot_row][col]))
        for c in range(col, variables):
            matrix[pivot_row][c] = gf_mul(int(matrix[pivot_row][c]), inv)
        matrix[pivot_row][variables] = _mul_bytes(matrix[pivot_row][variables], inv)

        for r in range(len(matrix)):
            if r == pivot_row:
                continue
            factor = int(matrix[r][col])
            if factor == 0:
                continue
            for c in range(col, variables):
                matrix[r][c] ^= gf_mul(factor, int(matrix[pivot_row][c]))
            matrix[r][variables] = _xor_bytes(
                matrix[r][variables],
                _mul_bytes(matrix[pivot_row][variables], factor),
            )

        pivots.append(col)
        pivot_row += 1
        if pivot_row == variables:
            break

    if len(pivots) != variables:
        raise ValueError("Parity equations were not independent enough to recover missing shards.")

    solved = [bytearray(chunk_size) for _ in range(variables)]
    for row_index, col in enumerate(pivots):
        solved[col] = matrix[row_index][variables]
    return [bytes(item) for item in solved]


def _coefficients(parity_index: int, count: int) -> bytes:
    x = parity_index + 1
    coeffs = bytearray(count)
    value = 1
    for i in range(count):
        coeffs[i] = value
        value = gf_mul(value, x)
    return bytes(coeffs)


def _pad(chunk: bytes, chunk_size: int) -> bytes:
    if len(chunk) > chunk_size:
        raise ValueError("Chunk is larger than chunk_size.")
    return chunk.ljust(chunk_size, b"\0")


def _mul_bytes(data: bytearray, factor: int) -> bytearray:
    if factor == 0:
        return bytearray(len(data))
    if factor == 1:
        return bytearray(data)
    return bytearray(gf_mul(factor, value) for value in data)


def _xor_bytes(left: bytearray, right: bytearray) -> bytearray:
    return bytearray(a ^ b for a, b in zip(left, right, strict=True))
