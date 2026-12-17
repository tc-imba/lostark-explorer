"""Shared bounds-checked helpers for Lost Ark binary structures."""

from __future__ import annotations

import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class BinaryCursor:
    data: bytes

    def read_u32(self, offset: int) -> int:
        if offset < 0 or offset + 4 > len(self.data):
            raise ValueError(f"u32 read outside payload at {offset}")
        return struct.unpack_from("<I", self.data, offset)[0]

    def read_i32(self, offset: int) -> int:
        if offset < 0 or offset + 4 > len(self.data):
            raise ValueError(f"i32 read outside payload at {offset}")
        return struct.unpack_from("<i", self.data, offset)[0]


def scan_length_prefixed_ascii(
    data: bytes,
    *,
    prefixes: tuple[str, ...] = (),
    min_length: int = 4,
    max_length: int = 160,
) -> list[dict[str, int | str]]:
    """Return valid length-prefixed ASCII strings with exact byte offsets."""
    if min_length < 0 or max_length < min_length:
        raise ValueError("invalid length range")

    hits: list[dict[str, int | str]] = []
    cursor = BinaryCursor(data)
    for offset in range(max(0, len(data) - 3)):
        length = cursor.read_u32(offset)
        end_offset = offset + 4 + length
        if length < min_length or length > max_length or end_offset > len(data):
            continue

        raw = data[offset + 4 : end_offset]
        try:
            text = raw.rstrip(b"\x00").decode("ascii")
        except UnicodeDecodeError:
            continue

        if len(text) < min_length:
            continue
        if prefixes and not text.startswith(prefixes):
            continue

        hits.append(
            {
                "offset": offset,
                "length": length,
                "text": text,
                "endOffset": end_offset,
            }
        )

    return hits
